"""Dashboard state, history ring buffers, session peaks, and TOML config."""

from collections import defaultdict, deque
from dataclasses import dataclass
import os
from pathlib import Path
import tempfile
import threading
import time

try:
    import tomllib
except ImportError:
    tomllib = None


LAYOUTS = ("auto", "stack", "table", "grid3", "grid2")
LAYOUT_LABELS = {
    "auto": "Auto (Rows)",
    "stack": "Expanded",
    "table": "Compact",
    "grid3": "3x3 Grid",
    "grid2": "2-Col Cards",
}
THEMES = ("dark", "transparent", "light", "cvd", "solid", "nvtop")
THEME_LABELS = {
    "dark": "Dark",
    "transparent": "Transparent",
    "light": "Light",
    "cvd": "CVD",
    "solid": "Solid",
    "nvtop": "nvtop",
}
GRAPHS = (
    ("gpu", "Load"),
    ("fill", "VRAM"),
    ("mem", "MC%"),
    ("junction", "VRAM\u00b0"),
    ("core", "Core\u00b0"),
    ("watts", "Power"),
    ("clock", "Core MHz"),
    ("mclock", "Mem MHz"),
    ("fan", "Fan"),
)
SORT = {
    "a": "Auto",
    "c": "CPU",
    "m": "RAM",
    "v": "VRAM",
    "g": "GPU/card",
    "p": "PID",
}
SECTIONS = (
    ("ram", "System RAM, Swap & DIMMs"),
    ("gpus", "GPUs"),
    ("cpu", "CPU & Threads"),
    ("summary", "Rig Averages & Outliers"),
    ("storage", "Storage & Network"),
    ("gpu_procs", "GPU Processes"),
)
SECTION_KEYS = tuple(k for k, _ in SECTIONS)
HISTORY_MAX = 300  # 5 minutes at 1s refresh


def config_path(override=None):
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "rigtop" / "config.toml"


def _parse_flat_toml(text):
    """Minimal Python 3.10 fallback for RigTop's flat TOML config + [thresholds] table."""
    data = {}
    section = data
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sec_name = line[1:-1].strip()
            if sec_name:
                target = data.setdefault(sec_name, {})
                if isinstance(target, dict):
                    section = target
            continue
        if "=" not in line:
            continue
        key, val_raw = line.split("=", 1)
        key = key.strip()
        val_raw = val_raw.strip()
        if not key:
            continue
        if val_raw.lower() == "true":
            val = True
        elif val_raw.lower() == "false":
            val = False
        elif len(val_raw) >= 2 and val_raw[0] == val_raw[-1] and val_raw[0] in ('"', "'"):
            val = val_raw[1:-1]
        else:
            try:
                val = int(val_raw) if "." not in val_raw else float(val_raw)
            except ValueError:
                continue
        section[key] = val
    return data


@dataclass
class View:
    layout: str = "auto"
    theme: str = "dark"
    gpu_scroll: int = 0
    gpu_page: int = 1
    focus: str | None = None
    gpu_list: bool = False
    gpu_proc_offset: int = 0
    gpu_proc_page: int = 1
    hide_peers: bool = False
    filter_focus: bool = False
    processes: bool = False
    sort: str = "a"
    reverse: bool = False
    proc_offset: int = 0
    proc_page: int = 1
    query: str = ""
    editing: bool = False
    cmdline: bool = False
    detail: bool = False
    threads_ghz: bool = False
    charts: bool = False
    chart_scroll: int = 0
    chart_page: int = 1
    graph: int = 0
    paused: bool = False
    help: bool = False
    menu: bool = False
    menu_cursor: int = 0
    show_ram: bool = True
    show_gpus: bool = True
    show_cpu: bool = True
    show_summary: bool = True
    show_storage: bool = True
    show_gpu_procs: bool = True
    phantom_gpu: bool = False

    def section_enabled(self, key):
        return bool(getattr(self, f"show_{key}", True))

    def set_section(self, key, enabled):
        if key in SECTION_KEYS:
            setattr(self, f"show_{key}", bool(enabled))

    def toggle_section(self, key):
        if key in SECTION_KEYS:
            cur = self.section_enabled(key)
            setattr(self, f"show_{key}", not cur)
            return not cur
        return True

    def reset_sections(self):
        for key in SECTION_KEYS:
            setattr(self, f"show_{key}", True)

    def apply_config(self, data):
        layout = data.get("layout")
        if layout in LAYOUTS:
            self.layout = layout
        theme = data.get("theme")
        if theme in THEMES:
            self.theme = theme
        if isinstance(data.get("gpu_list"), bool):
            self.gpu_list = data["gpu_list"]
        if isinstance(data.get("detail"), bool):
            self.detail = data["detail"]
        if isinstance(data.get("hide_peers"), bool):
            self.hide_peers = data["hide_peers"]
        if isinstance(data.get("cmdline"), bool):
            self.cmdline = data["cmdline"]
        if isinstance(data.get("charts"), bool):
            self.charts = data["charts"]
        graph = data.get("graph")
        if isinstance(graph, int) and not isinstance(graph, bool) and 0 <= graph < len(GRAPHS):
            self.graph = graph
        sort = data.get("sort")
        if sort in SORT:
            self.sort = sort
        if isinstance(data.get("reverse"), bool):
            self.reverse = data["reverse"]
        for key in SECTION_KEYS:
            val = data.get(f"show_{key}")
            if isinstance(val, bool):
                setattr(self, f"show_{key}", val)


def load_config(override=None):
    path = config_path(override)
    if not path.is_file():
        return {}
    if tomllib is not None:
        try:
            with open(path, "rb") as fh:
                data = tomllib.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}
    try:
        return _parse_flat_toml(path.read_text(encoding="utf-8"))
    except OSError:
        return {}


def save_config(view, expected_dimms=None, thresholds=None, override=None):
    path = config_path(override)
    lines = [
        "# RigTop user preferences (saved via Shift+S)",
        f'layout = "{view.layout}"',
        f'theme = "{view.theme}"',
        f"gpu_list = {'true' if view.gpu_list else 'false'}",
        f"detail = {'true' if view.detail else 'false'}",
        f"hide_peers = {'true' if view.hide_peers else 'false'}",
        f"cmdline = {'true' if view.cmdline else 'false'}",
        f"charts = {'true' if view.charts else 'false'}",
        f"graph = {view.graph}",
        f'sort = "{view.sort}"',
        f"reverse = {'true' if view.reverse else 'false'}",
    ] + [
        f"show_{key} = {'true' if view.section_enabled(key) else 'false'}"
        for key in SECTION_KEYS
    ]
    if isinstance(expected_dimms, int) and expected_dimms > 0:
        lines.append(f"expected_dimms = {expected_dimms}")
    if isinstance(thresholds, dict) and thresholds:
        lines.append("")
        lines.append("[thresholds]")
        for k, v in sorted(thresholds.items()):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                lines.append(f"{k} = {v}")
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "\n".join(lines) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".rigtop-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def history_value(card, metric):
    """Store raw physical values (W, MHz, deg C, %) for history charts."""
    return card.get(metric)


class State:
    """Holds current telemetry snapshot, history buffers, peaks, and transient toast."""

    def __init__(self, hostname=None, expected_dimms=None, thresholds=None, interval=1.0):
        self.view = View()
        self.history = defaultdict(lambda: deque(maxlen=HISTORY_MAX))
        self.hostname = hostname or (
            os.uname().nodename.split(".")[0] if hasattr(os, "uname") else os.environ.get("COMPUTERNAME", "host")
        )
        self.expected_dimms = expected_dimms if isinstance(expected_dimms, int) and expected_dimms > 0 else None
        self.thresholds = dict(thresholds) if isinstance(thresholds, dict) else {}
        self.interval = float(interval)
        self.host = None
        self.cards = []
        self.note = ""
        self.clock = ""
        self.sampler_error = ""
        self.last_sample_ts = 0.0
        self.peaks = {}  # (card_id, metric) -> float
        self.rig_peaks = {}  # 'watts' | 'junction' | 'core' -> float
        self.io_peaks = {}  # 'disk_rd' | 'disk_wr' | 'net_rx' | 'net_tx' -> float (bytes/s)
        self.toast_text = ""
        self.toast_until = 0.0
        self._toast_lock = threading.Lock()
        self._update_checking = False
        self.gpu_hitboxes = []  # list of (y0, y1, x0, x1, card_id)
        self.gpu_proc_box = None  # (y0, y1, x0, x1) when persistent compact GPU process box is visible
        self.gpu_cards_overflow = False

    def set_toast(self, text, duration=2.2):
        with self._toast_lock:
            self.toast_text = text
            self.toast_until = time.monotonic() + duration

    def active_toast(self):
        with self._toast_lock:
            if self.toast_text and time.monotonic() < self.toast_until:
                return self.toast_text
            self.toast_text = ""
            return ""

    def reset_peaks(self):
        self.peaks.clear()
        self.rig_peaks.clear()
        self.io_peaks.clear()
        for card in self.cards:
            cid = card["id"]
            for key in ("junction", "core", "watts"):
                val = card.get(key)
                if val is not None:
                    self.peaks[(cid, key)] = val
        self._update_rig_peaks()
        self.set_toast("Session peaks reset")

    def select_gpu(self, step):
        ids = [None] + [g["id"] for g in self.cards if g["id"]]
        idx = ids.index(self.view.focus) if self.view.focus in ids else 0
        self.view.focus = ids[(idx + step) % len(ids)]
        if self.view.focus is None:
            self.view.filter_focus = False

    def focus_index(self, index):
        target = next((g["id"] for g in self.cards if g["index"] == index), None)
        if target is None:
            return
        self.view.focus = None if self.view.focus == target else target
        if self.view.focus is None:
            self.view.filter_focus = False

    def focused_card(self):
        if not self.view.focus:
            return None
        return next((g for g in self.cards if g["id"] == self.view.focus), None)

    def _update_rig_peaks(self):
        j_vals = [g["junction"] for g in self.cards if g.get("junction") is not None]
        if j_vals:
            mx = max(j_vals)
            self.rig_peaks["junction"] = max(self.rig_peaks.get("junction", mx), mx)
        c_vals = [g["core"] for g in self.cards if g.get("core") is not None]
        if c_vals:
            mx = max(c_vals)
            self.rig_peaks["core"] = max(self.rig_peaks.get("core", mx), mx)
        w_vals = [g["watts"] for g in self.cards if g.get("watts") is not None]
        if w_vals:
            tot = sum(w_vals)
            self.rig_peaks["watts"] = max(self.rig_peaks.get("watts", tot), tot)

    def update(self, host, cards, note=""):
        self.host = host
        self.cards = cards
        self.note = note
        self.clock = time.strftime("%H:%M:%S")
        now_m = time.monotonic()
        self.last_sample_ts = now_m
        self.history["time"].append(now_m)
        self.history["cpu"].append(host["cpu"])
        self.history["cpu_temp"].append(host["temps"]["primary"][1])
        ram = host["ram"]
        ram_total = ram.total or 1
        ram_used_pct = 100.0 * max(0, ram.total - ram.available) / ram_total
        self.history["ram"].append(ram_used_pct)
        sto = host.get("storage") or {}
        net = host.get("network") or {}
        for k, val in (
            ("disk_rd", sto.get("rd_bps")),
            ("disk_wr", sto.get("wr_bps")),
            ("net_rx", net.get("rx_bps")),
            ("net_tx", net.get("tx_bps")),
        ):
            if val is not None:
                prev = self.io_peaks.get(k)
                if prev is None or val > prev:
                    self.io_peaks[k] = val

        for card in cards:
            card["fill"] = (
                100.0 * card["used"] / card["total"]
                if card.get("total") and card.get("used") is not None
                else None
            )
            card["id"] = card.get("uuid") or card.get("bus") or f"gpu-{card['index']}"
            cid = card["id"]
            for metric, _ in GRAPHS:
                self.history[(cid, metric)].append(history_value(card, metric))
            for key in ("junction", "core", "watts"):
                val = card.get(key)
                if val is not None:
                    prev = self.peaks.get((cid, key))
                    if prev is None or val > prev:
                        self.peaks[(cid, key)] = val

        if self.view.focus and not any(g["id"] == self.view.focus for g in cards):
            self.view.focus = None
            self.view.filter_focus = False

        loads = [g["gpu"] for g in cards if g.get("gpu") is not None]
        self.history["gpu"].append(sum(loads) / len(loads) if loads else None)
        memory = [g for g in cards if g.get("fill") is not None]
        self.history["fill"].append(
            100.0 * sum(g["used"] for g in memory) / sum(g["total"] for g in memory)
            if memory else None
        )
        for key in ("junction", "core"):
            vals = [g[key] for g in cards if g.get(key) is not None]
            self.history[key].append(max(vals, default=None))
        powered = [g for g in cards if g.get("limit") and g.get("watts") is not None]
        self.history["watts"].append(
            100.0 * sum(g["watts"] for g in powered) / sum(g["limit"] for g in powered)
            if powered else None
        )
        self._update_rig_peaks()
