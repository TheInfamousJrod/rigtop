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
        self._dimm_cache = {}
        self.procs = Processes()
        self.procs.sample(mode="all")
        self._prev_times = psutil.cpu_times(percpu=True)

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
        return dict(
            model=self.model, cores=self.cores, loads=loads, cpu=cpu, breakdown=breakdown,
            freqs=freqs, loadavg=loadavg, uptime=read_uptime(),
            temps=cpu_temps(self.cpu_paths), ram=psutil.virtual_memory(),
            swap=psutil.swap_memory(), dimms=self._sample_dimms(), ecc=read_ecc(),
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
