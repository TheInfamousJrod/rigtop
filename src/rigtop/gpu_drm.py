"""Read-only Linux DRM sysfs/hwmon/fdinfo GPU collector for AMD and Intel GPUs.

Zero external dependencies and no root required:
- AMD (amdgpu / radeon): sysfs (gpu_busy_percent, mem_busy_percent, mem_info_vram_*,
  mem_info_gtt_*, pp_dpm_*, PCIe link) + hwmon (edge/hotspot/mem temps, power/cap,
  fan/pwm, clocks). Blocking pcie_bw is intentionally excluded from the hot poll loop.
- Intel (xe / i915): sysfs (gt freqs, multi-tile VRAM size, PCIe link, gtidle/rc6
  residency fallback) + hwmon (temps, power/energy delta with wrap guard, power cap,
  fan) + /proc/<pid>/fdinfo drm-cycles-* and drm-engine-* attribution.
- Pre-filters /proc/<pid>/fd/* symlinks to /dev/dri/* before opening fdinfo to avoid
  full-OS FD read storms on workstations with idle integrated GPUs.
"""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import time


_CARD_RE = re.compile(r"^card(\d+)$")
_FREQ_MHZ_RE = re.compile(r"(\d+)\s*[Mm][Hh][Zz]")
_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KkMmGgTt]?i?[Bb])?\s*$")
_NS_RE = re.compile(r"^\s*(\d+)\s*ns\s*$")
_INT_RE = re.compile(r"^\s*(\d+)\s*$")
_SPEED_TO_GEN = (
    (60.0, 6),
    (30.0, 5),
    (15.0, 4),
    (7.5, 3),
    (4.5, 2),
    (2.0, 1),
)
_SUPPORTED_VENDORS = {"0x1002": "amd", "0x8086": "intel"}
_SUPPORTED_DRIVERS = frozenset({"amdgpu", "radeon", "xe", "i915"})
_PCI_IDS_PATHS = (
    Path("/usr/share/misc/pci.ids"),
    Path("/usr/share/hwdata/pci.ids"),
    Path("/usr/share/pci.ids"),
)

# Compact built-in fallback names when pci.ids is absent (e.g. minimal containers).
_KNOWN_PCI_NAMES = {
    ("1002", "744c"): "AMD Radeon RX 7900 XTX / XT",
    ("1002", "7448"): "AMD Radeon PRO W7900",
    ("1002", "747e"): "AMD Radeon RX 7800 XT",
    ("1002", "7480"): "AMD Radeon RX 7600",
    ("1002", "7550"): "AMD Radeon RX 9070 XT / 9070",
    ("1002", "73bf"): "AMD Radeon RX 6900 XT / 6800 XT",
    ("1002", "73af"): "AMD Radeon RX 6900 XT",
    ("1002", "74a1"): "AMD Instinct MI300X",
    ("1002", "74a0"): "AMD Instinct MI300A",
    ("1002", "740c"): "AMD Instinct MI250X",
    ("8086", "56a0"): "Intel Arc A770",
    ("8086", "56a1"): "Intel Arc A750",
    ("8086", "56a2"): "Intel Arc A580",
    ("8086", "56a5"): "Intel Arc A380",
    ("8086", "e20b"): "Intel Arc B580",
    ("8086", "e20c"): "Intel Arc B570",
    ("8086", "56c0"): "Intel Data Center GPU Flex 170",
    ("8086", "56c1"): "Intel Data Center GPU Flex 140",
}

_GIB = 1 << 30
_VRAM_FD_KEYS = (
    "drm-memory-vram",
    "drm-resident-vram",
    "drm-resident-vram0",
    "drm-resident-local0",
    "drm-total-vram",
    "drm-total-vram0",
    "drm-resident-gtt",
    "drm-resident-system0",
)


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_uevent(path):
    out = {}
    for line in _read_text(path).splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _read_int(path):
    txt = _read_text(path)
    if not txt:
        return None
    try:
        return int(txt, 0)
    except ValueError:
        return None


def _parse_link_gen(speed_txt):
    if not speed_txt:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*GT/s", speed_txt, re.IGNORECASE)
    if not m:
        return None
    gt = float(m.group(1))
    for thresh, gen in _SPEED_TO_GEN:
        if gt >= thresh:
            return gen
    return None


def _parse_dpm_mhz(path):
    """Parse amdgpu pp_dpm_sclk / pp_dpm_mclk -> (active_mhz, max_mhz)."""
    txt = _read_text(path)
    if not txt:
        return None, None
    active = None
    hi = None
    for line in txt.splitlines():
        m = _FREQ_MHZ_RE.search(line)
        if not m:
            continue
        mhz = int(m.group(1))
        if hi is None or mhz > hi:
            hi = mhz
        if "*" in line:
            active = mhz
    return active, hi


def _parse_size_bytes(raw):
    m = _SIZE_RE.match(raw)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "B").lower()
    mult = {
        "b": 1,
        "kib": 1024, "kb": 1024, "k": 1024,
        "mib": 1 << 20, "mb": 1 << 20, "m": 1 << 20,
        "gib": 1 << 30, "gb": 1 << 30, "g": 1 << 30,
        "tib": 1 << 40, "tb": 1 << 40, "t": 1 << 40,
    }.get(unit, 1)
    return int(round(val * mult))


def _lookup_pci_names(targets, pci_ids_paths=_PCI_IDS_PATHS):
    """Stream pci.ids once to resolve a set of (vendor_hex, device_hex) pairs."""
    if not targets:
        return {}
    remaining = set(targets)
    found = {}
    for path in pci_ids_paths:
        if not path.is_file():
            continue
        cur_vendor = None
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if not line or line[0] in "#\n":
                        continue
                    if line[0] != "\t":
                        parts = line.split(None, 1)
                        cur_vendor = parts[0].lower() if len(parts) == 2 and len(parts[0]) == 4 else None
                    elif cur_vendor and not line.startswith("\t\t"):
                        parts = line[1:].split(None, 1)
                        if len(parts) == 2 and (cur_vendor, parts[0].lower()) in remaining:
                            raw_name = parts[1].strip()
                            bracket = re.search(r"\[([^\]]+)\]", raw_name)
                            clean = bracket.group(1).strip() if bracket else raw_name
                            prefix = "AMD " if cur_vendor == "1002" else ("Intel " if cur_vendor == "8086" else "")
                            if prefix and not clean.lower().startswith(prefix.strip().lower()):
                                clean = prefix + clean
                            key = (cur_vendor, parts[0].lower())
                            found[key] = clean
                            remaining.discard(key)
                            if not remaining:
                                return found
        except OSError:
            continue
        if found:
            break
    return found


def _sum_tile_vram(dev_path, card_path):
    """Read VRAM total across upstream Intel xe/i915 and AMD sysfs paths."""
    amd_vram = _read_int(dev_path / "mem_info_vram_total")
    if amd_vram:
        return amd_vram
    total = 0
    for tile_dir in sorted(dev_path.glob("tile*")):
        if not tile_dir.is_dir():
            continue
        val = (
            _read_int(tile_dir / "physical_vram_size_bytes")
            or _read_int(tile_dir / "memory" / "physical_vram_size_bytes")
        )
        if val:
            total += val
    if total:
        return total
    return (
        _read_int(card_path / "lmem_total_bytes")
        or _read_int(dev_path / "lmem_total_bytes")
    )


@dataclass
class _DrmDevice:
    card_path: Path
    dev_path: Path
    hwmon_path: Path | None
    bus: str
    vendor: str  # "amd" | "intel"
    driver: str
    name: str
    uuid: str
    max_gen: int | None
    max_width: int | None
    vram_total_static: int | None
    is_igpu: bool = False


class DrmGpus:
    """Read-only collector for AMD (amdgpu/radeon) and Intel (xe/i915) GPUs via Linux DRM."""

    def __init__(self, exclude_buses=(), drm_root=Path("/sys/class/drm"),
                 proc_root=Path("/proc"), pci_ids_paths=_PCI_IDS_PATHS,
                 hide_igpu=False):
        self._drm_root = Path(drm_root)
        self._proc_root = Path(proc_root)
        self._exclude = {b.lower() for b in exclude_buses if b}
        self._pci_ids_paths = pci_ids_paths
        self._hide_igpu = hide_igpu
        self._devices = self._discover()
        self._by_bus = {d.bus: d for d in self._devices}
        self._prev_energy = {}   # bus -> (ts, uj)
        self._prev_idle = {}     # bus -> (ts, idle_ms)
        self._prev_fd_time = None
        self._prev_fd_ns = {}    # (bus, pid) -> (gfx_ns, enc_ns, dec_ns)
        self._prev_fd_cyc = {}   # (bus, pid) -> {eng: (cycles, total_cycles)}
        self._prev_fd_util = {}  # (bus, pid) -> (gpu_u, enc_u, dec_u)
        self._last_fd_denied = False

    @property
    def count(self):
        return len(self._devices)

    def prime(self):
        """Record initial energy/idle/fdinfo baselines so the next sample computes live deltas."""
        if not self._devices:
            return
        now = time.monotonic()
        self._scan_fdinfo(now)
        for dev in self._devices:
            if dev.hwmon_path is not None:
                uj = _read_int(dev.hwmon_path / "energy1_input")
                if uj is not None:
                    self._prev_energy[dev.bus] = (now, uj)
            if dev.vendor == "intel":
                idle_ms = self._read_intel_idle_ms(dev)
                if idle_ms is not None:
                    self._prev_idle[dev.bus] = (now, idle_ms)

    def diagnose(self):
        return {
            "count": len(self._devices),
            "hide_igpu": self._hide_igpu,
            "fdinfo_denied": self._last_fd_denied,
            "devices": [
                {
                    "bus": d.bus,
                    "vendor": d.vendor,
                    "driver": d.driver,
                    "name": d.name,
                    "is_igpu": d.is_igpu,
                    "has_hwmon": d.hwmon_path is not None,
                    "vram_total_static": d.vram_total_static,
                    "max_gen": d.max_gen,
                    "max_width": d.max_width,
                }
                for d in self._devices
            ],
        }

    def _find_hwmon(self, dev_path, driver):
        hw_root = dev_path / "hwmon"
        if not hw_root.is_dir():
            return None
        candidates = [entry for entry in sorted(hw_root.glob("hwmon*")) if entry.is_dir()]
        if not candidates:
            return None
        for entry in candidates:
            name = _read_text(entry / "name").lower()
            if name and (name == driver or name in _SUPPORTED_DRIVERS):
                return entry
        return candidates[0]

    def _discover(self):
        if not self._drm_root.is_dir():
            return []
        raw_devs = []
        pci_queries = set()
        for entry in sorted(self._drm_root.iterdir(), key=lambda p: p.name):
            if not _CARD_RE.match(entry.name):
                continue
            dev_path = entry / "device"
            if not dev_path.exists():
                continue
            vendor_hex = _read_text(dev_path / "vendor").lower()
            vendor = _SUPPORTED_VENDORS.get(vendor_hex)
            if not vendor:
                continue
            uev = _read_uevent(dev_path / "uevent")
            driver = uev.get("DRIVER", "")
            if not driver:
                driver_link = dev_path / "driver"
                driver = driver_link.resolve().name if driver_link.exists() else ""
            # Skip unbound DRM devices so ghost/stub nodes never pollute the dashboard.
            if driver not in _SUPPORTED_DRIVERS:
                continue
            bus = (uev.get("PCI_SLOT_NAME") or dev_path.resolve().name).lower()
            if bus in self._exclude:
                continue
            did = _read_text(dev_path / "device").lower().removeprefix("0x")
            vid = vendor_hex.removeprefix("0x")
            product = _read_text(dev_path / "product_name")
            if not product and vid and did:
                pci_queries.add((vid, did))
            raw_devs.append((entry, dev_path, bus, vendor, driver, vid, did, product))

        pci_names = _lookup_pci_names(pci_queries, self._pci_ids_paths) if pci_queries else {}
        devices = []
        seen_bus = set()
        for entry, dev_path, bus, vendor, driver, vid, did, product in raw_devs:
            if bus in seen_bus:
                continue
            seen_bus.add(bus)
            name = (
                product
                or pci_names.get((vid, did))
                or _KNOWN_PCI_NAMES.get((vid, did))
                or f"{'AMD' if vendor == 'amd' else 'Intel'} GPU [{did or 'unknown'}]"
            )
            uid = _read_text(dev_path / "unique_id") or bus
            vram_static = _sum_tile_vram(dev_path, entry)
            gtt_total = _read_int(dev_path / "mem_info_gtt_total") or 0
            if vendor == "intel":
                is_igpu = not vram_static
            else:
                is_igpu = bool(vram_static and vram_static < 2 * _GIB and gtt_total > 4 * vram_static)
            if self._hide_igpu and is_igpu:
                continue
            devices.append(_DrmDevice(
                card_path=entry,
                dev_path=dev_path,
                hwmon_path=self._find_hwmon(dev_path, driver),
                bus=bus,
                vendor=vendor,
                driver=driver,
                name=name,
                uuid=uid,
                max_gen=_parse_link_gen(_read_text(dev_path / "max_link_speed")),
                max_width=_read_int(dev_path / "max_link_width"),
                vram_total_static=vram_static,
                is_igpu=is_igpu,
            ))
        return devices

    def _read_hwmon_temps(self, dev):
        """Return (core, junction_vram, hotspot, temp_slow, source)."""
        hw = dev.hwmon_path
        if hw is None:
            return None, None, None, None, None
        core = vram = hotspot = slow = None
        for inp in sorted(hw.glob("temp*_input")):
            raw_t = _read_int(inp)
            if raw_t is None:
                continue
            deg = raw_t / 1000.0
            stem = inp.name[:-len("_input")]
            label = _read_text(hw / f"{stem}_label").lower()
            crit_raw = _read_int(hw / f"{stem}_crit")
            crit_deg = round(crit_raw / 1000.0) if crit_raw is not None and crit_raw > 0 else None

            if dev.vendor == "amd":
                if label == "edge" or (not label and core is None):
                    core = deg
                    if crit_deg is not None and slow is None:
                        slow = crit_deg
                elif label == "junction":
                    # On amdgpu, hwmon 'junction' is the GPU die hotspot, NOT VRAM.
                    hotspot = deg
                    if crit_deg is not None and slow is None:
                        slow = crit_deg
                elif label in ("mem", "memory", "vram"):
                    vram = deg
            else:
                if label in ("pkg", "package", "gpu", "core", "die") or (not label and core is None):
                    core = deg
                    if crit_deg is not None and slow is None:
                        slow = crit_deg
                elif label in ("vram", "mem", "memory"):
                    vram = deg
                elif label == "hotspot":
                    hotspot = deg
        # AMD CDNA Instinct GPUs sometimes omit 'edge' and report only 'junction'.
        if dev.vendor == "amd" and core is None and hotspot is not None:
            core = hotspot
        src = "hwmon" if vram is not None else None
        return core, vram, hotspot, slow, src

    def _read_power(self, dev, now):
        hw = dev.hwmon_path
        if hw is None:
            return None, None
        watts = None
        for fname in ("power1_average", "power1_input"):
            uw = _read_int(hw / fname)
            if uw is not None:
                watts = uw / 1_000_000.0
                break
        if watts is None:
            uj = _read_int(hw / "energy1_input")
            if uj is not None:
                prev = self._prev_energy.get(dev.bus)
                self._prev_energy[dev.bus] = (now, uj)
                if prev is not None:
                    dt = now - prev[0]
                    if dt > 0.05:
                        delta = uj - prev[1]
                        if delta < 0:
                            emax = _read_int(hw / "energy1_max")
                            if emax and emax > prev[1]:
                                delta = (emax - prev[1]) + uj
                        if delta >= 0:
                            watts = delta / (dt * 1_000_000.0)
        limit = None
        for fname in ("power1_cap", "power1_max", "power1_cap_max"):
            uw = _read_int(hw / fname)
            if uw is not None and uw > 0:
                limit = uw / 1_000_000.0
                break
        return watts, limit

    def _read_fan(self, dev):
        hw = dev.hwmon_path
        if hw is None:
            return None, None
        rpm = _read_int(hw / "fan1_input")
        pwm = _read_int(hw / "pwm1")
        fan_pct = None
        if pwm is not None:
            pwm_max = _read_int(hw / "pwm1_max") or 255
            if pwm_max > 0:
                fan_pct = max(0, min(100, round(100.0 * pwm / pwm_max)))
        return fan_pct, rpm

    def _read_clocks(self, dev):
        """Return (clock_mhz, max_clock_mhz, mclock_mhz, max_mclock_mhz)."""
        clk = max_clk = mclk = max_mclk = None
        hw = dev.hwmon_path
        if dev.vendor == "amd":
            if hw is not None:
                f1 = _read_int(hw / "freq1_input")
                f2 = _read_int(hw / "freq2_input")
                if f1 is not None and f1 > 0:
                    clk = round(f1 / 1_000_000.0)
                if f2 is not None and f2 > 0:
                    mclk = round(f2 / 1_000_000.0)
            s_act, s_max = _parse_dpm_mhz(dev.dev_path / "pp_dpm_sclk")
            m_act, m_max = _parse_dpm_mhz(dev.dev_path / "pp_dpm_mclk")
            if clk is None:
                clk = s_act
            max_clk = s_max
            if mclk is None:
                mclk = m_act
            max_mclk = m_max
        else:
            for p in (
                dev.dev_path / "tile0" / "gt0" / "freq0" / "act_freq",
                dev.dev_path / "tile0" / "gt0" / "freq0" / "cur_freq",
                dev.card_path / "gt_act_freq_mhz",
                dev.card_path / "gt" / "gt0" / "rps_act_freq_mhz",
            ):
                val = _read_int(p)
                if val is not None:
                    clk = val
                    break
            for p in (
                dev.dev_path / "tile0" / "gt0" / "freq0" / "max_freq",
                dev.card_path / "gt_max_freq_mhz",
                dev.card_path / "gt" / "gt0" / "rps_max_freq_mhz",
            ):
                val = _read_int(p)
                if val is not None:
                    max_clk = val
                    break
        return clk, max_clk, mclk, max_mclk

    def _read_intel_idle_ms(self, dev):
        """Read rootless Intel xe gtidle or i915 rc6 residency (ms) for card-level busy fallback."""
        for p in (
            dev.dev_path / "tile0" / "gt0" / "gtidle" / "idle_residency_ms",
            dev.card_path / "gt" / "gt0" / "rc6_residency_ms",
            dev.card_path / "power" / "rc6_residency_ms",
        ):
            val = _read_int(p)
            if val is not None:
                return val
        return None

    def _intel_busy_from_idle(self, dev, now):
        idle_ms = self._read_intel_idle_ms(dev)
        if idle_ms is None:
            return None
        prev = self._prev_idle.get(dev.bus)
        self._prev_idle[dev.bus] = (now, idle_ms)
        if prev is None:
            return None
        dt_ms = (now - prev[0]) * 1000.0
        if dt_ms <= 50.0 or idle_ms < prev[1]:
            return None
        busy = 100.0 * (1.0 - (idle_ms - prev[1]) / dt_ms)
        return max(0, min(100, round(busy)))

    def _scan_fdinfo(self, now):
        """Scan /proc/<pid>/fdinfo/* for DRM per-process VRAM & engine usage.

        Pre-filters via /proc/<pid>/fd/<n> symlink target matching /dev/dri/ whenever
        the fd/ directory is present, eliminating reads of sockets, pipes, and regular files.
        """
        by_bus = {d.bus: [] for d in self._devices}
        denied = False
        if not self._devices or not self._proc_root.is_dir():
            self._last_fd_denied = False
            return by_bus, False

        agg = {}
        try:
            proc_entries = list(os.scandir(self._proc_root))
        except OSError:
            self._last_fd_denied = True
            return by_bus, True

        for pentry in proc_entries:
            if not pentry.name.isdigit():
                continue
            pid = int(pentry.name)
            pdir = Path(pentry.path)
            fdinfo_dir = pdir / "fdinfo"
            fd_dir = pdir / "fd"
            use_symlink_filter = fd_dir.is_dir()
            try:
                if use_symlink_filter:
                    fd_names = []
                    with os.scandir(fd_dir) as it:
                        for fe in it:
                            try:
                                target = os.readlink(fe.path)
                            except OSError:
                                continue
                            if target.startswith("/dev/dri/"):
                                fd_names.append(fe.name)
                else:
                    fd_names = [fe.name for fe in os.scandir(fdinfo_dir)]
            except PermissionError:
                denied = True
                continue
            except OSError:
                continue

            seen_clients = set()
            for fname in fd_names:
                try:
                    with open(fdinfo_dir / fname, "r", encoding="utf-8", errors="replace") as fh:
                        text = fh.read(8192)
                except PermissionError:
                    denied = True
                    continue
                except OSError:
                    continue
                if "drm-pdev:" not in text:
                    continue
                kv = {}
                for line in text.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        kv[k.strip().lower()] = v.strip()
                pdev = kv.get("drm-pdev", "").lower()
                if pdev not in self._by_bus:
                    continue
                cid = kv.get("drm-client-id")
                if cid is not None:
                    ckey = (pdev, cid)
                    if ckey in seen_clients:
                        continue
                    seen_clients.add(ckey)

                vram = 0
                for vk in _VRAM_FD_KEYS:
                    if vk in kv:
                        parsed = _parse_size_bytes(kv[vk])
                        if parsed is not None:
                            vram = parsed
                            break

                gfx_ns = enc_ns = dec_ns = 0
                cycles_map = {}
                total_cyc_map = {}
                for k, v in kv.items():
                    if k.startswith("drm-engine-"):
                        m = _NS_RE.match(v)
                        if not m:
                            continue
                        ns = int(m.group(1))
                        eng = k[len("drm-engine-"):]
                        if eng in ("gfx", "compute", "render", "rcs", "ccs"):
                            gfx_ns += ns
                        elif eng in ("enc", "vcn_enc", "vcn_unified"):
                            enc_ns += ns
                        elif eng in ("dec", "video", "vcs", "vcn_dec"):
                            dec_ns += ns
                    elif k.startswith("drm-cycles-"):
                        m = _INT_RE.match(v)
                        if m:
                            cycles_map[k[len("drm-cycles-"):]] = int(m.group(1))
                    elif k.startswith("drm-total-cycles-"):
                        m = _INT_RE.match(v)
                        if m:
                            total_cyc_map[k[len("drm-total-cycles-"):]] = int(m.group(1))

                rec = agg.setdefault((pdev, pid), {"vram": 0, "gfx": 0, "enc": 0, "dec": 0, "cyc": {}})
                rec["vram"] += vram
                rec["gfx"] += gfx_ns
                rec["enc"] += enc_ns
                rec["dec"] += dec_ns
                for eng, cyc in cycles_map.items():
                    tot = total_cyc_map.get(eng)
                    if tot is not None:
                        pc, pt = rec["cyc"].get(eng, (0, 0))
                        rec["cyc"][eng] = (pc + cyc, pt + tot)

        dt = (now - self._prev_fd_time) if self._prev_fd_time is not None else 0.0
        too_soon = self._prev_fd_time is not None and dt <= 0.05
        new_ns = {}
        new_cyc = {}
        new_util = {}
        for (bus, pid), rec in agg.items():
            key = (bus, pid)
            cur = (rec["gfx"], rec["enc"], rec["dec"])
            new_ns[key] = cur
            prev = self._prev_fd_ns.get(key)
            cyc_cur = rec["cyc"]
            new_cyc[key] = cyc_cur
            prev_cyc = self._prev_fd_cyc.get(key)

            if too_soon and key in self._prev_fd_util:
                gpu_u, enc_u, dec_u = self._prev_fd_util[key]
            elif cyc_cur and prev_cyc:
                # Upstream Intel xe format: drm-cycles-<eng> / drm-total-cycles-<eng>
                gfx_pcts = []
                enc_pcts = []
                dec_pcts = []
                for eng, (c_now, t_now) in cyc_cur.items():
                    if eng not in prev_cyc:
                        continue
                    c_old, t_old = prev_cyc[eng]
                    dc = c_now - c_old
                    dt_c = t_now - t_old
                    if dt_c > 0 and dc >= 0:
                        pct = max(0.0, min(100.0, 100.0 * dc / dt_c))
                        if eng in ("rcs", "ccs", "gfx", "compute", "render"):
                            gfx_pcts.append(pct)
                        elif eng in ("vcs", "video", "dec", "vcn_dec"):
                            dec_pcts.append(pct)
                        elif eng in ("enc", "vcn_enc", "vcn_unified"):
                            enc_pcts.append(pct)
                gpu_u = round(min(100.0, sum(gfx_pcts))) if gfx_pcts else None
                enc_u = round(min(100.0, sum(enc_pcts))) if enc_pcts else None
                dec_u = round(min(100.0, sum(dec_pcts))) if dec_pcts else None
            elif prev is not None and dt > 0.05 and (cur != (0, 0, 0) or prev != (0, 0, 0)):
                denom = dt * 1_000_000_000.0
                gpu_u = max(0, min(100, round(100.0 * max(0, cur[0] - prev[0]) / denom)))
                enc_u = max(0, min(100, round(100.0 * max(0, cur[1] - prev[1]) / denom)))
                dec_u = max(0, min(100, round(100.0 * max(0, cur[2] - prev[2]) / denom)))
            elif cur == (0, 0, 0) and not cyc_cur and prev is None:
                gpu_u = enc_u = dec_u = 0
            else:
                gpu_u = enc_u = dec_u = None

            new_util[key] = (gpu_u, enc_u, dec_u)
            if rec["vram"] > 0 or (gpu_u or 0) > 0:
                by_bus[bus].append({
                    "pid": pid,
                    "type": "C",
                    "used": rec["vram"],
                    "gpu": gpu_u,
                    "mem": None,
                    "enc": enc_u,
                    "dec": dec_u,
                })

        if not too_soon:
            self._prev_fd_time = now
            self._prev_fd_ns = new_ns
            self._prev_fd_cyc = new_cyc
            self._prev_fd_util = new_util
        self._last_fd_denied = denied
        return by_bus, denied

    def sample(self, start_index=0):
        if not self._devices:
            return []
        now = time.monotonic()
        procs_by_bus, fd_denied = self._scan_fdinfo(now)
        cards = []
        for offset, dev in enumerate(self._devices):
            procs = procs_by_bus.get(dev.bus, [])
            runtime_state = _read_text(dev.dev_path / "power" / "runtime_status").lower()
            if runtime_state == "suspended":
                # Do not poke suspended dGPUs and wake them out of D3cold.
                cards.append({
                    "index": start_index + offset,
                    "uuid": dev.uuid, "bus": dev.bus, "name": dev.name,
                    "vendor": dev.vendor, "status": "OK", "is_igpu": dev.is_igpu,
                    "nvlink": 0, "nvlink_peers": [], "nvlink_switch": False,
                    "max_gen": dev.max_gen, "max_width": dev.max_width,
                    "temp_shut": None, "temp_slow": None,
                    "gpu": 0, "mem": None, "used": 0, "total": dev.vram_total_static,
                    "free": dev.vram_total_static, "pstate": None,
                    "core": None, "junction": None, "hotspot": None, "source": None,
                    "clock": None, "sm_clock": None, "mclock": None,
                    "max_clock": None, "max_sm_clock": None, "max_mclock": None,
                    "fan": None, "fan_rpm": None, "watts": 0.0, "limit": None,
                    "gen": None, "width": None, "rx": None, "tx": None,
                    "throttle": [], "procs": procs,
                    "incomplete": bool(fd_denied and not procs),
                    "enc": None, "dec": None, "pcie_replays": None, "ecc_dbe": None,
                })
                continue

            gpu_pct = _read_int(dev.dev_path / "gpu_busy_percent")
            mc_pct = _read_int(dev.dev_path / "mem_busy_percent")

            used = _read_int(dev.dev_path / "mem_info_vram_used")
            total = _read_int(dev.dev_path / "mem_info_vram_total") or dev.vram_total_static
            if dev.vendor == "amd" and dev.is_igpu:
                gtt_tot = _read_int(dev.dev_path / "mem_info_gtt_total")
                gtt_used = _read_int(dev.dev_path / "mem_info_gtt_used")
                if gtt_tot:
                    total = gtt_tot
                    used = gtt_used if gtt_used is not None else used
            elif not total:
                gtt_tot = _read_int(dev.dev_path / "mem_info_gtt_total")
                if gtt_tot:
                    total = gtt_tot
                    used = _read_int(dev.dev_path / "mem_info_gtt_used")

            if used is None and procs:
                used = sum(p["used"] for p in procs if p.get("used") is not None)
                if total:
                    used = min(used, total)

            if gpu_pct is None:
                p_utils = [p["gpu"] for p in procs if p.get("gpu") is not None]
                if p_utils:
                    gpu_pct = min(100, sum(p_utils))
                elif dev.vendor == "intel":
                    idle_busy = self._intel_busy_from_idle(dev, now)
                    gpu_pct = idle_busy if idle_busy is not None else (None if fd_denied else 0)
                else:
                    gpu_pct = 0

            core, junc, hotspot, slow, src = self._read_hwmon_temps(dev)
            watts, limit = self._read_power(dev, now)
            fan_pct, fan_rpm = self._read_fan(dev)
            clk, max_clk, mclk, max_mclk = self._read_clocks(dev)
            enc_vals = [p["enc"] for p in procs if p.get("enc") is not None]
            dec_vals = [p["dec"] for p in procs if p.get("dec") is not None]

            cards.append({
                "index": start_index + offset,
                "uuid": dev.uuid,
                "bus": dev.bus,
                "name": dev.name,
                "vendor": dev.vendor,
                "status": "OK",
                "is_igpu": dev.is_igpu,
                "nvlink": 0,
                "nvlink_peers": [],
                "nvlink_switch": False,
                "max_gen": dev.max_gen,
                "max_width": dev.max_width,
                "temp_shut": None,
                "temp_slow": slow,
                "gpu": gpu_pct,
                "mem": mc_pct,
                "used": used,
                "total": total,
                "free": max(0, total - used) if (total is not None and used is not None) else None,
                "pstate": None,
                "core": core,
                "junction": junc,
                "hotspot": hotspot,
                "source": src,
                "clock": clk,
                "sm_clock": clk,
                "mclock": mclk,
                "max_clock": max_clk,
                "max_sm_clock": max_clk,
                "max_mclock": max_mclk,
                "fan": fan_pct,
                "fan_rpm": fan_rpm,
                "watts": watts,
                "limit": limit,
                "gen": _parse_link_gen(_read_text(dev.dev_path / "current_link_speed")),
                "width": _read_int(dev.dev_path / "current_link_width"),
                "rx": None,
                "tx": None,
                "throttle": [],
                "procs": procs,
                "incomplete": bool(fd_denied and not procs),
                "enc": min(100, sum(enc_vals)) if enc_vals else None,
                "dec": min(100, sum(dec_vals)) if dec_vals else None,
                "pcie_replays": None,
                "ecc_dbe": None,
            })
        return cards

    def close(self):
        pass
