"""CLI entrypoint, curses UI loop, themes, JSON/diagnose exporters, and background sampler."""

import argparse
from contextlib import ExitStack
try:
    import curses
except ImportError:
    curses = None
import json
import os
import platform
import shutil
import signal
import sys
import threading
import time
import urllib.error
import urllib.request

from . import __version__
from .gpu import Nvidia
from .gpu_drm import DrmGpus
from .host import Host, require_psutil
from .layout import render
from .state import (
    GRAPHS,
    LAYOUTS,
    LAYOUT_LABELS,
    SECTION_KEYS,
    SECTIONS,
    SORT,
    THEMES,
    THEME_LABELS,
    State,
    load_config,
    save_config,
)
from .thermals import MemoryChannels
from .widgets import ASCII, UNICODE, plain, text_width

_RELEASE_API = "https://api.github.com/repos/TheInfamousJrod/rigtop/releases/latest"


def palette(no_color=False, theme="dark"):
    bold = curses.A_BOLD
    dim_attr = getattr(curses, "A_DIM", 0)
    styles_out = {
        "brand": curses.A_REVERSE | bold,
        "keys": curses.A_REVERSE,
        "keycap": curses.A_REVERSE | bold,
        "bold": bold,
        "aqua_bold": bold,
        "mint_bold": bold,
        "blue_bold": bold,
        "gold_bold": bold,
        "violet_bold": bold,
        "border_focus": bold,
        "border_partner": bold,
        "modal_pad": 0,
        "crit": curses.A_REVERSE | bold,
        "badge_warn": curses.A_REVERSE,
        "badge_crit": curses.A_REVERSE | bold,
        "badge_nv": bold,
        "badge_nv_focus": curses.A_REVERSE | bold,
        "tpill_dim": dim_attr,
        "tpill_mint": bold,
        "tpill_gold": bold,
        "tpill_amber": curses.A_REVERSE,
        "tpill_orange": curses.A_REVERSE | bold,
        "tpill_crit": curses.A_REVERSE | bold,
        "mint": 0,
        "nvbar": 0,
        "blue": 0,
        "teal": 0,
        "aqua": 0,
        "violet": 0,
        "gold": 0,
        "amber": bold,
        "orange": bold,
        "plain": 0,
        "dim": dim_attr,
        "peer": dim_attr,
        "track": dim_attr,
        "warn_guide": dim_attr,
        "border": dim_attr,
    }
    if no_color or not curses.has_colors():
        return styles_out
    curses.start_color()
    try:
        curses.use_default_colors()
        term_bg = -1
    except curses.error:
        term_bg = curses.COLOR_BLACK

    if curses.COLORS >= 256:
        if theme == "light":
            bg = 255
            spec = {
                "plain": (235, bg, 0),
                "bold": (232, bg, bold),
                "dim": (243, bg, 0),
                "peer": (246, bg, 0),
                "track": (250, bg, 0),
                "border": (248, bg, 0),
                "border_focus": (30, bg, bold),
                "border_partner": (37, bg, bold),
                "modal_pad": (235, 253, 0),
                "warn_guide": (130, bg, 0),
                "brand": (255, 30, bold),
                "keys": (235, 252, 0),
                "keycap": (24, 252, bold),
                "mint": (29, bg, bold),
                "mint_bold": (22, bg, bold),
                "nvbar": (28, bg, 0),
                "blue": (25, bg, 0),
                "blue_bold": (20, bg, bold),
                "teal": (30, bg, 0),
                "aqua": (30, bg, bold),
                "aqua_bold": (24, bg, bold),
                "violet": (91, bg, 0),
                "violet_bold": (54, bg, bold),
                "gold": (136, bg, bold),
                "gold_bold": (130, bg, bold),
                "amber": (166, bg, bold),
                "orange": (202, bg, bold),
                "crit": (160, bg, bold),
                "badge_nv": (24, 195, bold),
                "badge_nv_focus": (255, 30, bold),
                "badge_warn": (232, 220, bold),
                "badge_crit": (255, 160, bold),
                "tpill_dim": (242, 252, 0),
                "tpill_mint": (22, 194, bold),
                "tpill_gold": (94, 229, bold),
                "tpill_amber": (232, 220, bold),
                "tpill_orange": (255, 202, bold),
                "tpill_crit": (255, 160, bold),
            }
        elif theme == "cvd":
            # Okabe-Ito-inspired palette separating cool cyan/blue, warm gold, and magenta/vermilion.
            bg = 233
            spec = {
                "plain": (252, bg, 0),
                "bold": (255, bg, bold),
                "dim": (245, bg, 0),
                "peer": (241, bg, 0),
                "track": (238, bg, 0),
                "border": (240, bg, 0),
                "border_focus": (81, bg, bold),
                "border_partner": (37, bg, bold),
                "modal_pad": (252, 232, 0),
                "warn_guide": (178, bg, 0),
                "brand": (232, 81, bold),
                "keys": (250, 235, 0),
                "keycap": (81, 235, bold),
                "mint": (81, bg, bold),
                "mint_bold": (117, bg, bold),
                "nvbar": (81, bg, 0),
                "blue": (75, bg, 0),
                "blue_bold": (117, bg, bold),
                "teal": (38, bg, 0),
                "aqua": (81, bg, bold),
                "aqua_bold": (81, bg, bold),
                "violet": (177, bg, 0),
                "violet_bold": (213, bg, bold),
                "gold": (220, bg, bold),
                "gold_bold": (227, bg, bold),
                "amber": (214, bg, bold),
                "orange": (204, bg, bold),
                "crit": (198, bg, bold),
                "badge_nv": (81, 24, bold),
                "badge_nv_focus": (232, 81, bold),
                "badge_warn": (232, 220, bold),
                "badge_crit": (255, 198, bold),
                "tpill_dim": (245, 235, 0),
                "tpill_mint": (117, 235, bold),
                "tpill_gold": (232, 220, bold),
                "tpill_amber": (232, 214, bold),
                "tpill_orange": (255, 168, bold),
                "tpill_crit": (255, 198, bold),
            }
        else:
            bg = term_bg if theme == "transparent" else 233
            spec = {
                "plain": (252, bg, 0),
                "bold": (255, bg, bold),
                "dim": (245, bg, 0),
                "peer": (241, bg, 0),
                "track": (238, bg, 0),
                "border": (240, bg, 0),
                "border_focus": (87, bg, bold),
                "border_partner": (37, bg, bold),
                "modal_pad": (252, 232, 0),
                "warn_guide": (131, bg, 0),
                "brand": (233, 80, bold),
                "keys": (250, 235, 0),
                "keycap": (87, 235, bold),
                "mint": (79, bg, bold),
                "mint_bold": (121, bg, bold),
                "nvbar": (40, bg, 0),
                "blue": (111, bg, 0),
                "blue_bold": (153, bg, bold),
                "teal": (37, bg, 0),
                "aqua": (87, bg, bold),
                "aqua_bold": (87, bg, bold),
                "violet": (183, bg, 0),
                "violet_bold": (219, bg, bold),
                "gold": (221, bg, bold),
                "gold_bold": (222, bg, bold),
                "amber": (214, bg, bold),
                "orange": (208, bg, bold),
                "crit": (196, bg, bold),
                "badge_nv": (87, 23, bold),
                "badge_nv_focus": (232, 87, bold),
                "badge_warn": (232, 214, bold),
                "badge_crit": (255, 196, bold),
                "tpill_dim": (245, 235, 0),
                "tpill_mint": (121, 235, bold),
                "tpill_gold": (221, 58, bold),
                "tpill_amber": (232, 214, bold),
                "tpill_orange": (232, 208, bold),
                "tpill_crit": (255, 196, bold),
            }
    else:
        bg = term_bg
        spec = {
            "plain": (-1, bg, 0),
            "bold": (-1, bg, bold),
            "dim": (-1, bg, dim_attr),
            "peer": (-1, bg, dim_attr),
            "track": (-1, bg, dim_attr),
            "border": (-1, bg, dim_attr),
            "border_focus": (curses.COLOR_CYAN, bg, bold),
            "border_partner": (curses.COLOR_BLUE, bg, bold),
            "modal_pad": (-1, bg, 0),
            "warn_guide": (curses.COLOR_YELLOW, bg, dim_attr),
            "brand": (curses.COLOR_BLACK, curses.COLOR_CYAN, bold),
            "keys": (curses.COLOR_WHITE, curses.COLOR_BLACK, 0),
            "keycap": (curses.COLOR_CYAN, curses.COLOR_BLACK, bold),
            "mint": (curses.COLOR_GREEN, bg, bold),
            "mint_bold": (curses.COLOR_GREEN, bg, bold),
            "nvbar": (curses.COLOR_GREEN, bg, 0),
            "blue": (curses.COLOR_BLUE, bg, 0),
            "blue_bold": (curses.COLOR_BLUE, bg, bold),
            "teal": (curses.COLOR_CYAN, bg, 0),
            "aqua": (curses.COLOR_CYAN, bg, bold),
            "aqua_bold": (curses.COLOR_CYAN, bg, bold),
            "violet": (curses.COLOR_MAGENTA, bg, 0),
            "violet_bold": (curses.COLOR_MAGENTA, bg, bold),
            "gold": (curses.COLOR_YELLOW, bg, bold),
            "gold_bold": (curses.COLOR_YELLOW, bg, bold),
            "amber": (curses.COLOR_YELLOW, bg, bold),
            "orange": (curses.COLOR_RED, bg, 0),
            "crit": (curses.COLOR_RED, bg, bold),
            "badge_nv": (curses.COLOR_CYAN, curses.COLOR_BLACK, bold),
            "badge_nv_focus": (curses.COLOR_BLACK, curses.COLOR_CYAN, bold),
            "badge_warn": (curses.COLOR_BLACK, curses.COLOR_YELLOW, bold),
            "badge_crit": (curses.COLOR_WHITE, curses.COLOR_RED, bold),
            "tpill_dim": (curses.COLOR_WHITE, curses.COLOR_BLACK, dim_attr),
            "tpill_mint": (curses.COLOR_GREEN, curses.COLOR_BLACK, bold),
            "tpill_gold": (curses.COLOR_YELLOW, curses.COLOR_BLACK, bold),
            "tpill_amber": (curses.COLOR_BLACK, curses.COLOR_YELLOW, bold),
            "tpill_orange": (curses.COLOR_BLACK, curses.COLOR_RED, bold),
            "tpill_crit": (curses.COLOR_WHITE, curses.COLOR_RED, bold),
        }

    for idx, (role, (fg, pair_bg, attr)) in enumerate(spec.items(), start=1):
        if idx >= curses.COLOR_PAIRS:
            break
        try:
            curses.init_pair(idx, fg, pair_bg)
            styles_out[role] = curses.color_pair(idx) | attr
        except curses.error:
            pass
    return styles_out


class Sampler:
    """Daemon thread that polls NVML/NvAPI/DRM/procfs off the curses UI thread."""

    def __init__(self, gpu, drm, channels, host, note, interval, state):
        self._gpu = gpu
        self._drm = drm
        self._channels = channels
        self._host = host
        self._note = note
        self._interval = interval
        self._state = state
        self.lock = threading.Lock()
        self.snapshot = None  # (host_dict, cards_list, note, seq, error_text)
        self.seq = 0
        self.last_error = ""
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, name="rigtop-sampler", daemon=True)

    def poll_once(self):
        cards = self._gpu.sample() if self._gpu else []
        if self._channels and cards:
            self._channels.fill(cards)
        if self._drm:
            next_idx = (max(c["index"] for c in cards) + 1) if cards else 0
            cards.extend(self._drm.sample(start_index=next_idx))
        gpu_pids = {p["pid"] for c in cards for p in (c.get("procs") or ())}
        if self._state.view.processes:
            mode = "all"
        elif gpu_pids:
            # Always resolve active GPU-attached PIDs to prevent cross-thread mode downgrade races.
            mode = "pids"
        else:
            mode = "count"
        host_data = self._host.sample(proc_mode=mode, gpu_pids=gpu_pids)
        with self.lock:
            self.seq += 1
            self.last_error = ""
            self.snapshot = (host_data, cards, self._note, self.seq, "")

    def start(self):
        self._thread.start()

    def trigger(self):
        self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.5)
        return not self._thread.is_alive()

    def _run(self):
        while not self._stop.is_set():
            self._wake.clear()
            started = time.monotonic()
            if not self._state.view.paused:
                try:
                    self.poll_once()
                except Exception as exc:
                    err = f"{type(exc).__name__}: {exc}"
                    with self.lock:
                        self.last_error = err
                        if self.snapshot is not None:
                            h_d, c_l, nt, sq, _ = self.snapshot
                            self.snapshot = (h_d, c_l, nt, sq + 1, err)
                            self.seq = sq + 1
            wait = max(0.05, self._interval - (time.monotonic() - started))
            self._wake.wait(timeout=wait)


def _scroll_active(state, delta, h, w):
    v = state.view
    if v.processes:
        v.proc_offset = max(0, v.proc_offset + delta)
    elif v.charts:
        v.chart_scroll = max(0, v.chart_scroll + delta)
    elif v.gpu_list:
        v.gpu_proc_offset = max(0, v.gpu_proc_offset + delta)
    elif not state.gpu_cards_overflow and state.gpu_proc_box is not None:
        v.gpu_proc_offset = max(0, v.gpu_proc_offset + delta)
    else:
        v.gpu_scroll = max(0, v.gpu_scroll + delta)


def handle_key(state, key, sampler, h, w, config_override=None, update_fn=None):
    v = state.view
    if v.editing:
        if key in ("\n", "\r", getattr(curses, "KEY_ENTER", None)):
            v.editing = False
        elif key == "\x1b":
            v.editing = False
            v.query = ""
            v.proc_offset = v.gpu_proc_offset = 0
        elif key in ("\b", "\x7f", getattr(curses, "KEY_BACKSPACE", None)):
            v.query = v.query[:-1]
            v.proc_offset = v.gpu_proc_offset = 0
        elif isinstance(key, str) and len(key) == 1 and key.isprintable():
            v.query = (v.query + key)[:48]
            v.proc_offset = v.gpu_proc_offset = 0
        return True

    if v.menu:
        if key in ("\x1b", "v"):
            v.menu = False
        elif key == "q":
            return False
        elif key in (getattr(curses, "KEY_UP", None), "k"):
            v.menu_cursor = (v.menu_cursor - 1) % len(SECTIONS)
        elif key in (getattr(curses, "KEY_DOWN", None), "j"):
            v.menu_cursor = (v.menu_cursor + 1) % len(SECTIONS)
        elif key in (" ", "\n", "\r", getattr(curses, "KEY_ENTER", None)):
            sec_key, sec_lbl = SECTIONS[v.menu_cursor]
            on = v.toggle_section(sec_key)
            state.set_toast(f"{sec_lbl}: {'ON' if on else 'OFF'}")
        elif isinstance(key, str) and key in "123456":
            idx = int(key) - 1
            v.menu_cursor = idx
            sec_key, sec_lbl = SECTIONS[idx]
            on = v.toggle_section(sec_key)
            state.set_toast(f"{sec_lbl}: {'ON' if on else 'OFF'}")
        elif key in ("a", "0"):
            v.reset_sections()
            state.set_toast("All panels shown")
        elif key == "S":
            try:
                path = save_config(v, state.expected_dimms, state.thresholds, override=config_override)
                state.set_toast(f"Saved {path.name}")
            except OSError as exc:
                state.set_toast(f"Save failed: {exc}")
        return True

    if v.help:
        if key in ("?", "\x1b", "q", " "):
            v.help = False
        elif key == "$":
            v.help = False
            v.phantom_gpu = not v.phantom_gpu
            if v.phantom_gpu:
                v.show_gpus = True
                v.processes = False
                v.charts = False
                v.gpu_list = False
                v.gpu_scroll = 10**9
                state.set_toast("Phantom GPU detected (? then $ or Esc to dismiss)")
            else:
                v.gpu_scroll = 0
                state.set_toast("Phantom GPU dismissed")
        return True

    if key == "q":
        return False
    if key == "?":
        v.help = True
    elif key == "v":
        v.menu = True
        if v.processes:
            v.processes = False
    elif key == "\x1b":
        if v.processes:
            v.processes = False
            v.query = ""
        elif v.gpu_list:
            v.gpu_list = False
            v.query = ""
        elif v.charts:
            v.charts = False
        elif v.focus is not None:
            v.focus = None
            v.filter_focus = False
        elif v.phantom_gpu:
            v.phantom_gpu = False
            v.gpu_scroll = 0
            state.set_toast("Phantom GPU dismissed")
    elif key == " ":
        v.paused = not v.paused
        state.set_toast("Paused" if v.paused else "Resumed")
        if not v.paused:
            sampler.trigger()
    elif key == "l":
        v.charts = False
        idx = (LAYOUTS.index(v.layout) + 1) % len(LAYOUTS)
        v.layout = LAYOUTS[idx]
        v.gpu_scroll = 0
        state.set_toast(f"Layout: {LAYOUT_LABELS[v.layout]}")
    elif key == "G" or (key == "g" and not v.processes):
        v.gpu_list = v.processes or not v.gpu_list
        v.processes = False
        if v.gpu_list:
            v.charts = False
            v.gpu_proc_offset = 0
        v.query = ""
        if v.gpu_list:
            sampler.trigger()
    elif key in ("p", "\t"):
        v.processes = not v.processes
        if v.processes:
            v.charts = False
            v.gpu_list = False
            sampler.trigger()
    elif key in (getattr(curses, "KEY_LEFT", None), getattr(curses, "KEY_RIGHT", None)):
        state.select_gpu(1 if key == getattr(curses, "KEY_RIGHT", None) else -1)
    elif isinstance(key, str) and len(key) == 1 and key in "0123456789":
        state.focus_index(int(key))
    elif key == "i":
        v.detail = not v.detail
        state.set_toast("Detail: ON" if v.detail else "Detail: OFF")
    elif key == "h":
        v.charts = not v.charts
        if v.charts:
            v.processes = False
            v.gpu_list = False
            v.chart_scroll = 0
            state.set_toast(f"Charts: {GRAPHS[v.graph][1]} (m: metric)")
        else:
            state.set_toast("Charts: OFF")
    elif (key == "H") or (key == "m" and v.charts and not v.processes):
        v.charts = True
        v.processes = False
        v.gpu_list = False
        v.graph = (v.graph + 1) % len(GRAPHS)
        state.set_toast(f"Chart metric: {GRAPHS[v.graph][1]}")
    elif key == "t":
        idx = (THEMES.index(v.theme) + 1) % len(THEMES) if v.theme in THEMES else 0
        v.theme = THEMES[idx]
        state.set_toast(f"Theme: {THEME_LABELS.get(v.theme, v.theme)}")
    elif key == "T":
        v.threads_ghz = not v.threads_ghz
        state.set_toast("CPU threads: GHz" if v.threads_ghz else "CPU threads: auto")
    elif key == "u":
        (update_fn or _start_interactive_update_check)(state)
    elif key == "e":
        v.hide_peers = not v.hide_peers
        state.set_toast("Peer rows hidden" if v.hide_peers else "Peer rows shown (dim)")
    elif key == "f":
        if v.filter_focus:
            v.filter_focus = False
            v.focus = None
        else:
            if v.focus is None and state.cards:
                v.focus = state.cards[0]["id"]
            v.filter_focus = True
        state.set_toast("Dock: focused GPU only" if v.filter_focus else "Dock: all GPUs")
    elif key == "R":
        state.reset_peaks()
    elif key == "S":
        try:
            path = save_config(v, state.expected_dimms, state.thresholds, override=config_override)
            state.set_toast(f"Saved {path.name}")
        except OSError as exc:
            state.set_toast(f"Save failed: {exc}")
    elif key == "/":
        if not v.processes and not v.gpu_list:
            v.processes = True
            v.charts = False
            sampler.trigger()
        v.editing = True
        v.query = ""
    elif key == "x" and (v.processes or v.gpu_list or state.gpu_proc_box is not None):
        v.cmdline = not v.cmdline
        state.set_toast("Showing redacted cmdline" if v.cmdline else "Showing short labels")
    elif key == "r" and v.processes:
        v.reverse = not v.reverse
        v.proc_offset = 0
    elif v.processes and (key in SORT or key == "P"):
        target = key.lower()
        if v.sort == target:
            v.reverse = not v.reverse
        else:
            v.sort = target
            v.reverse = False
        v.proc_offset = 0
    elif key in (getattr(curses, "KEY_UP", None), "k"):
        _scroll_active(state, -1, h, w)
    elif key in (getattr(curses, "KEY_DOWN", None), "j"):
        _scroll_active(state, 1, h, w)
    elif curses is not None and key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
        if v.processes:
            page = v.proc_page
        elif v.charts:
            page = v.chart_page
        elif v.gpu_list or (not state.gpu_cards_overflow and state.gpu_proc_box is not None):
            page = v.gpu_proc_page
        else:
            page = v.gpu_page
        delta = -max(1, page) if key == curses.KEY_PPAGE else max(1, page)
        _scroll_active(state, delta, h, w)
    elif curses is not None and key == curses.KEY_HOME:
        if v.processes:
            v.proc_offset = 0
        elif v.charts:
            v.chart_scroll = 0
        elif v.gpu_list or (not state.gpu_cards_overflow and state.gpu_proc_box is not None):
            v.gpu_proc_offset = 0
        else:
            v.gpu_scroll = 0
    elif curses is not None and key == curses.KEY_END:
        _scroll_active(state, 10**9, h, w)
    elif curses is not None and key == curses.KEY_MOUSE:
        try:
            _, mx, my, _, bstate = curses.getmouse()
        except curses.error:
            return True
        pb = state.gpu_proc_box
        over_procs = pb is not None and pb[0] <= my < pb[1] and pb[2] <= mx < pb[3]
        if bstate & getattr(curses, "BUTTON4_PRESSED", 0):
            if over_procs:
                v.gpu_proc_offset = max(0, v.gpu_proc_offset - 3)
            else:
                _scroll_active(state, -3, h, w)
        elif bstate & getattr(curses, "BUTTON5_PRESSED", 0):
            if over_procs:
                v.gpu_proc_offset = max(0, v.gpu_proc_offset + 3)
            else:
                _scroll_active(state, 3, h, w)
        elif bstate & getattr(curses, "BUTTON1_CLICKED", 0):
            for y0, y1, x0, x1, cid in state.gpu_hitboxes:
                if y0 <= my < y1 and x0 <= mx < x1:
                    if v.focus == cid:
                        v.focus = None
                        v.filter_focus = False
                    else:
                        v.focus = cid
                    break
    return True


def _draw_frame(screen, frame, colors, h, w):
    for y in range(h):
        spans = frame[y] if y < len(frame) else []
        x = 0
        limit = w - (1 if y == h - 1 else 0)
        for text, role in spans:
            room = limit - x
            if room <= 0:
                break
            if text:
                try:
                    screen.addnstr(y, x, text, room, colors.get(role, 0))
                except curses.error:
                    break
                x += text_width(text)
        if x < limit:
            try:
                screen.move(y, x)
                screen.clrtoeol()
            except curses.error:
                pass
    screen.noutrefresh()
    curses.doupdate()


def interactive(screen, state, sampler, glyphs, no_color, no_mouse=False, config_override=None):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    curses.set_escdelay(35)
    if not no_mouse:
        mask = (
            getattr(curses, "BUTTON1_CLICKED", 0)
            | getattr(curses, "BUTTON4_PRESSED", 0)
            | getattr(curses, "BUTTON5_PRESSED", 0)
        )
        try:
            curses.mousemask(mask)
        except curses.error:
            pass
    screen.keypad(True)
    colors = palette(no_color=no_color, theme=state.view.theme)
    if not no_color and "plain" in colors:
        try:
            screen.bkgd(" ", colors["plain"])
        except curses.error:
            pass

    seen_seq = -1
    dirty = True
    prev_toast = ""
    prev_size = (0, 0)
    active_theme = state.view.theme
    stopped = True
    sampler.start()
    try:
        while True:
            if not state.view.paused:
                with sampler.lock:
                    snap = sampler.snapshot
                if snap is not None and snap[3] != seen_seq:
                    state.sampler_error = snap[4]
                    state.update(snap[0], snap[1], snap[2])
                    seen_seq = snap[3]
                    dirty = True
            cur_toast = state.active_toast()
            if cur_toast != prev_toast:
                prev_toast = cur_toast
                dirty = True
            h, w = screen.getmaxyx()
            if (h, w) != prev_size:
                prev_size = (h, w)
                dirty = True
            if state.view.theme != active_theme:
                active_theme = state.view.theme
                colors = palette(no_color=no_color, theme=active_theme)
                if not no_color and "plain" in colors:
                    try:
                        screen.bkgd(" ", colors["plain"])
                    except curses.error:
                        pass
                screen.clearok(True)
                dirty = True
            if dirty:
                frame = render(state, w, h, glyphs=glyphs, once=False, version=__version__)
                _draw_frame(screen, frame, colors, h, w)
                dirty = False
            screen.timeout(80)
            try:
                key = screen.get_wch()
            except curses.error:
                continue
            if key == curses.KEY_RESIZE:
                if hasattr(curses, "update_lines_cols"):
                    try:
                        curses.update_lines_cols()
                    except curses.error:
                        pass
                screen.clearok(True)
                dirty = True
                continue
            if not handle_key(state, key, sampler, h, w, config_override=config_override):
                break
            dirty = True
    finally:
        stopped = sampler.stop()
    return stopped


def _snapshot_payload(state):
    host = state.host or {}
    ram = host.get("ram")
    swap = host.get("swap")
    cards_out = []
    for c in state.cards:
        row = {k: v for k, v in c.items() if k not in ("uuid", "id")}
        cards_out.append(row)
    return {
        "version": __version__,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hostname": state.hostname,
        "note": state.note,
        "gpus": cards_out,
        "host": {
            "model": host.get("model"),
            "cores": host.get("cores"),
            "cpu_pct": host.get("cpu"),
            "breakdown": host.get("breakdown"),
            "loadavg": host.get("loadavg"),
            "uptime_s": host.get("uptime"),
            "temps": host.get("temps"),
            "ecc": host.get("ecc"),
            "dimms": [
                {"addr": a, "temp_c": v, "stale": s}
                for a, v, s in (host.get("dimms") or ())
            ],
            "ram": (
                {"total": ram.total, "available": ram.available, "free": ram.free,
                 "used": max(0, ram.total - ram.available)}
                if ram else None
            ),
            "swap": (
                {"total": swap.total, "used": swap.used, "percent": 100.0 * swap.used / swap.total if swap.total else 0.0}
                if swap else None
            ),
            "storage": host.get("storage"),
            "network": host.get("network"),
        },
    }


def _diagnose_payload(host, gpu, drm, channels, note):
    return {
        "rigtop_version": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "note": note,
        "host": host.diagnose() if host else None,
        "nvml": gpu.diagnose() if gpu else {"available": False},
        "nvapi": channels.diagnose() if channels else {"available": False},
        "drm": drm.diagnose() if drm else {"count": 0},
    }


def _query_latest_release(timeout=5):
    """Opt-in query against GitHub Releases latest tag.

    Returns (status, latest_version, html_url, error_message) where status is
    'update', 'current', or 'error'.
    """
    req = urllib.request.Request(
        _RELEASE_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"rigtop/{__version__}"},
    )
    fallback_url = "https://github.com/TheInfamousJrod/rigtop/releases"
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return ("error", "", fallback_url, str(exc))
    latest = str(data.get("tag_name") or "").lstrip("v")
    url = data.get("html_url") or fallback_url
    if not latest:
        return ("error", "", url, "could not parse latest release tag")

    def _ver_tuple(s):
        out = []
        for p in s.split("."):
            try:
                out.append(int(p))
            except ValueError:
                out.append(0)
        return tuple(out)

    status = "update" if _ver_tuple(latest) > _ver_tuple(__version__) else "current"
    return (status, latest, url, "")


def _start_interactive_update_check(state, query_fn=None):
    """Run an opt-in, non-blocking update check and report the result via toast."""
    with state._toast_lock:
        if state._update_checking:
            return
        state._update_checking = True
    state.set_toast("Checking updates...", duration=6.0)
    fn = query_fn or _query_latest_release

    def _worker():
        try:
            status, latest, _, _ = fn()
            if status == "update":
                state.set_toast(f"Update v{latest} avail (apt install --only-upgrade)", duration=6.0)
            elif status == "current":
                state.set_toast(f"Up to date (v{__version__})", duration=4.0)
            else:
                state.set_toast("Update check failed", duration=4.0)
        except Exception:
            state.set_toast("Update check failed", duration=4.0)
        finally:
            with state._toast_lock:
                state._update_checking = False

    threading.Thread(target=_worker, name="rigtop-update-check", daemon=True).start()


def _check_update():
    """Opt-in network check against GitHub Releases latest tag."""
    status, latest, url, err = _query_latest_release()
    if status == "error":
        print(f"Update check failed: {err}", file=sys.stderr)
        return 1
    if status == "update":
        print(f"Update available: v{__version__} -> v{latest}")
        print("Ubuntu/Debian APT: sudo apt update && sudo apt install --only-upgrade rigtop")
        print(f"Release page: {url}")
    else:
        print(f"rigtop v{__version__} is up to date (latest: v{latest}).")
    return 0


def _locale_supports_utf8():
    enc = getattr(sys.stdout, "encoding", None) or ""
    if "utf" in enc.lower():
        return True
    lang = (os.environ.get("LC_ALL") or os.environ.get("LC_CTYPE") or os.environ.get("LANG") or "").lower()
    return "utf" in lang


def main():
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)

    parser = argparse.ArgumentParser(
        prog="rigtop",
        description="Read-only Linux terminal monitor for multi-GPU rigs (NVIDIA, AMD, Intel), CPU, RAM, ECC, DIMMs, Storage & Network, and processes.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--once", action="store_true", help="print a plain-text snapshot and exit")
    parser.add_argument("--json", action="store_true", help="print a single JSON telemetry snapshot and exit")
    parser.add_argument("--jsonl", action="store_true", help="stream newline-delimited JSON snapshots")
    parser.add_argument("--count", type=int, help="number of --jsonl snapshots before exiting")
    parser.add_argument("--diagnose", action="store_true", help="print sanitized sensor/driver diagnostics JSON and exit")
    parser.add_argument("--check-update", action="store_true", help="check GitHub Releases for a newer version and exit")
    parser.add_argument("--processes", action="store_true", help="start with the full process table open")
    parser.add_argument("--gpu-processes", action="store_true", help="start with the GPU process dock open")
    parser.add_argument("--layout", choices=LAYOUTS, help="initial GPU layout")
    parser.add_argument("--theme", choices=THEMES, help="color theme (dark, transparent, light, cvd, solid, nvtop)")
    parser.add_argument("--transparent", action="store_true", help="inherit terminal background instead of dark canvas")
    parser.add_argument("--ascii", action="store_true", help="use plain ASCII glyphs (no Braille/box Unicode)")
    parser.add_argument("--no-color", action="store_true", help="disable terminal colors (also honors NO_COLOR)")
    parser.add_argument("--no-mouse", action="store_true", help="disable curses mouse capture so SSH drag-select works")
    parser.add_argument("--no-igpu", action="store_true", help="hide integrated AMD/Intel GPUs")
    parser.add_argument("--hide-peers", action="store_true", help="hide dimmed NVLink/P2P peer-context rows")
    parser.add_argument("--no-config", action="store_true", help="ignore ~/.config/rigtop/config.toml")
    parser.add_argument("--config", help="path to custom config TOML file")
    parser.add_argument("--width", type=int, help="snapshot columns (default terminal width or 150)")
    parser.add_argument("--height", type=int, help="snapshot lines (default terminal height or 40)")
    parser.add_argument("--interval", type=float, default=1.0, help="refresh in seconds (0.5-30)")
    parser.add_argument("--nvml-only", action="store_true", help="skip optional NvAPI memory channels")
    parser.add_argument("--only", help=f"show only these comma-separated panels ({','.join(SECTION_KEYS)})")
    parser.add_argument("--hide", help=f"hide these comma-separated panels ({','.join(SECTION_KEYS)})")
    args = parser.parse_args()

    if args.check_update:
        sys.exit(_check_update())

    require_psutil()

    def _parse_panels(raw, flag_name):
        chosen = []
        for tok in raw.split(","):
            name = tok.strip().lower()
            if not name:
                continue
            if name not in SECTION_KEYS:
                parser.error(f"unknown panel {name!r} for {flag_name} (choose from {', '.join(SECTION_KEYS)})")
            chosen.append(name)
        return chosen

    only_panels = _parse_panels(args.only, "--only") if args.only else None
    hide_panels = _parse_panels(args.hide, "--hide") if args.hide else None

    if not 0.5 <= args.interval <= 30:
        parser.error("interval must be between 0.5 and 30 seconds")
    headless = args.once or args.json or args.jsonl or args.diagnose
    if not headless and not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("use --once/--json for a pipe or allocate a terminal with ssh -t")

    cfg = {} if args.no_config else load_config(override=args.config)
    state = State(
        expected_dimms=cfg.get("expected_dimms"),
        thresholds=cfg.get("thresholds"),
        interval=args.interval,
    )
    state.view.apply_config(cfg)
    if args.layout:
        state.view.layout = args.layout
    if args.theme:
        state.view.theme = args.theme
    elif args.transparent:
        state.view.theme = "transparent"
    if args.processes:
        state.view.processes = True
    if args.gpu_processes:
        state.view.gpu_list = True
    if args.hide_peers:
        state.view.hide_peers = True
    if only_panels is not None:
        for key in SECTION_KEYS:
            state.view.set_section(key, key in only_panels)
    if hide_panels is not None:
        for key in hide_panels:
            state.view.set_section(key, False)

    use_ascii = args.ascii or (not _locale_supports_utf8())
    glyphs = ASCII if use_ascii else UNICODE
    no_color = args.no_color or bool(os.environ.get("NO_COLOR"))

    with ExitStack() as stack:
        host = Host(eager_procs=args.processes)
        note = ""
        gpu = drm = channels = None
        nv_err = ""
        nv_buses = set()
        try:
            gpu = Nvidia()
            nv_buses = {d.bus.lower() for d in gpu.devices if d.bus}
        except (RuntimeError, OSError) as error:
            nv_err = str(error)
        try:
            cand_drm = DrmGpus(exclude_buses=nv_buses, hide_igpu=args.no_igpu)
            if cand_drm.count > 0:
                drm = cand_drm
                stack.callback(drm.close)
        except OSError:
            drm = None
        if gpu and not args.nvml_only:
            try:
                channels = MemoryChannels()
                stack.callback(channels.close)
            except (RuntimeError, OSError, AttributeError):
                note = "NvAPI unavailable (NVML only)"
        if not gpu and not drm and nv_err:
            note = f"No GPUs detected (NVML: {nv_err})"

        thread_joined = True

        def _safe_gpu_close():
            if gpu and thread_joined:
                gpu.close()

        stack.callback(_safe_gpu_close)

        if args.diagnose:
            print(json.dumps(_diagnose_payload(host, gpu, drm, channels, note), indent=2, sort_keys=True))
            return

        sampler = Sampler(gpu, drm, channels, host, note, args.interval, state)

        if args.json:
            if drm:
                drm.prime()
            time.sleep(0.25)
            sampler.poll_once()
            snap = sampler.snapshot
            state.update(snap[0], snap[1], snap[2])
            print(json.dumps(_snapshot_payload(state), indent=2, sort_keys=True))
            return

        if args.jsonl:
            if drm:
                drm.prime()
            emitted = 0
            limit = args.count
            while limit is None or emitted < limit:
                t0 = time.monotonic()
                if emitted == 0:
                    time.sleep(0.25)
                sampler.poll_once()
                snap = sampler.snapshot
                state.update(snap[0], snap[1], snap[2])
                try:
                    print(json.dumps(_snapshot_payload(state), sort_keys=True), flush=True)
                except BrokenPipeError:
                    return
                emitted += 1
                if limit is not None and emitted >= limit:
                    break
                wait = max(0.05, args.interval - (time.monotonic() - t0))
                time.sleep(wait)
            return

        if args.once:
            if drm:
                drm.prime()
            time.sleep(0.25)
            sampler.poll_once()
            snap = sampler.snapshot
            state.update(snap[0], snap[1], snap[2])
            tsize = shutil.get_terminal_size((150, 40)) if sys.stdout.isatty() else None
            width = args.width or (tsize.columns if tsize else 150)
            height = args.height or (tsize.lines if tsize else 40)
            try:
                for line in render(state, max(60, width), max(12, height), glyphs=glyphs, once=True, version=__version__):
                    print(plain(line).rstrip())
            except BrokenPipeError:
                return
            return

        if curses is None:
            parser.error("curses is unavailable on this platform; use --once, --json, or --diagnose")
        thread_joined = curses.wrapper(
            interactive, state, sampler, glyphs, no_color, args.no_mouse, args.config
        )


def run():
    try:
        main()
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:
        pass
