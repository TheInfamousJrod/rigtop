"""Linux CPU, memory, DIMM, ECC, storage, network, and process telemetry."""

from functools import lru_cache
import os
from pathlib import Path
import platform
import re
import time

try:
    import pwd
except ImportError:
    pwd = None

try:
    import psutil
except ImportError:
    psutil = None


_SECRET_FLAG_RE = re.compile(
    r"(?i)^--?(?:[a-z0-9_-]*[-_])?"
    r"(?:api[-_]?keys?|tokens?|secrets?|pass(?:word|wd)?|auth|cred(?:ential)?s?|bearer)"
    r"$"
)
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)^(--?(?:[a-z0-9_-]*[-_])?(?:api[-_]?keys?|tokens?|secrets?|pass(?:word|wd)?|auth|cred(?:ential)?s?|bearer)|"
    r"(?:[a-z0-9_]*_)?(?:API_?KEYS?|TOKENS?|SECRETS?|PASSWORD|PASSWD|AUTH|CREDENTIALS?))=(.+)$"
)
_URL_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@]*):([^@\s/]+)@")
_HEADER_SECRET_RE = re.compile(
    r"(?i)\b(authorization:\s*(?:bearer|basic|token)\s+|x-api-key:\s*)(\S+)"
)
_RAW_TOKEN_RE = re.compile(r"\b(?:hf_[A-Za-z0-9]{12,}|sk-[A-Za-z0-9_-]{16,})\b")
_MODEL_FLAGS = frozenset({"-m", "--model", "--model-path", "--served-model-name"})
_DIMM_STALE_LIMIT = 2
_PEER_MAX_BYTES = 512 * (1 << 20)
_PRIMARY_MIN_BYTES = 1 << 30
_DISK_SPACE_TTL = 10.0
_BOOT_MOUNT_MIN_BYTES = 2 * (1 << 30)
_PART_DISK_RE = re.compile(
    r"^(?:nvme\d+n\d+p\d+|nvme\d+c\d+n\d+(?:p\d+)?|(?:sd|hd|vd|xvd)[a-z]+\d+|mmcblk\d+p\d+)$"
)
_SKIP_DISK_PREFIXES = ("loop", "ram", "zram", "dm-", "md", "sr", "fd")
_SKIP_NIC_PREFIXES = (
    "lo", "docker", "br-", "br", "vmbr", "bond", "team", "veth", "virbr",
    "lxcbr", "incusbr", "podman", "vboxnet", "tailscale", "zt", "wg",
    "tun", "tap", "cni", "flannel", "cali", "kube", "sit", "gre", "ip6tnl",
)
_SKIP_FSTYPES = frozenset({"squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "autofs"})


def require_psutil():
    """Raise a clear installation error when psutil is missing."""
    if psutil is None:
        raise SystemExit(
            "rigtop requires psutil.\n"
            "Install it with one of:\n"
            "  sudo apt install python3-psutil\n"
            "  sudo dnf install python3-psutil\n"
            "  sudo pacman -S python-psutil\n"
            "  pip install psutil"
        )


def read_text(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def temperature(path, retries=1, delay=0.015):
    """Read a Linux hwmon millidegree file, retrying briefly on SMBus contention."""
    for attempt in range(retries + 1):
        try:
            return int(Path(path).read_text().strip()) / 1000
        except OSError:
            if attempt < retries:
                time.sleep(delay)
        except ValueError:
            return None
    return None


def sensors():
    # Keep I2C addresses stable across hwmon renumbering.
    cpu, ram = [], []
    hwmon = Path("/sys/class/hwmon")
    if not hwmon.exists():
        return cpu, ram
    for hw in hwmon.glob("hwmon*"):
        chip = read_text(hw / "name")
        if chip in ("jc42", "spd5118"):
            ram.append(((hw / "device").resolve().name, hw / "temp1_input"))
        if chip in ("k10temp", "zenpower", "coretemp", "cpu_thermal", "cpu-thermal"):
            for path in sorted(hw.glob("temp*_input")):
                label = read_text(path.with_name(path.name.replace("_input", "_label")))
                cpu.append((label or chip, path))
    return cpu, sorted(ram)


def nvme_sensors():
    """Return sorted list of NVMe composite temperature hwmon paths."""
    paths = []
    hwmon = Path("/sys/class/hwmon")
    if not hwmon.exists():
        return paths
    for hw in hwmon.glob("hwmon*"):
        if read_text(hw / "name") != "nvme":
            continue
        chosen = None
        for inp in sorted(hw.glob("temp*_input")):
            lbl = read_text(inp.with_name(inp.name.replace("_input", "_label"))).lower()
            if lbl == "composite":
                chosen = inp
                break
            if chosen is None:
                chosen = inp
        if chosen is not None:
            paths.append(chosen)
    return sorted(paths)


def is_physical_disk(name):
    if not name or name.startswith(_SKIP_DISK_PREFIXES):
        return False
    if _PART_DISK_RE.match(name):
        return False
    hidden_path = Path(f"/sys/block/{name}/hidden")
    if hidden_path.exists() and read_text(hidden_path) == "1":
        return False
    return True


def is_physical_nic(name):
    if not name or name == "lo" or "." in name:
        return False
    net_dir = Path(f"/sys/class/net/{name}")
    if net_dir.is_dir():
        if (net_dir / "bonding").exists() or (net_dir / "bridge").exists():
            return False
        if not (net_dir / "device").exists():
            return False
        return True
    return not name.startswith(_SKIP_NIC_PREFIXES)


def _nic_link_mbps(iface):
    txt = read_text(f"/sys/class/net/{iface}/speed")
    if not txt:
        return None
    try:
        val = int(txt)
    except ValueError:
        return None
    if val <= 0 or val == 65535 or val > 1_600_000:
        return None
    return val


def _nic_is_up(iface, stats_map):
    op = read_text(f"/sys/class/net/{iface}/operstate").lower()
    if op:
        return op == "up"
    st = stats_map.get(iface)
    return bool(st and st.isup)


def cpu_temps(paths):
    """Return primary CPU temperature, overall peak, and individual CCD/core temps."""
    valid = [(label, t) for label, path in paths if (t := temperature(path, retries=0)) is not None]
    if not valid:
        return {"primary": ("CPU", None), "peak": ("CPU", None), "ccds": []}
    primary_pool = valid
    for prefix in ("Tdie", "Tctl", "Package"):
        subset = [(label, t) for label, t in valid if label.startswith(prefix)]
        if subset:
            primary_pool = subset
            break
    primary = max(primary_pool, key=lambda pair: pair[1])
    peak = max(valid, key=lambda pair: pair[1])
    ccds = [(label, t) for label, t in valid if label.startswith(("Tccd", "Core "))]
    return {"primary": primary, "peak": peak, "ccds": ccds}


def read_ecc():
    """Return aggregate (correctable, uncorrectable) ECC counts, or None."""
    root = Path("/sys/devices/system/edac/mc")
    if not root.exists():
        return None
    found = False
    ce = ue = 0
    for mc in root.glob("mc*"):
        ce_txt = read_text(mc / "ce_count")
        ue_txt = read_text(mc / "ue_count")
        if ce_txt.isdigit() and ue_txt.isdigit():
            ce += int(ce_txt)
            ue += int(ue_txt)
            found = True
    return (ce, ue) if found else None


def read_uptime():
    txt = read_text("/proc/uptime")
    if not txt:
        return None
    try:
        return float(txt.split()[0])
    except ValueError:
        return None


def _detect_cpu_model():
    cpuinfo = read_text("/proc/cpuinfo")
    for key in ("model name", "Model", "Hardware"):
        for line in cpuinfo.splitlines():
            if line.startswith(key) and ":" in line:
                val = line.partition(":")[2].strip()
                if val:
                    return val
    dt_model = read_text("/sys/firmware/devicetree/base/model").rstrip("\x00").strip()
    if dt_model:
        return dt_model
    mach = platform.machine()
    return f"{mach} CPU" if mach else "CPU"


@lru_cache(maxsize=256)
def username(uid):
    if pwd is None:
        return str(uid)
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _clean(text):
    return "".join(ch if " " <= ch <= "~" else "?" for ch in text)


def _scrub_inline_secrets(tok):
    tok = _URL_CRED_RE.sub(r"\1:[redacted]@", tok)
    tok = _HEADER_SECRET_RE.sub(r"\1[redacted]", tok)
    tok = _RAW_TOKEN_RE.sub("[redacted]", tok)
    return tok


def _redact_tokens(tokens):
    out = []
    hide_next = False
    for tok in tokens:
        if hide_next:
            out.append("[redacted]")
            hide_next = False
            continue
        if _SECRET_FLAG_RE.match(tok):
            out.append(tok)
            hide_next = True
            continue
        m = _SECRET_ASSIGN_RE.match(tok)
        if m:
            out.append(f"{m.group(1)}=[redacted]")
            continue
        out.append(_scrub_inline_secrets(tok))
    return out


def _short_path(path):
    p = path.rstrip("/")
    parts = [s for s in p.split("/") if s]
    if not parts:
        return path
    name = parts[-1]
    if len(parts) >= 2 and name in ("worker", "worker.py", "main.py", "server.py", "app.py", "run.py", "index.js"):
        return f"{parts[-2]}/{name}"
    return name


def _extract_model_port(args):
    model = served = port = None
    for i, tok in enumerate(args):
        if tok == "--served-model-name" and i + 1 < len(args):
            served = args[i + 1]
        elif tok.startswith("--served-model-name="):
            served = tok.split("=", 1)[1]
        elif tok in _MODEL_FLAGS and i + 1 < len(args) and model is None:
            model = _short_path(args[i + 1])
        elif tok.startswith(("--model=", "--model-path=")) and model is None:
            model = _short_path(tok.split("=", 1)[1])
        elif tok == "serve" and i + 1 < len(args) and not args[i + 1].startswith("-") and model is None:
            model = _short_path(args[i + 1])
        elif tok == "--port" and i + 1 < len(args) and port is None:
            port = args[i + 1]
        elif tok.startswith("--port=") and port is None:
            port = tok.split("=", 1)[1]
    tag = served or model
    if tag:
        for ext in (".gguf", ".safetensors", ".pt", ".bin"):
            if tag.endswith(ext):
                tag = tag[:-len(ext)]
    return tag, port


def sanitize_cmdline(raw, comm):
    """Turn raw NUL-separated /proc/<pid>/cmdline into (short_label, redacted_cmdline)."""
    fallback = _clean(comm)
    if not raw:
        return fallback, fallback
    parts = [p.decode(errors="replace").strip() for p in raw.split(b"\x00")]
    parts = [p for p in parts if p]
    if not parts:
        return fallback, fallback
    redacted = [_clean(tok) for tok in _redact_tokens(parts)]
    full = " ".join(redacted)

    head = redacted[0]
    args = redacted[1:]
    # Process titles like "VLLM::Worker_TP0_EP0" override argv[0] with no spaces/slashes.
    if "/" not in head and " " not in head and len(head) >= len(fallback) and not args:
        return head, full

    exe = _short_path(head) if "/" in head else head.split()[0]
    if re.match(r"^python(\d+(\.\d+)*)?$", exe) and args and args[0] == "-m" and len(args) >= 2:
        tag, port = _extract_model_port(args[2:])
        if tag:
            return (f"{exe} ({tag} :{port})" if port else f"{exe} ({tag})", full)
        if port:
            return f"python ({args[1]} :{port})", full
        return f"python -m {args[1]}", full

    tag, _ = _extract_model_port(args)
    if tag:
        return f"{exe} ({tag})", full

    if re.match(r"^python(\d+(\.\d+)*)?$", exe) and args:
        script = next((a for a in args if not a.startswith("-")), None)
        if script:
            return f"python {_short_path(script)}", full

    if exe in ("node", "nodejs", "bun", "deno", "bash", "sh") and args:
        script = next((a for a in args if not a.startswith("-")), None)
        if script:
            return f"{exe} {_short_path(script)}", full

    return exe or fallback, full


def _read_status_uid(pid, fallback_uid):
    try:
        with open(f"/proc/{pid}/status", "r", encoding="utf-8", errors="replace") as sf:
            for line in sf:
                if line.startswith("Uid:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1])
                    break
    except OSError:
        pass
    return fallback_uid


def _read_cgroup_tag(pid):
    try:
        txt = Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for line in txt.splitlines():
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        cg = parts[2]
        m = re.search(r"docker-([0-9a-f]{12})[0-9a-f]*\.scope", cg)
        if m:
            return f"d:{m.group(1)[:6]}"
        m = re.search(r"/([A-Za-z0-9_.-]+)\.service\b", cg)
        if m:
            svc = m.group(1)
            if svc not in ("user", "init", "session", "dbus", "sshd", "systemd-journald"):
                return svc[:14]
    return ""


def _read_ancestor_hint(ppid):
    """Walk up to 2 ancestor PIDs to inherit --served-model-name / -m / --port for vLLM workers."""
    cur = ppid
    for _ in range(2):
        if cur <= 1:
            break
        try:
            with open(f"/proc/{cur}/cmdline", "rb") as cf:
                raw = cf.read(4096)
            parts = [p.decode(errors="replace").strip() for p in raw.split(b"\x00") if p.strip()]
            tag, port = _extract_model_port(parts[1:]) if len(parts) > 1 else (None, None)
            if tag or port:
                tag = _clean(tag) if tag else None
                port = _clean(port) if port else None
                if tag and port:
                    return f"{tag} :{port}"
                return tag or f":{port}"
            with open(f"/proc/{cur}/stat", "rb") as sf:
                _, _, rest = sf.read().rpartition(b")")
            cur = int(rest.split()[1])
        except (OSError, ValueError, IndexError):
            break
    return ""


def _list_pids():
    try:
        return [int(name) for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return psutil.pids() if psutil else []


class Processes:
    """One stat read per scanned PID, cached redacted cmdlines by (pid, starttime)."""

    def __init__(self):
        self.hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        self.page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
        self.previous = {}  # (pid, starttime) -> (ticks, monotonic_ts)
        self.cmd_cache = {}
        self.hint_cache = {}

    def sample(self, mode="all", pids=None):
        """Return (rows_dict, total_pid_count).

        mode='count' skips all /proc/<pid>/stat reads.
        mode='pids' reads only the requested pids set (e.g. GPU-attached PIDs).
        mode='all' scans every visible PID.
        """
        all_pids = _list_pids()
        total = len(all_pids)
        if mode == "count":
            return {}, total
        target = set(pids or ()) if mode == "pids" else all_pids
        now = time.monotonic()
        rows = {}
        next_prev = {} if mode == "all" else dict(self.previous)
        live_keys = set()
        for pid in target:
            try:
                with open(f"/proc/{pid}/stat", "rb") as file:
                    raw = file.read()
                    fstat_uid = os.fstat(file.fileno()).st_uid
                comm, _, rest = raw.rpartition(b")")
                fields = rest.split()  # starts at field 3 (state)
                ppid = int(fields[1])
                key = (pid, fields[19])
                live_keys.add(key)
                cur_ticks = int(fields[11]) + int(fields[12])
                prev = self.previous.get(key)
                if prev is not None and now > prev[1]:
                    usage = 100 * max(0, cur_ticks - prev[0]) / ((now - prev[1]) * self.hz)
                else:
                    usage = None
                next_prev[key] = (cur_ticks, now)
                name = comm.partition(b"(")[2].decode(errors="replace")
                if pid == os.getpid():
                    label = cmdline = "rigtop"
                    name = "rigtop"
                    uid = fstat_uid
                else:
                    uid = _read_status_uid(pid, fstat_uid)
                    cached = self.cmd_cache.get(key)
                    if cached is None:
                        try:
                            with open(f"/proc/{pid}/cmdline", "rb") as cf:
                                cached = sanitize_cmdline(cf.read(4096), name)
                        except OSError:
                            safe = _clean(name)
                            cached = (safe, safe)
                        self.cmd_cache[key] = cached
                    label, cmdline = cached
                    if mode == "pids" and ("Worker" in label or "EngineCore" in label) and "(" not in label:
                        hint = self.hint_cache.get(key)
                        if hint is None:
                            hint = _read_ancestor_hint(ppid) or _read_cgroup_tag(pid)
                            self.hint_cache[key] = hint
                        if hint:
                            label = f"{label} ({hint})"
                rows[pid] = dict(
                    pid=pid, name=_clean(name), label=label, cmdline=cmdline,
                    user=username(uid), state=fields[0].decode(errors="replace"),
                    threads=int(fields[17]), rss=int(fields[21]) * self.page, cpu=usage,
                )
            except (OSError, ValueError, IndexError):
                continue
        if mode == "all":
            self.previous = next_prev
            self.cmd_cache = {k: v for k, v in self.cmd_cache.items() if k in live_keys}
            self.hint_cache = {k: v for k, v in self.hint_cache.items() if k in live_keys}
        elif mode == "pids":
            self.previous = next_prev
            if len(self.cmd_cache) > 1024:
                live_pids = set(all_pids)
                self.cmd_cache = {k: v for k, v in self.cmd_cache.items() if k[0] in live_pids}
                self.hint_cache = {k: v for k, v in self.hint_cache.items() if k[0] in live_pids}
                self.previous = {k: v for k, v in self.previous.items() if k[0] in live_pids}
        return rows, total


def _cpu_deltas(prev_list, curr_list):
    """Compute per-CPU busy %, aggregate busy %, and usr/sys/iowait/irq % from one snapshot."""
    loads = []
    tot_all = tot_busy = tot_user = tot_sys = tot_iow = tot_irq = 0.0
    for prev, curr in zip(prev_list, curr_list):
        du = max(0.0, curr.user - prev.user) + max(0.0, getattr(curr, "nice", 0.0) - getattr(prev, "nice", 0.0))
        ds = max(0.0, curr.system - prev.system)
        di = max(0.0, getattr(curr, "iowait", 0.0) - getattr(prev, "iowait", 0.0))
        dq = max(0.0, getattr(curr, "irq", 0.0) - getattr(prev, "irq", 0.0)) + max(
            0.0, getattr(curr, "softirq", 0.0) - getattr(prev, "softirq", 0.0)
        )
        dst = max(0.0, getattr(curr, "steal", 0.0) - getattr(prev, "steal", 0.0))
        didle = max(0.0, curr.idle - prev.idle)
        busy = du + ds + dq + dst
        total = busy + didle + di
        loads.append(100.0 * busy / total if total > 0 else 0.0)
        tot_all += total
        tot_busy += busy
        tot_user += du
        tot_sys += ds
        tot_iow += di
        tot_irq += dq
    if tot_all > 0:
        cpu = 100.0 * tot_busy / tot_all
        breakdown = dict(
            user=100.0 * tot_user / tot_all,
            system=100.0 * tot_sys / tot_all,
            iowait=100.0 * tot_iow / tot_all,
            irq=100.0 * tot_irq / tot_all,
        )
    else:
        cpu = 0.0
        breakdown = dict(user=0.0, system=0.0, iowait=0.0, irq=0.0)
    return loads, cpu, breakdown


class Host:
    def __init__(self, eager_procs=False):
        require_psutil()
        self.model = _detect_cpu_model()
        self.cores = psutil.cpu_count(logical=False)
        self.cpu_paths, self.ram_paths = sensors()
        self.nvme_paths = nvme_sensors()
        self._dimm_cache = {}
        self.procs = Processes()
        if eager_procs:
            self.procs.sample(mode="all")
        self._prev_times = psutil.cpu_times(percpu=True)
        self._prev_disk_io = None
        self._prev_net_io = None
        self._prev_err = None
        self._prev_drop = None
        self._err_session = 0
        self._drop_session = 0
        self._space_cache = None
        self._space_ts = 0.0
        # Prime disk/net baselines immediately so the first real sample (including --once)
        # computes live transfer rates instead of returning 0.0 MB/s.
        now = time.monotonic()
        self._sample_disk_io(now)
        self._sample_net(now)

    def diagnose(self):
        try:
            disks = sorted(n for n in (psutil.disk_io_counters(perdisk=True) or {}) if is_physical_disk(n))
        except OSError:
            disks = []
        try:
            nics = sorted(n for n in (psutil.net_io_counters(pernic=True) or {}) if is_physical_nic(n))
        except OSError:
            nics = []
        return {
            "cpu_model": self.model,
            "physical_cores": self.cores,
            "cpu_temp_sensors": len(self.cpu_paths),
            "dimm_temp_sensors": len(self.ram_paths),
            "nvme_temp_sensors": len(self.nvme_paths),
            "ecc_exposed": read_ecc() is not None,
            "physical_disks": disks,
            "physical_nics": nics,
        }

    def _sample_disk_space(self, now):
        if self._space_cache is not None and (now - self._space_ts) < _DISK_SPACE_TTL:
            return self._space_cache
        used_tot = free_tot = size_tot = 0
        fullest_pct = None
        fullest_mount = ""
        fallback_pct = None
        fallback_mount = ""
        seen_devs = set()
        found = False
        try:
            parts = psutil.disk_partitions(all=False)
        except OSError:
            parts = []
        for p in parts:
            fstype = (p.fstype or "").lower()
            if fstype in _SKIP_FSTYPES:
                continue
            is_zfs = fstype == "zfs"
            if not is_zfs and (not p.device or not p.device.startswith("/dev/") or p.device.startswith("/dev/loop")):
                continue
            try:
                real_dev = p.device if is_zfs else os.path.realpath(p.device)
            except OSError:
                real_dev = p.device
            if real_dev in seen_devs:
                continue
            seen_devs.add(real_dev)
            try:
                u = psutil.disk_usage(p.mountpoint)
            except OSError:
                continue
            if u.total <= 0:
                continue
            found = True
            used_tot += u.used
            free_tot += u.free
            size_tot += u.total
            if fallback_pct is None or u.percent > fallback_pct:
                fallback_pct = u.percent
                fallback_mount = p.mountpoint
            # Skip tiny /boot or /boot/efi partitions from "Fullest" unless nothing else exists.
            is_tiny_boot = p.mountpoint.startswith("/boot") and u.total < _BOOT_MOUNT_MIN_BYTES
            if not is_tiny_boot and (fullest_pct is None or u.percent > fullest_pct):
                fullest_pct = u.percent
                fullest_mount = p.mountpoint
        if fullest_pct is None:
            fullest_pct, fullest_mount = fallback_pct, fallback_mount
        res = dict(
            used=used_tot if found else None,
            free=free_tot if found else None,
            total=size_tot if found else None,
            fullest_pct=fullest_pct,
            fullest_mount=fullest_mount,
        )
        self._space_cache = res
        self._space_ts = now
        return res

    def _sample_disk_io(self, now):
        try:
            counters = psutil.disk_io_counters(perdisk=True) or {}
        except OSError:
            return None, None
        rd_tot = wr_tot = 0
        found = False
        for name, c in counters.items():
            if is_physical_disk(name):
                rd_tot += c.read_bytes
                wr_tot += c.write_bytes
                found = True
        if not found:
            return None, None
        prev = self._prev_disk_io
        self._prev_disk_io = (now, rd_tot, wr_tot)
        if prev is None:
            return None, None
        dt = now - prev[0]
        if dt <= 0.05:
            return None, None
        return max(0, rd_tot - prev[1]) / dt, max(0, wr_tot - prev[2]) / dt

    def _sample_net(self, now):
        try:
            counters = psutil.net_io_counters(pernic=True) or {}
        except OSError:
            return dict(
                rx_bps=None, tx_bps=None, link_mbps=None, link_up=False,
                err=None, drop=None, err_delta=0, drop_delta=0,
            )
        try:
            stats_map = psutil.net_if_stats() or {}
        except OSError:
            stats_map = {}
        rx_tot = tx_tot = err_tot = drop_tot = 0
        best_mbps = None
        any_up = False
        found = False
        for iface, c in counters.items():
            if not is_physical_nic(iface):
                continue
            found = True
            rx_tot += c.bytes_recv
            tx_tot += c.bytes_sent
            err_tot += c.errin + c.errout
            drop_tot += c.dropin + c.dropout
            up = _nic_is_up(iface, stats_map)
            if up:
                any_up = True
                mbps = _nic_link_mbps(iface)
                if mbps is None:
                    st_i = stats_map.get(iface)
                    if st_i and 0 < st_i.speed <= 1_600_000 and st_i.speed != 65535:
                        mbps = st_i.speed
                if mbps is not None and (best_mbps is None or mbps > best_mbps):
                    best_mbps = mbps
        if not found:
            return dict(
                rx_bps=None, tx_bps=None, link_mbps=None, link_up=False,
                err=None, drop=None, err_delta=0, drop_delta=0,
            )
        err_delta = 0
        drop_delta = 0
        if self._prev_err is not None and err_tot > self._prev_err:
            err_delta = err_tot - self._prev_err
            self._err_session += err_delta
        if self._prev_drop is not None and drop_tot > self._prev_drop:
            drop_delta = drop_tot - self._prev_drop
            self._drop_session += drop_delta
        self._prev_err = err_tot
        self._prev_drop = drop_tot

        prev = self._prev_net_io
        self._prev_net_io = (now, rx_tot, tx_tot)
        if prev is None or (now - prev[0]) <= 0.05:
            rx_bps = tx_bps = None
        else:
            dt = now - prev[0]
            rx_bps = max(0, rx_tot - prev[1]) / dt
            tx_bps = max(0, tx_tot - prev[2]) / dt
        return dict(
            rx_bps=rx_bps, tx_bps=tx_bps, link_mbps=best_mbps,
            link_up=any_up, err=err_tot, drop=drop_tot,
            err_delta=err_delta, drop_delta=drop_delta,
            err_session=self._err_session, drop_session=self._drop_session,
        )

    def _sample_dimms(self):
        out = []
        for addr, path in self.ram_paths:
            val = temperature(path, retries=1, delay=0.015)
            if val is not None:
                self._dimm_cache[addr] = (val, 0)
                out.append((addr, val, False))
            else:
                cached = self._dimm_cache.get(addr)
                if cached is not None and cached[1] < _DIMM_STALE_LIMIT:
                    self._dimm_cache[addr] = (cached[0], cached[1] + 1)
                    out.append((addr, cached[0], True))
                else:
                    self._dimm_cache.pop(addr, None)
                    out.append((addr, None, False))
        return out

    def sample(self, proc_mode="all", gpu_pids=None):
        curr_times = psutil.cpu_times(percpu=True)
        if len(curr_times) == len(self._prev_times):
            loads, cpu, breakdown = _cpu_deltas(self._prev_times, curr_times)
        else:
            loads, cpu = [0.0] * len(curr_times), 0.0
            breakdown = dict(user=0.0, system=0.0, iowait=0.0, irq=0.0)
        self._prev_times = curr_times
        try:
            raw_freqs = psutil.cpu_freq(percpu=True) or []
            freqs = [f.current if (f and f.current > 0) else None for f in raw_freqs]
        except (OSError, NotImplementedError):
            freqs = []
        try:
            loadavg = os.getloadavg()
        except OSError:
            loadavg = None
        processes, proc_count = self.procs.sample(mode=proc_mode, pids=gpu_pids)
        now = time.monotonic()
        space = self._sample_disk_space(now)
        rd_bps, wr_bps = self._sample_disk_io(now)
        nvme_vals = [t for p in self.nvme_paths if (t := temperature(p, retries=0)) is not None]
        storage = dict(space, rd_bps=rd_bps, wr_bps=wr_bps, nvme_max=max(nvme_vals) if nvme_vals else None)
        network = self._sample_net(now)
        return dict(
            model=self.model,
            cores=self.cores,
            cpu=cpu,
            loads=loads,
            breakdown=breakdown,
            freqs=freqs,
            loadavg=loadavg,
            uptime=read_uptime(),
            temps=cpu_temps(self.cpu_paths),
            ram=psutil.virtual_memory(),
            swap=psutil.swap_memory(),
            dimms=self._sample_dimms(),
            ecc=read_ecc(),
            storage=storage,
            network=network,
            processes=processes,
            proc_count=proc_count,
        )


def combined_processes(host_procs, cards, expand=False):
    """Join host and GPU rows.

    expand=False emits one row per PID (all host + GPU processes).
    expand=True emits one row per (PID, GPU) for GPU-attached processes only,
    tagging lightweight NVLink/P2P partner mappings with peer=True.
    """
    attached = {}
    for card in cards:
        for proc in card["procs"] or ():
            attached.setdefault(proc["pid"], []).append(dict(proc, index=card["index"]))
    max_per_pid = {
        pid: max((c["used"] or 0) for c in ctxs)
        for pid, ctxs in attached.items()
    }
    rows = []
    for pid in host_procs.keys() | attached.keys():
        base = host_procs.get(pid) or dict(
            pid=pid, name="[unavailable]", label="[unavailable]", cmdline="[unavailable]",
            user="-", state="-", threads=None, rss=None, cpu=None,
        )
        contexts = attached.get(pid, [])
        groups = [[ctx] for ctx in contexts] if expand else [contexts]
        for group in groups:
            sizes = [ctx["used"] for ctx in group]
            total = sum(sizes) if sizes and None not in sizes else None
            rates = {
                k: max((ctx[k] for ctx in group if ctx[k] is not None), default=None)
                for k in ("gpu", "mem", "enc", "dec")
            }
            peer = False
            if expand and len(group) == 1:
                ctx = group[0]
                used = ctx["used"] or 0
                pid_max = max_per_pid.get(pid, 0)
                if (
                    0 < used <= _PEER_MAX_BYTES
                    and pid_max >= max(_PRIMARY_MIN_BYTES, used * 4)
                    and ctx.get("gpu") in (None, 0)
                ):
                    peer = True
            rows.append(dict(
                base, **rates, vram=total, peer=peer,
                devices=[ctx["index"] for ctx in group],
                kind="+".join(sorted({t for ctx in group for t in ctx["type"].split("+")})),
            ))
    return rows
