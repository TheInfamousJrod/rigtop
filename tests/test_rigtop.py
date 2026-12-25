"""Unit and responsive layout tests for RigTop (zero external dependencies)."""

import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unicodedata
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rigtop import cli, gpu, gpu_drm, gpu_view, host, layout, state as st, thermals, widgets as w


GIB = w.GIB


def display_width(text):
    return sum(
        0 if unicodedata.combining(ch) else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        for ch in text
    )


def make_host(load=42.0, n_dimms=4, missing=False, ecc=(0, 0), swap_used_gb=2.8, swap_total_gb=8.0):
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
        swap=SimpleNamespace(used=round(swap_used_gb * GIB) if not missing else 0, total=round(swap_total_gb * GIB)),
        dimms=dimms,
        ecc=ecc,
        storage=dict(
            used=round(4.2 * w.TIB),
            free=round(6.8 * w.TIB),
            total=round(11.0 * w.TIB),
            fullest_pct=84.0,
            fullest_mount="/",
            rd_bps=4.8 * GIB,
            wr_bps=120 * w.MIB,
            nvme_max=41.0,
        ),
        network=dict(
            rx_bps=1.1 * GIB,
            tx_bps=42 * w.MIB,
            link_mbps=10000,
            link_up=True,
            err=0,
            drop=0,
            err_delta=0,
            drop_delta=0,
        ),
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
            name=name, status="OK", nvlink=4 if "3090" in name else 0,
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
            throttle=["PCAP"] if i in (0, 5) else [],
            procs=None if unavail else procs,
            incomplete=unavail,
            enc=0, dec=0, pcie_replays=0, ecc_dbe=0,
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
        raw = (
            b"/app/llama-server\x00--port\x008006\x00-m\x00/models/Qwen3.5-9B-Q4_K_M.gguf\x00"
            b"--api-key\x00sk-secret123\x00--api-keys\x00multiSecretVal\x00"
            b"--openai-api-key\x00oaKey999\x00--hf_token\x00hf_abcdefghijklmno\x00"
            b"--token=tok999\x00--sort-key=id\x00--monkey=1\x00"
            b"postgres://alice:s3cr3tpass@db:5432/app\x00"
            b"-H\x00Authorization: Bearer jwtTokenValue123\x00"
        )
        label, full = host.sanitize_cmdline(raw, "llama-server")
        self.assertEqual(label, "llama-server (Qwen3.5-9B-Q4_K_M)")
        for secret in ("sk-secret123", "multiSecretVal", "oaKey999", "hf_abcdefghijklmno", "tok999", "s3cr3tpass", "jwtTokenValue123"):
            self.assertNotIn(secret, full)
        # Non-secret flags must not be over-redacted.
        self.assertIn("--sort-key=id", full)
        self.assertIn("--monkey=1", full)
        self.assertIn("[redacted]", full)

    def test_python_worker_script(self):
        raw = b"/venv/bin/python\x00/opt/speech/speech-runtime/worker\x00"
        label, _ = host.sanitize_cmdline(raw, "python")
        self.assertEqual(label, "python speech-runtime/worker")

    def test_uvicorn_port_and_vllm_serve_model_extraction(self):
        raw_uv = b"python\x00-m\x00uvicorn\x00api.src.main:app\x00--host\x000.0.0.0\x00--port\x008880\x00"
        label_uv, _ = host.sanitize_cmdline(raw_uv, "python")
        self.assertEqual(label_uv, "python (uvicorn :8880)")
        tag, port = host._extract_model_port(["serve", "/models/Octen-Embedding-8B", "--port", "8088"])
        self.assertEqual((tag, port), ("Octen-Embedding-8B", "8088"))

    def test_engine_core_inherits_parent_model_port_hint(self):
        p = host.Processes()
        fake_stat = b"4242 (VLLM::EngineCore) R 1000 1 1 0 -1 0 0 0 0 0 10 20 0 0 20 0 4 0 999 0 1000 0 0"
        fake_cmd = b"VLLM::EngineCore\x00"

        class _FakeProcFile:
            def __init__(self, data):
                self._data = data
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, n=-1):
                return self._data
            def fileno(self):
                return 0

        with patch.object(host, "_list_pids", return_value=[4242]), \
             patch.object(host, "_read_status_uid", return_value=0), \
             patch.object(host, "_read_ancestor_hint", return_value="Octen-Embedding-8B :8088"), \
             patch.object(os, "fstat", return_value=SimpleNamespace(st_uid=0)), \
             patch("builtins.open", side_effect=lambda path, *a, **kw: _FakeProcFile(fake_stat if path.endswith("/stat") else fake_cmd)):
            rows, _ = p.sample(mode="pids", pids={4242})
        self.assertEqual(rows[4242]["label"], "VLLM::EngineCore (Octen-Embedding-8B :8088)")

    def test_peer_context_tagging(self):
        rows = host.combined_processes(make_host()["processes"], make_cards(), expand=True)
        gpu0 = {r["pid"]: r for r in rows if r["devices"] == [0]}
        self.assertFalse(gpu0[691939]["peer"])
        self.assertTrue(gpu0[691941]["peer"])
        gpu3 = [r for r in rows if r["devices"] == [3]]
        self.assertFalse(gpu3[0]["peer"])


class TestNvmlHelpers(unittest.TestCase):
    def test_decode_throttle_severity_order(self):
        self.assertEqual(gpu.decode_throttle(0x001), [])
        self.assertEqual(gpu.decode_throttle(0x004), ["PCAP"])
        # Critical thermal slowdown must sort ahead of routine power capping.
        self.assertEqual(gpu.decode_throttle(0x024), ["THM", "PCAP"])
        self.assertEqual(gpu.decode_throttle(0x064), ["HWT", "THM", "PCAP"])
        badge_txt = w.plain(gpu_view._throttle_badge({"throttle": ["PCAP", "THM"]}, max_badges=1))
        self.assertEqual(badge_txt.strip(), "THM")

    def test_process_samples_idle_zero_vs_error_none_and_rapid_wakeup(self):
        nv = object.__new__(gpu.Nvidia)
        dev = gpu._Device(handle=1, index=0, uuid="u", bus="b", name="n")
        nv._get_process_usage = lambda h, r, c, since: gpu._NOT_FOUND
        procs = {42: {"pid": 42, "gpu": None, "mem": None, "enc": None, "dec": None}}
        nv._process_samples(dev, procs)
        self.assertEqual(procs[42]["gpu"], 0)
        # Rapid NOT_FOUND wakeup preserves recent non-zero sample instead of flashing 0%.
        dev.last_process_sample = 1_000_000
        dev.last_proc_mono = gpu.time.monotonic()
        dev.last_proc_usage = {42: (94, 40, 0, 0)}
        procs_fast = {42: {"pid": 42, "gpu": None, "mem": None, "enc": None, "dec": None}}
        nv._process_samples(dev, procs_fast)
        self.assertEqual(procs_fast[42]["gpu"], 94)
        # Error (e.g. NOT_SUPPORTED = 3) -> stays None
        nv._get_process_usage = lambda h, r, c, since: 3
        procs2 = {42: {"pid": 42, "gpu": None, "mem": None, "enc": None, "dec": None}}
        nv._process_samples(dev, procs2)
        self.assertIsNone(procs2[42]["gpu"])

    def test_bus_slot_helper(self):
        self.assertEqual(thermals._bus_slot_of({"bus": "0000:00:10.0"}), (0x00, 0x10))
        self.assertEqual(thermals._bus_slot_of({"bus": "0000:41:00.0"}), (0x41, 0x00))


class TestWidgetsAndTones(unittest.TestCase):
    def test_meter_no_vertical_boot_glyphs(self):
        for pct in (0, 5, 17, 50, 83, 100, None):
            txt = w.plain(w.meter(pct, 12, "mint"))
            self.assertEqual(len(txt), 12)
            for bad in "\u2581\u2582\u2583\u2584\u2585\u2586":
                self.assertNotIn(bad, txt)

    def test_temp_tones_and_half_up_rounding(self):
        self.assertEqual(w.temp_tone(24, "vram"), "mint")
        self.assertEqual(w.temp_tone(64, "vram"), "gold")
        self.assertEqual(w.temp_tone(78, "vram"), "amber")
        self.assertEqual(w.temp_tone(88, "vram"), "orange")
        self.assertEqual(w.temp_tone(95, "vram"), "crit")
        self.assertEqual(w.temp_tone(85, "core"), "crit")
        self.assertEqual(w.temp_tone(None, "vram"), "dim")
        self.assertEqual(w.number(32.5, 0, ""), "33")
        self.assertEqual(w.number(52.5, 0, ""), "53")
        self.assertEqual(w.compact_int(155339), "155K")
        self.assertEqual(w.compact_int(1_250_000), "1.2M")
        self.assertEqual(w.text_width("\u4e2d\u6587ab"), 6)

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
            {"menu": True},
            {"show_ram": False, "show_cpu": False, "show_summary": False, "show_storage": False, "show_gpu_procs": False},
            {"show_gpu_procs": False},
            {"show_summary": False, "show_storage": False},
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

    def test_banner_preserves_telemetry_when_nvapi_unavailable(self):
        s = build_state()
        s.note = "NvAPI unavailable (NVML only)"
        banner = w.plain(layout.render_banner(s, 120, w.UNICODE))
        self.assertIn("9 GPUs", banner)
        self.assertIn("VRAM 8/9", banner)
        self.assertIn("NVML", banner)
        self.assertNotIn("NvAPI unavailable", banner)

    def test_swap_stays_crit_when_high_even_with_abundant_ram(self):
        # User explicitly requested keeping SWAP red alert even when RAM is plentiful.
        s = st.State(hostname="workstation")
        h = make_host(load=15.0, swap_used_gb=7.7, swap_total_gb=8.0)
        s.update(h, make_cards(9))
        band = layout.render_memory_band(s, 115, w.UNICODE)
        self.assertTrue(any(role == "crit" and "96." in txt and "%" in txt for ln in band for txt, role in ln))
        banner = layout.render_banner(s, 115, w.UNICODE)
        self.assertTrue(any(role == "badge_crit" and "SWAP" in txt for txt, role in banner))

    def test_over_32_cpu_threads_do_not_overflow(self):
        s = st.State(hostname="epyc-box")
        h = make_host()
        h["loads"] = [float(i % 100) for i in range(128)]
        h["freqs"] = [3500 if i % 5 != 0 else None for i in range(128)]
        s.update(h, make_cards(4))
        frame = layout.render(s, 120, 40)
        self.assertEqual(len(frame), 40)
        txt = "\n".join(w.plain(ln) for ln in frame)
        self.assertIn("RIG AVERAGES & OUTLIERS", txt)

    def test_h200_192gb_and_1200w_no_clipping(self):
        s = build_state(count=2)
        s.cards[0]["total"] = 192 * GIB
        s.cards[0]["used"] = round(191.4 * GIB)
        s.cards[0]["fill"] = 99.7
        s.cards[0]["watts"] = 1200.0
        s.cards[0]["limit"] = 1200.0
        s.view.layout = "stack"
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 120, 40))
        self.assertIn("191.4/192 GB", txt)
        self.assertIn("1200/1200W", txt)

    def test_default_auto_is_one_gpu_per_row_with_all_9_visible(self):
        s = build_state()
        self.assertEqual(gpu_view.resolve_gpu_layout(s, 115, 34), "rows")
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        for i in range(9):
            self.assertIn(f"\u2503  {i} ", txt)

    def test_nvlink_peer_labels_and_partner_highlight(self):
        s = build_state()
        s.view.focus = s.cards[0]["id"]
        self.assertEqual(gpu_view.nvlink_label(s.cards[0], w.UNICODE), "NV4\u21945")
        self.assertEqual(gpu_view.nvlink_label(s.cards[5], w.ASCII), "NV4-0")
        self.assertTrue(gpu_view.is_nvlink_partner(s.cards[5], s.cards[0]))
        self.assertFalse(gpu_view.is_nvlink_partner(s.cards[1], s.cards[0]))
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("NV4\u21945", txt)
        self.assertIn("NV4\u21940", txt)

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

    def test_history_chart_grid_raw_watts_uniform_span_and_missing_sensor(self):
        s = build_state()
        s.view.charts = True
        s.view.graph = 3
        s.view.focus = s.cards[0]["id"]
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 112, 83))
        self.assertIn("GPU HISTORY", txt)
        self.assertIn("VRAM\u00b0", txt)
        self.assertIn("no sensor", txt)
        # Raw watts chart prints W, not %.
        s.view.graph = 5
        w_txt = "\n".join(w.plain(ln) for ln in layout.render(s, 112, 83))
        self.assertIn("W ", w_txt)
        small = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("GPU HISTORY", small)
        self.assertIn("/9", small)

    def test_power_tone_red_only_strictly_over_100(self):
        self.assertEqual(w.pressure_tone(93.9, "mint", 94, 100, strict_crit=True), "mint")
        self.assertEqual(w.pressure_tone(94.0, "mint", 94, 100, strict_crit=True), "amber")
        self.assertEqual(w.pressure_tone(99.5, "mint", 94, 100, strict_crit=True), "amber")
        self.assertEqual(w.pressure_tone(100.0, "mint", 94, 100, strict_crit=True), "amber")
        self.assertEqual(w.pressure_tone(100.1, "mint", 94, 100, strict_crit=True), "crit")

    def test_gb_units_swatch_and_err_drp_compact(self):
        s = build_state()
        s.host["network"]["err"] = 0
        s.host["network"]["drop"] = 155339
        s.host["network"]["drop_delta"] = 0
        for wc, hc in ((108, 96), (112, 83), (115, 40), (80, 24)):
            frame = layout.render(s, wc, hc)
            txt = "\n".join(w.plain(ln) for ln in frame)
            self.assertNotIn("GiB", txt, f"{wc}x{hc}")
            self.assertRegex(txt, r"\d GB\b", f"{wc}x{hc}")
            bottom = "\n".join(w.plain(ln) for ln in frame[hc - 9:hc - 1])
            self.assertFalse(any(0x2800 <= ord(ch) <= 0x28FF for ch in bottom), f"braille in bottom {wc}x{hc}")
        tall = "\n".join(w.plain(ln) for ln in layout.render(s, 108, 96))
        self.assertIn("\u25a0 Used", tall)
        self.assertTrue("\u25a0 Reclaim" in tall or "\u25a0 Rclm" in tall)
        self.assertIn("\u25a0 Free", tall)
        self.assertIn("21.2/24 GB", tall)
        self.assertIn("RIG AVERAGES & OUTLIERS", tall)
        self.assertIn("GPU PROCESSES (5)", tall)
        self.assertIsNotNone(s.gpu_proc_box)
        vtall_frame = layout.render(s, 108, 105)
        self.assertEqual(s.gpu_proc_box[1], 104)
        vtall = "\n".join(w.plain(ln) for ln in vtall_frame)
        for lbl in ("RIG AVERAGES & OUTLIERS", "STORAGE & NETWORK", "Disk used", "Disk free", "Fullest", "NVMe max", "Disk Rd", "Rd peak", "Net RX", "RX / 10G", "NIC link", "Err/Drp", "0/155K"):
            self.assertIn(lbl, vtall, lbl)
        self.assertNotIn("Net err", vtall)
        vtall_ascii = "\n".join(w.plain(ln) for ln in layout.render(s, 108, 105, glyphs=w.ASCII))
        self.assertTrue(all(ord(ch) < 128 or ch == "\n" for ch in vtall_ascii))

    def test_once_mode_omits_interactive_footer(self):
        s = build_state()
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40, once=True))
        self.assertNotIn("q quit", txt)

    def test_storage_net_helpers_and_peak_reset(self):
        self.assertTrue(host.is_physical_disk("nvme0n1"))
        self.assertTrue(host.is_physical_disk("sda"))
        self.assertFalse(host.is_physical_disk("nvme0n1p1"))
        self.assertFalse(host.is_physical_disk("nvme0c0n1"))
        self.assertFalse(host.is_physical_disk("sda1"))
        self.assertFalse(host.is_physical_disk("loop0"))
        self.assertFalse(host.is_physical_disk("dm-0"))
        self.assertTrue(host.is_physical_nic("enp6s0"))
        self.assertTrue(host.is_physical_nic("eth0"))
        self.assertFalse(host.is_physical_nic("lo"))
        self.assertFalse(host.is_physical_nic("docker0"))
        self.assertFalse(host.is_physical_nic("bond0"))
        self.assertFalse(host.is_physical_nic("vmbr0"))
        self.assertFalse(host.is_physical_nic("enp6s0.100"))
        self.assertFalse(host.is_physical_nic("veth1234"))
        self.assertFalse(host.is_physical_nic("tailscale0"))
        self.assertEqual(w.cap_str(round(4.2 * w.TIB)), "4.2 TB")
        self.assertEqual(w.cap_str(round(512 * GIB)), "512 GB")
        self.assertEqual(w.bps_str(4.8 * GIB), "4.8 GB/s")
        self.assertEqual(w.bps_str(120 * w.MIB), "120 MB/s")
        self.assertEqual(w.bps_str(512 * 1024), "512 KB/s")
        s = build_state()
        self.assertGreater(s.io_peaks.get("disk_rd", 0), 0)
        s.reset_peaks()
        self.assertEqual(s.io_peaks, {})

    def test_panels_menu_reflow_and_python310_toml_fallback(self):
        s = build_state()
        s.view.menu = True
        m_txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("RIGTOP PANELS", m_txt)
        self.assertIn("[x] 1  System RAM, Swap & DIMMs", m_txt)
        self.assertIn("(tight)", m_txt)

        s.view = st.View(show_ram=False, show_cpu=False, show_summary=False, show_storage=False, show_gpu_procs=False)
        gpu_only = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertNotIn("SYSTEM RAM", gpu_only)
        self.assertNotIn("RIG AVERAGES & OUTLIERS", gpu_only)
        self.assertIn("HS ", gpu_only)

        s.view = st.View(show_gpu_procs=False)
        no_gp = "\n".join(w.plain(ln) for ln in layout.render(s, 108, 105))
        self.assertIn("RIG AVERAGES & OUTLIERS", no_gp)
        self.assertIn("STORAGE & NETWORK", no_gp)
        self.assertNotIn("GPU PROCESSES", no_gp)

        s.view = st.View(show_ram=False, show_gpus=False, show_cpu=False, show_summary=False, show_storage=False, show_gpu_procs=False)
        all_off = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("All panels hidden", all_off)

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {"XDG_CONFIG_HOME": tmp}):
                v = st.View(theme="cvd", show_ram=False, show_storage=False, show_gpu_procs=True)
                st.save_config(v, expected_dimms=8, thresholds={"vram_crit": 96})
                with patch.object(st, "tomllib", None):
                    loaded = st.load_config()
                self.assertEqual(loaded["theme"], "cvd")
                self.assertFalse(loaded["show_ram"])
                self.assertFalse(loaded["show_storage"])
                self.assertTrue(loaded["show_gpu_procs"])
                self.assertEqual(loaded["expected_dimms"], 8)
                self.assertEqual(loaded["thresholds"]["vram_crit"], 96)

    def test_handle_key_azerty_superscript_and_state_transitions(self):
        s = build_state()
        dummy_sampler = SimpleNamespace(trigger=lambda: None)
        # French AZERTY unshifted '\u00b2' matches str.isdigit() but must not crash int().
        self.assertTrue(cli.handle_key(s, "\u00b2", dummy_sampler, 40, 115))
        # '/' inside charts clears charts when switching to processes.
        s.view.charts = True
        cli.handle_key(s, "/", dummy_sampler, 40, 115)
        self.assertTrue(s.view.processes)
        self.assertFalse(s.view.charts)
        self.assertTrue(s.view.editing)
        cli.handle_key(s, "\x1b", dummy_sampler, 40, 115)  # exit editing
        cli.handle_key(s, "\x1b", dummy_sampler, 40, 115)  # exit processes
        cli.handle_key(s, "g", dummy_sampler, 40, 115)
        self.assertTrue(s.view.gpu_list)
        cli.handle_key(s, "p", dummy_sampler, 40, 115)
        self.assertTrue(s.view.processes)
        self.assertFalse(s.view.gpu_list)

    def test_theme_cycle_and_shift_t_ghz_toggle(self):
        s = build_state()
        dummy_sampler = SimpleNamespace(trigger=lambda: None)
        self.assertEqual(s.view.theme, "dark")
        expected = ["transparent", "light", "cvd", "solid", "nvtop", "dark"]
        for name in expected:
            cli.handle_key(s, "t", dummy_sampler, 40, 115)
            self.assertEqual(s.view.theme, name)
            self.assertIn("Theme:", s.active_toast())
        self.assertFalse(s.view.threads_ghz)
        cli.handle_key(s, "T", dummy_sampler, 40, 115)
        self.assertTrue(s.view.threads_ghz)
        cli.handle_key(s, "T", dummy_sampler, 40, 115)
        self.assertFalse(s.view.threads_ghz)

    def test_solid_and_nvtop_themes_disable_bar_conditional_formatting(self):
        s = build_state()
        # Drive card 0 past VRAM crit (99%) and Power crit (101%) while keeping core/vram hot.
        s.cards[0]["used"] = round(s.cards[0]["total"] * 0.99)
        s.cards[0]["fill"] = 99.0
        s.cards[0]["watts"] = 314.0
        s.cards[0]["limit"] = 310.0
        s.cards[0]["gpu"] = 85
        s.cards[0]["core"] = 86
        s.cards[0]["junction"] = 95

        def _exact_roles(ln, targets):
            return {r for t, r in ln if t.strip() in targets}

        # Solid theme: distinct fixed colors (mint/blue/violet), solid block bars, zero amber/crit on GPU/VRAM/PWR.
        s.view.theme = "solid"
        for lay, width, height in (
            ("auto", 115, 40),
            ("auto", 150, 52),
            ("auto", 108, 105),
            ("grid3", 120, 42),
            ("table", 120, 30),
        ):
            s.view.layout = lay
            frame = layout.render(s, width, height)
            all_roles = {r for ln in frame for _, r in ln}
            # Thermal pills remain conditional.
            self.assertIn("tpill_crit", all_roles, f"thermal pill lost in solid {lay} {width}x{height}")
            if lay == "table":
                card0_ln = next(ln for ln in frame if "0 3090" in w.plain(ln))
                self.assertTrue(any("\u2588" in t and r == "mint" for t, r in card0_ln), card0_ln)
                self.assertTrue(any("\u2588" in t and r == "blue" for t, r in card0_ln), card0_ln)
                self.assertIn("violet", _exact_roles(card0_ln, {"314/310"}))
                continue
            gpu_lbl = "GPU"
            mem_lbl = "MEM" if lay == "grid3" else "VRAM"
            gpu_ln = next(ln for ln in frame if f"{gpu_lbl} " in w.plain(ln) and "85%" in w.plain(ln))
            vram_ln = next(ln for ln in frame if f"{mem_lbl} " in w.plain(ln) and "99%" in w.plain(ln))
            pwr_ln = next(ln for ln in frame if "PWR " in w.plain(ln) and "314/310W" in w.plain(ln))
            self.assertTrue(any("\u2588" in t and r == "mint" for t, r in gpu_ln), gpu_ln)
            self.assertTrue(any("\u2588" in t and r == "blue" for t, r in vram_ln), vram_ln)
            self.assertTrue(any("\u2588" in t and r == "violet" for t, r in pwr_ln), pwr_ln)
            self.assertTrue(_exact_roles(gpu_ln, {"GPU", "85%"}) & {"mint", "mint_bold"}, gpu_ln)
            self.assertTrue(_exact_roles(vram_ln, {mem_lbl, "99%"}) & {"blue", "blue_bold"}, vram_ln)
            self.assertTrue(_exact_roles(pwr_ln, {"PWR", "314/310W"}) & {"violet", "violet_bold"}, pwr_ln)
            self.assertFalse(_exact_roles(vram_ln, {mem_lbl, "99%"}) & {"amber", "crit"}, vram_ln)
            self.assertFalse(_exact_roles(pwr_ln, {"PWR", "314/310W"}) & {"amber", "crit"}, pwr_ln)

        # nvtop theme: distinct fixed labels (mint/blue/violet) + vertical green `|` bars (`nvbar`).
        s.view.theme = "nvtop"
        for lay, width, height in (
            ("auto", 115, 40),
            ("auto", 150, 52),
            ("auto", 108, 105),
            ("grid3", 120, 42),
            ("table", 120, 30),
        ):
            s.view.layout = lay
            frame = layout.render(s, width, height)
            all_roles = {r for ln in frame for _, r in ln}
            self.assertIn("tpill_crit", all_roles, f"thermal pill lost in nvtop {lay} {width}x{height}")
            if lay == "table":
                card0_ln = next(ln for ln in frame if "0 3090" in w.plain(ln))
                self.assertTrue(any("|" in t and r == "nvbar" for t, r in card0_ln), card0_ln)
                self.assertIn("violet", _exact_roles(card0_ln, {"314/310"}))
                continue
            mem_lbl = "MEM" if lay == "grid3" else "VRAM"
            gpu_ln = next(ln for ln in frame if "GPU " in w.plain(ln) and "85%" in w.plain(ln))
            vram_ln = next(ln for ln in frame if f"{mem_lbl} " in w.plain(ln) and "99%" in w.plain(ln))
            pwr_ln = next(ln for ln in frame if "PWR " in w.plain(ln) and "314/310W" in w.plain(ln))
            for ln, targets, expected_lbl in (
                (gpu_ln, {"GPU", "85%"}, {"mint", "mint_bold"}),
                (vram_ln, {mem_lbl, "99%"}, {"blue", "blue_bold"}),
                (pwr_ln, {"PWR", "314/310W"}, {"violet", "violet_bold"}),
            ):
                self.assertTrue(any("|" in t and r == "nvbar" for t, r in ln), ln)
                roles = _exact_roles(ln, targets)
                self.assertTrue(roles & expected_lbl, ln)
                self.assertFalse(roles & {"amber", "crit"}, ln)

    def test_interactive_update_check_non_blocking_states(self):
        import time as _time
        s = build_state()
        dummy_sampler = SimpleNamespace(trigger=lambda: None)
        cases = [
            (("update", "1.2.2", "https://example.invalid/rel", ""), "Update v1.2.2 avail (apt install --only-upgrade)"),
            (("current", "1.2.2", "https://example.invalid/rel", ""), "Up to date (v1.2.2)"),
            (("error", "", "https://example.invalid/rel", "offline"), "Update check failed"),
        ]
        for ret, expect_substr in cases:
            cli.handle_key(
                s,
                "u",
                dummy_sampler,
                40,
                115,
                update_fn=lambda st_obj, r=ret: cli._start_interactive_update_check(st_obj, query_fn=lambda r=r: r),
            )
            deadline = _time.monotonic() + 2.0
            while s._update_checking and _time.monotonic() < deadline:
                _time.sleep(0.01)
            self.assertFalse(s._update_checking)
            self.assertIn(expect_substr, s.active_toast())

    def test_footer_shows_theme_update_and_preserves_toast(self):
        s = build_state()
        for width in (108, 115, 150):
            line = w.plain(layout.render_footer(s, width, w.UNICODE))
            self.assertEqual(w.text_width(line), width)
            self.assertIn("u update", line)
            self.assertIn("? help", line)
            self.assertIn("q quit", line)
            if width >= 145:
                self.assertIn("t theme:dark", line)
            else:
                self.assertIn("t theme", line)
        for width, msg in ((108, "Up to date (v1.2.2)"), (115, "Theme: Light")):
            s.set_toast(msg)
            line = w.plain(layout.render_footer(s, width, w.UNICODE))
            self.assertEqual(w.text_width(line), width)
            self.assertIn(msg, line)
            self.assertIn("? help", line)
            self.assertIn("q quit", line)

    def test_gpu_dock_orders_primary_before_peer_and_uses_gb(self):
        s = build_state()
        s.view.gpu_list = True
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40))
        self.assertIn("21.0 GB", txt)
        self.assertNotIn("VRAM MiB", txt)
        self.assertIn("VLLM::Worker_TP0_EP0", txt)
        self.assertIn("[peer]", txt)
        self.assertLess(txt.index("VLLM::Worker_TP0_EP0"), txt.index("VLLM::Worker_TP1_EP1 [peer]"))

    def test_json_and_diagnose_payloads_omit_uuids(self):
        s = build_state()
        payload = cli._snapshot_payload(s)
        dumped = json.dumps(payload)
        self.assertNotIn("GPU-00000000-abcd", dumped)
        self.assertEqual(payload["version"], "1.2.2")
        self.assertEqual(len(payload["gpus"]), 9)

    def test_err_drp_burst_threshold_and_peer_dock_hint(self):
        s = build_state()
        s.interval = 1.0
        # 2 drops/s routine multicast noise stays dim.
        s.host["network"].update(err=0, drop=208000, err_delta=0, drop_delta=2)
        box_calm = layout.render_storage_net_box(s, 45, w.UNICODE)
        ed_calm = [r for ln in box_calm for t, r in ln if "0/208K" in t]
        self.assertEqual(ed_calm, ["dim"])
        # >= 10 drops/s burst lights amber.
        s.host["network"].update(err=0, drop=208012, err_delta=0, drop_delta=12)
        box_burst = layout.render_storage_net_box(s, 45, w.UNICODE)
        ed_burst = [r for ln in box_burst for t, r in ln if "0/208K" in t]
        self.assertEqual(ed_burst, ["amber"])
        # Any live error lights crit immediately.
        s.host["network"].update(err=1, drop=208012, err_delta=1, drop_delta=0)
        box_err = layout.render_storage_net_box(s, 45, w.UNICODE)
        ed_err = [r for ln in box_err for t, r in ln if "1/208K" in t]
        self.assertEqual(ed_err, ["crit"])
        # Compact GPU PROCESSES header surfaces `e: peers` when peer rows exist and width allows.
        dock_lines = layout.render_gpu_process_dock(s, 62, 12, w.UNICODE, compact=True)
        self.assertIn("e: peers", w.plain(dock_lines[0]))

    def test_custom_vram_fill_and_power_thresholds(self):
        s = build_state()
        s.thresholds.update(vram_fill_warn=96.0, vram_fill_crit=99.5, pwr_warn=99.0, pwr_crit=102.0)
        s.view.theme = "dark"
        s.cards[0]["used"] = round(s.cards[0]["total"] * 0.94)
        s.cards[0]["fill"] = 94.0
        s.cards[0]["watts"] = 301.0
        s.cards[0]["limit"] = 310.0  # 97.1%
        frame = layout.render(s, 115, 40)
        vram_ln = next(ln for ln in frame if "VRAM " in w.plain(ln) and "94%" in w.plain(ln))
        pwr_ln = next(ln for ln in frame if "PWR " in w.plain(ln) and "301/310W" in w.plain(ln))
        self.assertEqual({r for t, r in vram_ln if t.strip() in ("VRAM", "94%")}, {"blue"})
        self.assertEqual({r for t, r in pwr_ln if t.strip() in ("PWR", "301/310W")}, {"mint"})

    def test_eight_dimms_keep_3_box_memory_band(self):
        s = build_state(n_dimms=8)
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 116, 40))
        self.assertIn("SYSTEM RAM", txt)
        self.assertIn("DIMMS (8)", txt)
        self.assertIn("ECC 0/0", txt)

    def test_cpu_grid_no_jammed_pipe(self):
        s = build_state()
        txt = "\n".join(w.plain(ln) for ln in layout.render(s, 150, 40))
        for ln in txt.splitlines():
            if "00 " in ln and "01 " in ln:
                for ch_idx, ch in enumerate(ln):
                    if ch == "\u2502" and ch_idx > 0 and ch_idx < len(ln) - 1:
                        self.assertNotIn(ln[ch_idx - 1], "0123456789%", ln)


class TestDrmMultiVendor(unittest.TestCase):
    def _write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_amd_and_intel_xe_cycles_and_mixed_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drm = root / "drm"
            proc = root / "proc"
            pci_ids = root / "pci.ids"
            self._write(pci_ids, "1002  Advanced Micro Devices\n\t744c  Navi 31 [Radeon RX 7900 XTX]\n8086  Intel\n\te20b  Battlemage G21 [Arc B580]\n")

            amd_pci = drm / "card0" / "device"
            self._write(amd_pci / "uevent", "DRIVER=amdgpu\nPCI_SLOT_NAME=0000:03:00.0\n")
            self._write(amd_pci / "vendor", "0x1002\n")
            self._write(amd_pci / "device", "0x744c\n")
            self._write(amd_pci / "unique_id", "0xdeadbeef12345678\n")
            self._write(amd_pci / "gpu_busy_percent", "84\n")
            self._write(amd_pci / "mem_busy_percent", "62\n")
            self._write(amd_pci / "mem_info_vram_used", str(18 * GIB) + "\n")
            self._write(amd_pci / "mem_info_vram_total", str(24 * GIB) + "\n")
            self._write(amd_pci / "pp_dpm_sclk", "0: 500Mhz\n1: 2450Mhz *\n2: 2600Mhz\n")
            self._write(amd_pci / "pp_dpm_mclk", "0: 96Mhz\n1: 1249Mhz *\n")
            self._write(amd_pci / "current_link_speed", "16.0 GT/s PCIe\n")
            self._write(amd_pci / "current_link_width", "16\n")
            self._write(amd_pci / "max_link_speed", "16.0 GT/s PCIe\n")
            self._write(amd_pci / "max_link_width", "16\n")
            hw_amd = amd_pci / "hwmon" / "hwmon5"
            self._write(hw_amd / "name", "amdgpu\n")
            self._write(hw_amd / "temp1_label", "edge\n")
            self._write(hw_amd / "temp1_input", "61000\n")
            self._write(hw_amd / "temp2_label", "junction\n")
            self._write(hw_amd / "temp2_input", "79000\n")
            self._write(hw_amd / "temp2_crit", "110000\n")
            self._write(hw_amd / "temp3_label", "mem\n")
            self._write(hw_amd / "temp3_input", "82000\n")
            self._write(hw_amd / "power1_average", "312000000\n")
            self._write(hw_amd / "power1_cap", "355000000\n")
            self._write(hw_amd / "pwm1", "178\n")
            self._write(hw_amd / "pwm1_max", "255\n")
            self._write(hw_amd / "fan1_input", "2150\n")
            (drm / "card0-DP-1").mkdir(parents=True)

            # Card 1: Intel Arc B580 using upstream xe tile0/physical_vram_size_bytes + drm-cycles-*
            int_pci = drm / "card1" / "device"
            self._write(int_pci / "uevent", "DRIVER=xe\nPCI_SLOT_NAME=0000:05:00.0\n")
            self._write(int_pci / "vendor", "0x8086\n")
            self._write(int_pci / "device", "0xe20b\n")
            self._write(int_pci / "tile0" / "physical_vram_size_bytes", str(12 * GIB) + "\n")
            self._write(int_pci / "tile0" / "gt0" / "freq0" / "act_freq", "2650\n")
            self._write(int_pci / "tile0" / "gt0" / "freq0" / "max_freq", "2850\n")
            self._write(int_pci / "current_link_speed", "16.0 GT/s PCIe\n")
            self._write(int_pci / "current_link_width", "8\n")
            hw_int = int_pci / "hwmon" / "hwmon6"
            self._write(hw_int / "name", "xe\n")
            self._write(hw_int / "temp1_label", "pkg\n")
            self._write(hw_int / "temp1_input", "54000\n")
            self._write(hw_int / "temp2_label", "vram\n")
            self._write(hw_int / "temp2_input", "66000\n")
            self._write(hw_int / "energy1_input", "100000000\n")
            self._write(hw_int / "power1_cap", "190000000\n")
            self._write(hw_int / "fan1_input", "1400\n")

            # Card 2: ASPEED BMC, Card 3: NVIDIA, Card 4: unbound -> all must be skipped
            self._write(drm / "card2" / "device" / "uevent", "DRIVER=ast\nPCI_SLOT_NAME=0000:08:00.0\n")
            self._write(drm / "card2" / "device" / "vendor", "0x1a03\n")
            self._write(drm / "card3" / "device" / "uevent", "DRIVER=nvidia\nPCI_SLOT_NAME=0000:01:00.0\n")
            self._write(drm / "card3" / "device" / "vendor", "0x10de\n")
            self._write(drm / "card4" / "device" / "uevent", "PCI_SLOT_NAME=0000:09:00.0\n")
            self._write(drm / "card4" / "device" / "vendor", "0x1002\n")

            fd_amd = "drm-driver:\tamdgpu\ndrm-client-id:\t42\ndrm-pdev:\t0000:03:00.0\ndrm-memory-vram:\t16384 MiB\ndrm-engine-gfx:\t1000000000 ns\n"
            self._write(proc / "4200" / "fdinfo" / "3", fd_amd)
            self._write(proc / "4200" / "fdinfo" / "4", fd_amd)
            fd_int_1 = (
                "drm-driver:\txe\ndrm-client-id:\t7\ndrm-pdev:\t0000:05:00.0\n"
                "drm-resident-vram0:\t4096 MiB\n"
                "drm-cycles-ccs:\t1000\ndrm-total-cycles-ccs:\t2000\n"
            )
            fd_int_2 = (
                "drm-driver:\txe\ndrm-client-id:\t7\ndrm-pdev:\t0000:05:00.0\n"
                "drm-resident-vram0:\t4096 MiB\n"
                "drm-cycles-ccs:\t1500\ndrm-total-cycles-ccs:\t3000\n"
            )
            self._write(proc / "4300" / "fdinfo" / "3", fd_int_1)

            with patch.object(gpu_drm.time, "monotonic", side_effect=[100.0, 101.0]):
                collector = gpu_drm.DrmGpus(drm_root=drm, proc_root=proc, pci_ids_paths=(pci_ids,))
                self.assertEqual(collector.count, 2)
                collector.sample(start_index=1)
                self._write(hw_int / "energy1_input", "235000000\n")
                self._write(proc / "4200" / "fdinfo" / "3", fd_amd.replace("1000000000 ns", "1800000000 ns"))
                self._write(proc / "4200" / "fdinfo" / "4", fd_amd.replace("1000000000 ns", "1800000000 ns"))
                self._write(proc / "4300" / "fdinfo" / "3", fd_int_2)
                cards2 = collector.sample(start_index=1)

            amd, intel = cards2
            self.assertEqual(amd["index"], 1)
            self.assertEqual(amd["core"], 61.0)
            self.assertEqual(amd["hotspot"], 79.0)
            self.assertEqual(amd["junction"], 82.0)
            self.assertIsNone(amd["rx"])  # blocking pcie_bw intentionally removed
            self.assertEqual(amd["procs"][0]["used"], 16384 * w.MIB)
            self.assertEqual(amd["procs"][0]["gpu"], 80)

            self.assertEqual(intel["index"], 2)
            self.assertIn("Arc B580", intel["name"])
            self.assertAlmostEqual(intel["watts"], 135.0, places=1)
            self.assertEqual(intel["gpu"], 50)  # 500 / 1000 cycles delta
            self.assertEqual(intel["used"], 4096 * w.MIB)
            self.assertEqual(intel["total"], 12 * GIB)

            s = st.State(hostname="mixed-rig")
            h = make_host()
            h["model"] = "Intel(R) Core(TM) i9-14900K"
            h["temps"] = dict(primary=("Package id 0", 58.0), peak=("Core 3", 64.0), ccds=[("Core 0", 56.0), ("Core 3", 64.0)])
            h["processes"][4200] = dict(pid=4200, name="vllm", label="vllm-rocm", cmdline="vllm-rocm", user="root", state="R", threads=16, rss=4 * GIB, cpu=80.0)
            h["processes"][4300] = dict(pid=4300, name="llama", label="llama-sycl", cmdline="llama-sycl", user="root", state="R", threads=8, rss=2 * GIB, cpu=40.0)
            mixed_cards = [make_cards(1)[0], amd, intel]
            s.update(h, mixed_cards)
            for wc, hc, charts in ((115, 40, False), (108, 105, False), (112, 83, True)):
                s.view = st.View(charts=charts)
                frame = layout.render(s, wc, hc)
                self.assertEqual(len(frame), hc)
                txt = "\n".join(w.plain(ln) for ln in frame)
                self.assertIn("7900 XTX", txt)
                self.assertIn("Arc B580", txt)
                self.assertIn("C3", txt)

    def test_fdinfo_permission_error_marks_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drm = root / "drm"
            proc = root / "proc"
            int_pci = drm / "card0" / "device"
            self._write(int_pci / "uevent", "DRIVER=xe\nPCI_SLOT_NAME=0000:05:00.0\n")
            self._write(int_pci / "vendor", "0x8086\n")
            self._write(int_pci / "device", "0xe20b\n")
            self._write(int_pci / "tile0" / "physical_vram_size_bytes", str(12 * GIB) + "\n")
            (proc / "999" / "fdinfo").mkdir(parents=True)
            orig_scandir = os.scandir

            def _fake_scandir(path):
                if str(path).endswith("fdinfo"):
                    raise PermissionError("denied")
                return orig_scandir(path)

            collector = gpu_drm.DrmGpus(drm_root=drm, proc_root=proc, pci_ids_paths=())
            with patch.object(gpu_drm.os, "scandir", side_effect=_fake_scandir):
                cards = collector.sample()
            self.assertTrue(cards[0]["incomplete"])
            self.assertIsNone(cards[0]["gpu"])

    def test_phantom_gpu_easter_egg_offline_and_isolated(self):
        ca = "Fm9oWmpi71d8bwVyFoYcNB2cpVb2WBdq5pfUpbuppump"
        sampler = SimpleNamespace(trigger=lambda: None)
        s = st.State(hostname="test-node")
        h = make_host()
        cards = make_cards(4)
        for c in cards:
            c["fan"] = 58
            c["fan_rpm"] = 1790
        s.update(h, cards)
        orig_cards_len = len(s.cards)

        # Default UI, help modal, JSON export, and saved TOML never expose CA or phantom toggle.
        self.assertFalse(s.view.phantom_gpu)
        for wc, hc in ((115, 40), (108, 105)):
            txt = "\n".join(w.plain(ln) for ln in layout.render(s, wc, hc))
            self.assertNotIn(ca, txt)
            self.assertNotIn("phantom_gpu", txt)
        help_txt = "\n".join(w.plain(ln) for ln in layout.render_help_modal(100, w.UNICODE))
        self.assertNotIn(ca, help_txt)
        self.assertNotIn("$", help_txt)
        payload = json.dumps(cli._snapshot_payload(s))
        self.assertNotIn(ca, payload)
        self.assertNotIn("phantom", payload.lower())
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.toml"
            st.save_config(s.view, override=str(cfg))
            self.assertNotIn("phantom", cfg.read_text(encoding="utf-8").lower())

        base_banner = w.plain(layout.render_banner(s, 115, w.UNICODE))
        base_summary = "\n".join(w.plain(ln) for ln in layout.render_summary_box_2col(s, 45, w.UNICODE))

        # Secret trigger: '?' opens help, '$' toggles phantom GPU and closes help.
        cli.handle_key(s, "?", sampler, 40, 115)
        self.assertTrue(s.view.help)
        cli.handle_key(s, "$", sampler, 40, 115)
        self.assertFalse(s.view.help)
        self.assertTrue(s.view.phantom_gpu)
        self.assertIn("Phantom GPU", s.active_toast())
        self.assertEqual(len(s.cards), orig_cards_len)
        self.assertNotIn(ca, json.dumps(cli._snapshot_payload(s)))

        # Banner and summary telemetry remain 100% identical (phantom excluded from real stats).
        self.assertEqual(w.plain(layout.render_banner(s, 115, w.UNICODE)), base_banner)
        self.assertEqual(
            "\n".join(w.plain(ln) for ln in layout.render_summary_box_2col(s, 45, w.UNICODE)),
            base_summary,
        )

        # Renders full 44-char CA uncut across themes and both primary layouts without hitboxes.
        for theme in ("dark", "solid", "nvtop"):
            s.view.theme = theme
            for wc, hc, lay in ((108, 105, "stack"), (115, 40, "auto")):
                s.view.layout = lay
                s.view.gpu_scroll = 10**9
                frame = layout.render(s, wc, hc)
                self.assertEqual(len(frame), hc)
                for ln in frame:
                    self.assertEqual(display_width(w.plain(ln)), wc)
                txt = "\n".join(w.plain(ln) for ln in frame)
                self.assertIn(ca, txt, f"CA missing or clipped in {theme} {wc}x{hc} {lay}")
                self.assertIn("RIGTOP", txt)
                self.assertFalse(any(cid == gpu_view._PHANTOM_ID for *_, cid in s.gpu_hitboxes))

        # Exact width holds across narrow viewports, grid modes, and ASCII glyphs.
        s.view.theme = "dark"
        for lay in ("auto", "table", "grid2", "grid3"):
            s.view.layout = lay
            for wc, hc, gl in ((60, 20, w.UNICODE), (80, 24, w.ASCII), (150, 52, w.UNICODE)):
                frame = layout.render(s, wc, hc, glyphs=gl)
                self.assertEqual(len(frame), hc)
                for ln in frame:
                    self.assertEqual(display_width(w.plain(ln)), wc)

        # Works cleanly on a 0-GPU host too.
        s0 = st.State(hostname="cpu-only")
        s0.update(h, [])
        s0.view.phantom_gpu = True
        frame0 = layout.render(s0, 108, 40)
        self.assertEqual(len(frame0), 40)
        self.assertIn(ca, "\n".join(w.plain(ln) for ln in frame0))
        self.assertEqual(len(s0.cards), 0)

        # Dismiss via '?' then '$' again.
        s.view.layout = "auto"
        cli.handle_key(s, "?", sampler, 40, 115)
        cli.handle_key(s, "$", sampler, 40, 115)
        self.assertFalse(s.view.phantom_gpu)
        self.assertNotIn(ca, "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40)))

        # Dismiss via Esc unwind.
        cli.handle_key(s, "?", sampler, 40, 115)
        cli.handle_key(s, "$", sampler, 40, 115)
        self.assertTrue(s.view.phantom_gpu)
        cli.handle_key(s, "\x1b", sampler, 40, 115)
        self.assertFalse(s.view.phantom_gpu)
        self.assertNotIn(ca, "\n".join(w.plain(ln) for ln in layout.render(s, 115, 40)))

    def test_rpm_pwr_padding_gap_in_rows_mode(self):
        s = st.State(hostname="fan-node")
        h = make_host()
        cards = make_cards(4)
        for i, c in enumerate(cards):
            c["fan"] = 58 if i == 0 else 95
            c["fan_rpm"] = 1790 if i == 0 else 2880
        s.update(h, cards)
        s.view.show_cpu = False
        s.view.show_summary = False
        s.view.show_storage = False
        s.view.show_gpu_procs = False
        for wc, hc in ((115, 40), (122, 29)):
            frame = layout.render(s, wc, hc)
            txt = "\n".join(w.plain(ln) for ln in frame)
            self.assertNotIn("rpm)PWR", txt, f"rpm) touches PWR at {wc}x{hc}")
            self.assertIn("rpm) ", txt, f"missing space after rpm) at {wc}x{hc}")


if __name__ == "__main__":
    unittest.main()
