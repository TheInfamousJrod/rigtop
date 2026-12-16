"""Unit and responsive layout tests for RigTop (zero external dependencies)."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unicodedata
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import gpu
import gpu_view
import host
import layout
import state as st
import widgets as w


GIB = w.GIB


def display_width(text):
    return sum(
        0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        for ch in text
    )


def make_host(load=42.0, n_dimms=4, missing=False, ecc=(0, 0)):
    total = 247 * GIB
    avail = round(total * (100.0 - load) / 100.0)
    free = round(avail * 0.2)
    dimms = [
        (f"44-001{chr(ord('c') + i)}", None if (missing and i == 1) else 28.0 + i * 1.5, i == 2 and missing)
        for i in range(n_dimms)
    ]
    return dict(
        model="AMD Ryzen Threadripper PRO 3955WX 16-Cores",
        cores=16,
        cpu=load,
        loads=[min(100.0, max(0.0, load + (i % 7) * 5 - 10)) for i in range(32)],
        breakdown=dict(user=load * 0.75, system=load * 0.2, iowait=load * 0.05, irq=0.0),
        freqs=[] if missing else [4290 - (i % 4) * 600 for i in range(32)],
        loadavg=(6.1, 5.4, 4.8),
        uptime=93600.0,
        temps=dict(
            primary=("Tctl", None if missing else 49.5),
            peak=("Tccd5", None if missing else 52.5),
            ccds=[] if missing else [("Tccd3", 46.0), ("Tccd5", 52.5)],
        ),
        ram=SimpleNamespace(total=total, available=avail, free=free, cached=round(avail * 0.78), buffers=GIB, percent=load),
        swap=SimpleNamespace(used=round(2.8 * GIB) if not missing else 0, total=8 * GIB),
        dimms=dimms,
        ecc=ecc,
        processes={
            100: dict(pid=100, name="systemd", label="systemd", cmdline="/sbin/init", user="root", state="S", threads=1, rss=20 * w.MIB, cpu=0.1),
            691939: dict(pid=691939, name="VLLM::Worker_TP", label="VLLM::Worker_TP0_EP0", cmdline="VLLM::Worker_TP0_EP0", user="root", state="R", threads=80, rss=9 * GIB, cpu=105.0),
            691941: dict(pid=691941, name="VLLM::Worker_TP", label="VLLM::Worker_TP1_EP1", cmdline="VLLM::Worker_TP1_EP1", user="root", state="R", threads=80, rss=9 * GIB, cpu=99.0),
            6602: dict(pid=6602, name="llama-server", label="llama-server (Qwen3.5-9B)", cmdline="/app/llama-server -m /models/Qwen3.5-9B.gguf --api-key [redacted]", user="root", state="S", threads=40, rss=500 * w.MIB, cpu=0.0),
        },
        proc_count=605,
    )


def make_cards(count=9, missing=False):
    names = [
        "NVIDIA GeForce RTX 3090", "NVIDIA GeForce RTX 3090", "NVIDIA GeForce RTX 3060",
        "NVIDIA GeForce RTX 5060 Ti", "NVIDIA GeForce RTX 5060 Ti", "NVIDIA GeForce RTX 3090",
        "NVIDIA GeForce RTX 3090", "NVIDIA GeForce RTX 3090", "NVIDIA GeForce RTX 3090",
        "NVIDIA RTX PRO 6000 Blackwell Workstation Edition",
        "NVIDIA H100 80GB HBM3",
        "NVIDIA GeForce RTX 5090",
    ]
    cards = []
    for i in range(count):
        name = names[i % len(names)]
        busy = i in (0, 5, 7, 8)
        cap = (12 if "3060" in name else 16 if "5060" in name else 24) * GIB
        unavail = missing and i % 4 == 1
        procs = []
        if i == 0:
            procs = [
                dict(pid=691941, type="C", used=256 * w.MIB, gpu=0, mem=0, enc=0, dec=0),
                dict(pid=691939, type="C", used=21 * GIB, gpu=98, mem=40, enc=0, dec=0),
            ]
        elif i == 5:
            procs = [
                dict(pid=691939, type="C", used=256 * w.MIB, gpu=0, mem=0, enc=0, dec=0),
                dict(pid=691941, type="C", used=21 * GIB, gpu=96, mem=39, enc=0, dec=0),
            ]
        elif i == 3:
            procs = [dict(pid=6602, type="C", used=7500 * w.MIB, gpu=0, mem=0, enc=0, dec=0)]
        nv_pairs = {0: [5], 1: [6], 5: [0], 6: [1], 7: [8], 8: [7]}
        cards.append(dict(
            index=i, uuid=f"GPU-0000{i:04d}-abcd", bus=f"0000:{0x10 + i * 8:02x}:00.0",
            name=name, nvlink=4 if "3090" in name else 0,
            nvlink_peers=nv_pairs.get(i, []) if count >= 9 else [],
            nvlink_switch=False,
            max_gen=4, max_width=16,
            temp_shut=98, temp_slow=95,
            gpu=None if unavail else (100 if busy else 0),
            mem=None if unavail else (44 if busy else 0),
            used=None if unavail else (round(21.2 * GIB) if busy else (7500 * w.MIB if i == 3 else 10 * w.MIB)),
            total=None if unavail else cap,
            free=None if unavail else (cap - round(21.2 * GIB) if busy else cap),
            pstate=0 if busy else 8,
            core=None if unavail else (49 if busy else 20),
            junction=None if (unavail or "3060" in name) else (64.0 + (i % 3) * 14 if busy else 26.0),
            hotspot=None if (unavail or "5060" in name) else (62.0 if busy else 29.0),
            source=None if (unavail or "3060" in name) else "NvAPI",
            clock=1950 if busy else 210, sm_clock=1950 if busy else 210, mclock=10751 if busy else 405,
            max_clock=2100, max_sm_clock=2100, max_mclock=11000,
            fan=0 if i in (0, 1, 2, 6) else (68 if busy else 30),
            fan_rpm=2025 if i == 5 else 0,
            watts=295.0 if busy else 18.0, limit=310.0 if "3090" in name else 180.0,
            gen=4 if busy else 1, width=16 if "3090" in name else 8,
            rx=650000 if busy else 500, tx=720000 if busy else 400,
            throttle=["PWR"] if i in (0, 5) else [],
            procs=None if unavail else procs,
            incomplete=unavail,
            enc=0, dec=0,
        ))
    return cards


def build_state(count=9, n_dimms=4, missing=False):
    s = st.State(hostname="workstation", expected_dimms=8 if n_dimms == 4 else None)
    for step in (10, 35, 65, 90, 50, 22):
        s.update(make_host(load=step, n_dimms=n_dimms, missing=missing), make_cards(count=count, missing=missing))
    return s


class TestCmdlineAndProcesses(unittest.TestCase):
    def test_vllm_title_preserved(self):
        label, full = host.sanitize_cmdline(b"VLLM::Worker_TP0_EP0\x00", "VLLM::Worker_TP")
        self.assertEqual(label, "VLLM::Worker_TP0_EP0")
        self.assertEqual(full, "VLLM::Worker_TP0_EP0")

    def test_llama_server_model_and_redaction(self):
        raw = b"/app/llama-server\x00--port\x008006\x00-m\x00/models/Qwen3.5-9B-Q4_K_M.gguf\x00--api-key\x00demo-secret-value\x00--token=tok999\x00"
        label, full = host.sanitize_cmdline(raw, "llama-server")
        self.assertEqual(label, "llama-server (Qwen3.5-9B-Q4_K_M)")
        self.assertNotIn("demo-secret-value", full)
        self.assertNotIn("tok999", full)
        self.assertIn("[redacted]", full)

    def test_python_worker_script(self):
        raw = b"/venv/bin/python\x00/opt/stt/speech-runtime/worker\x00"
        label, _ = host.sanitize_cmdline(raw, "python")
        self.assertEqual(label, "python speech-runtime/worker")

    def test_peer_context_tagging(self):
        rows = host.combined_processes(make_host()["processes"], make_cards(), expand=True)
        gpu0 = {r["pid"]: r for r in rows if r["devices"] == [0]}
        self.assertFalse(gpu0[691939]["peer"])
        self.assertTrue(gpu0[691941]["peer"])
        gpu3 = [r for r in rows if r["devices"] == [3]]
        self.assertFalse(gpu3[0]["peer"])


class TestNvmlHelpers(unittest.TestCase):
    def test_decode_throttle(self):
        self.assertEqual(gpu.decode_throttle(0x001), [])
        self.assertEqual(gpu.decode_throttle(0x004), ["PWR"])
        self.assertEqual(gpu.decode_throttle(0x024), ["PWR", "THM"])

    def test_process_samples_idle_zero_vs_error_none(self):
        nv = object.__new__(gpu.Nvidia)
        dev = gpu._Device(handle=1, index=0, uuid="u", bus="b", name="n")
        # Healthy NOT_FOUND (6) -> idle 0%
        nv._get_process_usage = lambda h, r, c, since: gpu._NOT_FOUND
        procs = {42: {"pid": 42, "gpu": None, "mem": None, "enc": None, "dec": None}}
        nv._process_samples(dev, procs)
        self.assertEqual(procs[42]["gpu"], 0)
        # Error (e.g. NOT_SUPPORTED = 3) -> stays None
        nv._get_process_usage = lambda h, r, c, since: 3
        procs2 = {42: {"pid": 42, "gpu": None, "mem": None, "enc": None, "dec": None}}
        nv._process_samples(dev, procs2)
        self.assertIsNone(procs2[42]["gpu"])


class TestWidgetsAndTones(unittest.TestCase):
    def test_meter_no_vertical_boot_glyphs(self):
        for pct in (0, 5, 17, 50, 83, 100, None):
            txt = w.plain(w.meter(pct, 12, "mint"))
            self.assertEqual(len(txt), 12)
            for bad in "▁▂▃▄▅▆":
                self.assertNotIn(bad, txt)

    def test_temp_tones(self):
        self.assertEqual(w.temp_tone(24, "vram"), "mint")
        self.assertEqual(w.temp_tone(64, "vram"), "gold")
        self.assertEqual(w.temp_tone(78, "vram"), "amber")
        self.assertEqual(w.temp_tone(88, "vram"), "orange")
        self.assertEqual(w.temp_tone(95, "vram"), "crit")
        self.assertEqual(w.temp_tone(85, "core"), "crit")
        self.assertEqual(w.temp_tone(None, "vram"), "dim")

    def test_ascii_trace_has_no_braille(self):
        lines = w.multi_trace([([0, 25, 50, 75, 100], "mint")], 10, 4, glyphs=w.ASCII)
        self.assertEqual(len(lines), 4)
        for ln in lines:
            txt = w.plain(ln)
            self.assertEqual(len(txt), 10)
            self.assertFalse(any(0x2800 <= ord(ch) <= 0x28FF for ch in txt))

    def test_rate_pair_shared_units(self):
        self.assertEqual(w.rate_pair(410, 614), "0.4/0.6 M/s")
        self.assertEqual(w.rate_pair(650000, 720000), "635/703 M/s")
        # Mixed MB/s + GB/s converts both to GB/s instead of implying 0.4 GB/s.
        self.assertEqual(w.rate_pair(410, 19968 * 1024), "0.0/19.5 GB/s")
        self.assertEqual(w.rate_pair(650000, 19968 * 1024), "0.6/19.5 GB/s")
        self.assertEqual(w.rate_pair(12698 * 1024, 19968 * 1024), "12.4/19.5 GB/s")
        self.assertEqual(w.rate_pair(None, None, w.ASCII), "-/-")


class TestLayoutAndState(unittest.TestCase):
    def test_responsive_matrix_all_modes(self):
        sizes = [(60, 12), (64, 24), (76, 24), (80, 24), (96, 30), (108, 36), (108, 96), (108, 105), (108, 120), (112, 83), (115, 40), (120, 44), (150, 44), (150, 52), (160, 62), (180, 72)]
        modes = [
            {},
            {"layout": "stack"},
            {"layout": "table"},
            {"layout": "grid3"},
            {"layout": "grid2"},
            {"charts": True},
            {"charts": True, "graph": 3},
            {"gpu_list": True},
            {"gpu_list": True, "hide_peers": True},
            {"processes": True, "sort": "a"},
            {"processes": True, "sort": "p"},
            {"processes": True, "sort": "g", "cmdline": True},
            {"detail": True, "threads_ghz": True},
            {"help": True},
            {"editing": True, "processes": True, "query": "z" * 48},
        ]
        for count in (0, 1, 9, 12):
            for n_dimms in (0, 4, 8):
                s = build_state(count=count, n_dimms=n_dimms, missing=(count == 9 and n_dimms == 0))
                for mode in modes:
                    s.view = st.View(**mode)
                    if count:
                        s.view.focus = s.cards[-1]["id"]
                    for width, height in sizes:
                        frame = layout.render(s, width, height)
                        self.assertEqual(len(frame), height, f"count={count} dimms={n_dimms} mode={mode} {width}x{height}")
                        for r_i, ln in enumerate(frame):
                            txt = w.plain(ln)
                            self.assertEqual(display_width(txt), width, f"row {r_i} {width}x{height}: {txt!r}")

    def test_dense_resize_sweep(self):
        s = build_state()
        for width in range(58, 205, 7):
            for height in range(10, 74, 4):
                frame = layout.render(s, width, height)
                self.assertEqual(len(frame), height, f"{width}x{height}")
                for r_i, ln in enumerate(frame):
                    self.assertEqual(display_width(w.plain(ln)), width, f"row {r_i} {width}x{height}")

    def test_default_auto_is_one_gpu_per_row_with_all_9_visible(self):
        s = build_state()
        self.assertEqual(gpu_view.resolve_gpu_layout(s, 115, 34), "rows")
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        for i in range(9):
            self.assertIn(f"┃ {i} ", txt)

    def test_nvlink_peer_labels_and_partner_highlight(self):
        s = build_state()
        s.view.focus = s.cards[0]["id"]
        self.assertEqual(gpu_view.nvlink_label(s.cards[0], w.UNICODE), "NV4↔5")
        self.assertEqual(gpu_view.nvlink_label(s.cards[5], w.ASCII), "NV4-0")
        self.assertTrue(gpu_view.is_nvlink_partner(s.cards[5], s.cards[0]))
        self.assertFalse(gpu_view.is_nvlink_partner(s.cards[1], s.cards[0]))
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("NV4↔5", txt)
        self.assertIn("NV4↔0", txt)

    def test_bottom_eight_outlier_metrics_present(self):
        s = build_state()
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        for label in ("GPU avg", "VRAM used", "CPU load", "RAM used", "Core max", "VRAM max", "CPU temp", "Power / cap"):
            self.assertIn(label, txt, label)
        self.assertIn("CORE", txt)
        self.assertIn("VRAM", txt)

    def test_ascii_mode_zero_unicode_box_or_braille(self):
        s = build_state()
        for w_c, h_c, charts in ((115, 40, False), (112, 83, False), (112, 83, True)):
            s.view = st.View(charts=charts, graph=3)
            frame = layout.render(s, w_c, h_c, glyphs=w.ASCII)
            joined = "\n".join(w.plain(ln) for ln in frame)
            self.assertTrue(all(ord(ch) < 128 or ch == "\n" for ch in joined), f"{w_c}x{h_c} charts={charts}")

    def test_stack_card_clean_layout_and_zero_rpm_kept(self):
        s = build_state()
        s.cards[0]["fan"] = 0
        s.cards[0]["fan_rpm"] = 0
        self.assertFalse(s.view.charts)
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 112, 83))
        self.assertIn("UUID 00000000", txt)
        self.assertNotIn("NVLink ", txt)
        self.assertNotIn("Load:", txt)
        self.assertIn("Fan 0% (0 rpm)", txt)
        self.assertIn("Core Clock", txt)
        self.assertIn("Memory Clock", txt)
        self.assertRegex(txt, r"MC \d+% +Enc/Dec \d+/\d+")

    def test_history_chart_grid_and_missing_sensor(self):
        s = build_state()
        s.view.charts = True
        s.view.graph = 3  # VRAM temp
        s.view.focus = s.cards[0]["id"]
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 112, 83))
        self.assertIn("GPU HISTORY", txt)
        self.assertIn("VRAM°", txt)
        self.assertIn("no sensor", txt)  # RTX 3060 has no junction sensor
        # Compact window scrolls with indicator
        small = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("GPU HISTORY", small)
        self.assertIn("/9", small)

    def test_power_tone_red_only_strictly_over_100(self):
        self.assertEqual(w.pressure_tone(93.9, "mint", 94, 100, strict_crit=True), "mint")
        self.assertEqual(w.pressure_tone(94.0, "mint", 94, 100, strict_crit=True), "amber")
        self.assertEqual(w.pressure_tone(99.5, "mint", 94, 100, strict_crit=True), "amber")
        self.assertEqual(w.pressure_tone(100.0, "mint", 94, 100, strict_crit=True), "amber")
        self.assertEqual(w.pressure_tone(100.1, "mint", 94, 100, strict_crit=True), "crit")

    def test_gb_units_swatch_and_persistent_gpu_procs(self):
        s = build_state()
        for wc, hc in ((108, 96), (112, 83), (115, 40), (80, 24)):
            frame = layout.render(s, wc, hc)
            txt = "\n".join(w.plain(ln) for ln in frame)
            self.assertNotIn("GiB", txt, f"{wc}x{hc}")
            self.assertRegex(txt, r"\d GB\b", f"{wc}x{hc}")
            # No Braille sparklines in bottom summary band when charts are off.
            bottom = "\n".join(w.plain(ln) for ln in frame[hc - 9:hc - 1])
            self.assertFalse(any(0x2800 <= ord(ch) <= 0x28FF for ch in bottom), f"braille in bottom {wc}x{hc}")
        tall = "\n".join(w.plain(ln) for ln in layout.render(s, 108, 96))
        self.assertIn("■ Used", tall)
        self.assertIn("■ Cache", tall)
        self.assertIn("■ Avail", tall)
        self.assertIn("21.2/24 GB", tall)
        self.assertIn("RIG AVERAGES & OUTLIERS", tall)
        self.assertIn("GPU PROCESSES (5)", tall)
        self.assertIn("g: expand", tall)
        self.assertIsNotNone(s.gpu_proc_box)
        # Tall vertical monitor fills GPU PROCESSES down to footer and shows extra rig stats (no empty bloat).
        vtall_frame = layout.render(s, 108, 105)
        self.assertEqual(s.gpu_proc_box[1], 104)  # flush with footer row 104
        vtall = "\n".join(w.plain(ln) for ln in vtall_frame)
        for lbl in ("VRAM use", "VRAM free", "Hot max", "Peak VRAM", "Peak pwr", "Throttled", "Fans 0 rpm"):
            self.assertIn(lbl, vtall, lbl)
        # Pure ASCII check on tall vertical monitor with section dividers.
        vtall_ascii = "\n".join(w.plain(ln) for ln in layout.render(s, 108, 105, glyphs=w.ASCII))
        self.assertTrue(all(ord(ch) < 128 or ch == "\n" for ch in vtall_ascii))

    def test_focused_charts_preserve_rig_outliers(self):
        s = build_state()
        s.view.focus = s.cards[0]["id"]
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 144, 44))
        self.assertIn("RIG AVERAGES & OUTLIERS", txt)
        self.assertIn("VRAM max", txt)
        self.assertIn("Core max", txt)

    def test_pid_sort_defaults_ascending_and_reverses(self):
        s = build_state()
        s.view.processes = True
        s.view.sort = "p"
        s.view.reverse = False
        asc = "\n".join(w.plain(ln) for ln in layout.render(s, 120, 40))
        self.assertLess(asc.index("systemd"), asc.index("llama-server"))
        s.view.reverse = True
        desc = "\n".join(w.plain(ln) for ln in layout.render(s, 120, 40))
        self.assertLess(desc.index("VLLM::Worker_TP1_EP1"), desc.index("systemd"))

    def test_gpu_dock_orders_primary_before_peer(self):
        s = build_state()
        s.view.gpu_list = True
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("VRAM MiB", txt)
        self.assertIn("21504", txt)
        self.assertIn("VLLM::Worker_TP0_EP0", txt)
        self.assertIn("[peer]", txt)
        self.assertLess(txt.index("VLLM::Worker_TP0_EP0"), txt.index("VLLM::Worker_TP1_EP1 [peer]"))

    def test_eight_dimms_keep_3_box_memory_band(self):
        s = build_state(n_dimms=8)
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 116, 40))
        self.assertIn("SYSTEM RAM", txt)
        self.assertIn("DIMMS (8)", txt)
        self.assertIn("ECC 0/0", txt)

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {"XDG_CONFIG_HOME": tmp}):
                v = st.View(layout="stack", gpu_list=True, detail=True, hide_peers=True, sort="c", reverse=True)
                st.save_config(v, expected_dimms=8)
                loaded = st.load_config()
                self.assertEqual(loaded["layout"], "stack")
                self.assertTrue(loaded["hide_peers"])
                self.assertEqual(loaded["expected_dimms"], 8)

    def test_cpu_grid_no_jammed_pipe(self):
        s = build_state()
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 150, 40))
        # Ensure no digit immediately precedes '│' in thread grid cells.
        for ln in txt.splitlines():
            if "00 " in ln and "01 " in ln:
                for ch_idx, ch in enumerate(ln):
                    if ch == "│" and ch_idx > 0 and ch_idx < len(ln) - 1:
                        self.assertNotIn(ln[ch_idx - 1], "0123456789%", ln)


if __name__ == "__main__":
    unittest.main()
