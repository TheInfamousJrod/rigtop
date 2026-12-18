"""Linux CPU, memory, DIMM, ECC, and process telemetry."""

from functools import lru_cache
import os
from pathlib import Path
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


_SECRET_FLAGS = frozenset({
    "--api-key", "--apikey", "--api_key", "--token", "--access-token",
    "--auth-token", "--hf-token", "--huggingface-token", "--bearer",
    "--password", "--passwd", "--pass", "--secret", "--client-secret",
    "--key", "--auth", "-k",
})
_SECRET_ASSIGN = re.compile(
    r"(?i)^(--?[a-z0-9_-]*(?:key|token|secret|pass(?:word|wd)?|auth)|"
    r"[a-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|AUTH))=(.+)$"
)
_MODEL_FLAGS = frozenset({"-m", "--model", "--model-path", "--served-model-name"})
_DIMM_STALE_LIMIT = 2
_PEER_MAX_BYTES = 512 * (1 << 20)
_PRIMARY_MIN_BYTES = 1 << 30
_DISK_SPACE_TTL = 10.0
_PART_DISK_RE = re.compile(r"^(?:nvme\d+n\d+p\d+|(?:sd|hd|vd|xvd)[a-z]+\d+|mmcblk\d+p\d+)$")
_SKIP_DISK_PREFIXES = ("loop", "ram", "zram", "dm-", "md", "sr", "fd")
_SKIP_NIC_PREFIXES = (
    "lo", "docker", "br-", "veth", "virbr", "tailscale", "wg",
    "tun", "tap", "cni", "flannel", "cali", "kube", "sit", "gre", "ip6tnl",
)
_SKIP_FSTYPES = frozenset({"squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs", "autofs"})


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
    return not _PART_DISK_RE.match(name)


def is_physical_nic(name):
    if not name or name == "lo":
        return False
    return not name.startswith(_SKIP_NIC_PREFIXES)


def _nic_link_mbps(iface):
    txt = read_text(f"/sys/class/net/{iface}/speed")
    if not txt:
        return None
    try:
        val = int(txt)
    except ValueError:
        return None
    if val <= 0 or val == 65535 or val > 400000:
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


def _redact_tokens(tokens):
    out = []
    hide_next = False
    for tok in tokens:
        if hide_next:
            out.append("[redacted]")
            hide_next = False
            continue
        low = tok.lower()
        if low in _SECRET_FLAGS and tok != "-k":
            out.append(tok)
            hide_next = True
            continue
        m = _SECRET_ASSIGN.match(tok)
        if m:
            out.append(f"{m.group(1)}=[redacted]")
            continue
        out.append(tok)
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
    model = None
    served = None
    for i, tok in enumerate(args):
        if tok == "--served-model-name" and i + 1 < len(args):
            served = args[i + 1]
        elif tok.startswith("--served-model-name="):
            served = tok.split("=", 1)[1]
        elif tok in _MODEL_FLAGS and i + 1 < len(args) and model is None:
            model = _short_path(args[i + 1])
        elif tok.startswith(("--model=", "--model-path=")) and model is None:
            model = _short_path(tok.split("=", 1)[1])
    tag = served or model
    if tag:
        for ext in (".gguf", ".safetensors", ".pt", ".bin"):
            if tag.endswith(ext):
                tag = tag[:-len(ext)]
        return f"{exe} ({tag})", full

    if re.match(r"^python(\d+(\.\d+)*)?$", exe) and args:
        if args[0] == "-m" and len(args) >= 2:
            return f"python -m {args[1]}", full
        script = next((a for a in args if not a.startswith("-")), None)
        if script:
            return f"python {_short_path(script)}", full

    if exe in ("node", "nodejs", "bun", "deno", "bash", "sh") and args:
        script = next((a for a in args if not a.startswith("-")), None)
        if script:
            return f"{exe} {_short_path(script)}", full

    return exe or fallback, full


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
                    uid = os.fstat(file.fileno()).st_uid
                comm, _, rest = raw.rpartition(b")")
                fields = rest.split()  # starts at field 3 (state)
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
                else:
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
        elif mode == "pids":
            self.previous = next_prev
            if len(self.cmd_cache) > 1024:
                live_pids = set(all_pids)
                self.cmd_cache = {k: v for k, v in self.cmd_cache.items() if k[0] in live_pids}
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
    def __init__(self):
        self.model = next(
            (s.partition(":")[2].strip() for s in read_text("/proc/cpuinfo").splitlines()
             if s.startswith("model name")),
            "CPU",
        )
        self.cores = psutil.cpu_count(logical=False)
        self.cpu_paths, self.ram_paths = sensors()
        self.nvme_paths = nvme_sensors()
        self._dimm_cache = {}
        self.procs = Processes()
        self.procs.sample(mode="all")
        self._prev_times = psutil.cpu_times(percpu=True)
        self._prev_disk_io = None  # (ts, read_bytes, write_bytes)
        self._prev_net_io = None   # (ts, rx_bytes, tx_bytes)
        self._space_cache = None
        self._space_ts = 0.0

    def _sample_disk_space(self, now):
        if self._space_cache is not None and (now - self._space_ts) < _DISK_SPACE_TTL:
            return self._space_cache
        used_tot = free_tot = size_tot = 0
        fullest_pct = None
        fullest_mount = ""
        seen_devs = set()
        found = False
        try:
            parts = psutil.disk_partitions(all=False)
        except OSError:
            parts = []
        for p in parts:
            if not p.device or not p.device.startswith("/dev/") or p.device.startswith("/dev/loop"):
                continue
            if (p.fstype or "").lower() in _SKIP_FSTYPES:
                continue
            try:
                real_dev = os.path.realpath(p.device)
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
            if fullest_pct is None or u.percent > fullest_pct:
                fullest_pct = u.percent
                fullest_mount = p.mountpoint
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
            return 0.0, 0.0
        dt = now - prev[0]
        if dt <= 0.05:
            return 0.0, 0.0
        return max(0, rd_tot - prev[1]) / dt, max(0, wr_tot - prev[2]) / dt

    def _sample_net(self, now):
        try:
            counters = psutil.net_io_counters(pernic=True) or {}
        except OSError:
            return dict(rx_bps=None, tx_bps=None, link_mbps=None, link_up=False, err=None, drop=None)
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
                    if st_i and 0 < st_i.speed <= 400000 and st_i.speed != 65535:
                        mbps = st_i.speed
                if mbps is not None and (best_mbps is None or mbps > best_mbps):
                    best_mbps = mbps
        if not found:
            return dict(rx_bps=None, tx_bps=None, link_mbps=None, link_up=False, err=None, drop=None)
        prev = self._prev_net_io
        self._prev_net_io = (now, rx_tot, tx_tot)
        if prev is None or (now - prev[0]) <= 0.05:
            rx_bps = tx_bps = 0.0
        else:
            dt = now - prev[0]
            rx_bps = max(0, rx_tot - prev[1]) / dt
            tx_bps = max(0, tx_tot - prev[2]) / dt
        return dict(
            rx_bps=rx_bps, tx_bps=tx_bps, link_mbps=best_mbps,
            link_up=any_up, err=err_tot, drop=drop_tot,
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
            freqs = [f.current for f in psutil.cpu_freq(percpu=True) or [] if f.current > 0]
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
            model=self.model, cores=self.cores, loads=loads, cpu=cpu, breakdown=breakdown,
            freqs=freqs, loadavg=loadavg, uptime=read_uptime(),
            temps=cpu_temps(self.cpu_paths), ram=psutil.virtual_memory(),
            swap=psutil.swap_memory(), dimms=self._sample_dimms(), ecc=read_ecc(),
            storage=storage, network=network,
            processes=processes, proc_count=proc_count,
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
