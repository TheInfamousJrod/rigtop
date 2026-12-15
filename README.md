# RigTop

A single-screen, read-only Linux terminal monitor for multi-GPU NVIDIA workstations and local AI servers. It puts `nvtop`-style per-GPU telemetry (including rootless GeForce VRAM junction temperatures and NVLink peer pairing) next to `btop`-style CPU, system RAM, ECC, DIMM temperature, and process views in one SSH session, with no root required and nothing left running after you quit.

![RigTop default 1-GPU-per-row view (simulated 9-GPU load, 115x40)](assets/rigtop-default.png)

*Simulated 9-GPU workload at `115x40` showing `GPU 0` focused, its NVLink partner (`GPU 5`, `NV4↔0`) highlighted in cyan, tinted `CORE` / `VRAM` temperature pills (including the red critical pill at `>= 92°C`), `PWR` and `THM` throttle badges, the 3-segment system RAM bar (`Used` / `Cache` / `Free`), ECC `CE/UE` counters, and the 8-metric outlier strip at the bottom.*

---

## Why I Built This

I used to keep `nvtop` in one pane and `btop` in another, and neither covered everything I needed on a densely packed multi-GPU GeForce box under sustained LLM or compute load:

- `nvtop` handles GPU metrics and per-process VRAM attribution well, but standard NVML leaves out GeForce VRAM junction temperatures (GDDR6X on RTX 3090 / 3090 Ti and GDDR7 on RTX 50-series), along with host CPU threads, page cache, ECC, and DIMM sensors.
- `btop` gives a clean CPU and memory view, without GeForce VRAM junction temps, NVLink peer links, or per-process GPU attribution.
- A separate `sudo` `/dev/mem` or BAR0 MMIO reader works for GDDR6X junction checks and soak scripts, not for a monitor you want to leave open over SSH without root.

RigTop checks NVML's standard memory temperature field first. When that comes back empty on a consumer card, it falls back to the read-only primary memory and hotspot thermal channels in NVIDIA's user-mode `libnvidia-api.so.1` library (see [Sensor & Privacy Notes](#sensor--privacy-notes)).

---

## Requirements

- Linux with an NVIDIA driver (`libnvidia-ml.so.1`; optional `libnvidia-api.so.1` for GeForce VRAM junction and hotspot temperatures)
- Python 3.10+ (standard library `curses`, `ctypes`, `threading`; config file loading uses `tomllib` on Python 3.11+)
- `psutil` (the only non-stdlib Python dependency)
- A UTF-8 terminal font with Unicode box-drawing and Braille glyphs (such as Cascadia Mono or JetBrains Mono), or pass `--ascii` for plain ASCII output

---

## Quick Start

```bash
git clone https://github.com/TheInfamousJrod/rigtop.git
cd rigtop
chmod +x rigtop
./rigtop
```

Optional symlink onto your `PATH`:

```bash
mkdir -p ~/.local/bin
ln -s "$(pwd)/rigtop" ~/.local/bin/rigtop
```

Run directly over SSH:

```bash
ssh -t user@host rigtop
```

### CLI Options

```text
rigtop --layout auto          # auto, stack, table, grid3, grid2
rigtop --gpu-processes        # start with the bottom GPU process dock open
rigtop --processes            # start with the full system process table
rigtop --hide-peers           # hide dimmed NVLink/P2P partner-GPU rows
rigtop --ascii                # plain ASCII glyphs (no Braille or Unicode box chars)
rigtop --no-color             # disable colors (also honors NO_COLOR)
rigtop --nvml-only            # skip optional NvAPI memory/hotspot thermal channels
rigtop --interval 2           # refresh cadence in seconds (0.5 to 30, default 1.0)
rigtop --once --width 115 --height 40   # print a single plain-text snapshot and exit
```

---

## More Views

### Tall / Wide Terminal (`150x52`)

As the terminal gets taller, `auto` expands each GPU from 1 row up to 2, 3, 4, or 6 rows per card with a blank line between GPUs, and switches the bottom 8-metric strip from inline sparklines to multi-row 2x4 Braille charts when extra rows remain. At `>= 150` columns, each CPU thread cell shows utilization and GHz side by side.

![RigTop wide 3-row-per-GPU layout (simulated load, 150x52)](assets/rigtop-wide.png)

### GPU Process Dock (`Shift+G`)

Press `Shift+G` for an `nvidia-smi`-style GPU process dock at the bottom while keeping all GPU rows and the 8-metric outlier strip on screen. RigTop reads `/proc/<pid>/cmdline` instead of the 15-character `/proc/<pid>/stat` process name, so workers like `VLLM::Worker_TP0_EP0` and `llama-server (Qwen3.5-9B)` stay distinguishable, and flags secret-bearing arguments with `[redacted]`. Low-VRAM idle NVLink/P2P partner mappings (such as 256 MiB peer contexts from tensor-parallel `vLLM`) are sorted below primary allocations, dimmed, and tagged `[peer]`.

![RigTop with GPU process dock open (simulated load, 115x40)](assets/rigtop-gpu-procs.png)

---

## Key Features

- **One GPU per row by default (`l` cycles layouts):** `auto` keeps every GPU on its own full-width row with a blank line between cards and a status-colored vertical left stripe (`┃`), scaling card height (`1`, `2`, `3`, `4`, or `6` rows) and column width smoothly down to `60x12`. Press `l` to cycle through `Auto (Rows)`, `Expanded` (scrollable 6-row boxed cards), `Compact` (table), `3x3 Grid`, and `2-Col Cards` (with a `RIG TOTALS` card in the spare slot on odd GPU counts).
- **Prominent Core and VRAM temperatures:** Dedicated right-hand thermal zone on every GPU row with tinted, high-contrast `CORE` and `VRAM` pills, matching Core and VRAM bars, hotspot (`H` / `Hot`), and session peak (`p` / `Peak`).
- **NVLink peer pairing:** Calls `nvmlDeviceGetNvLinkRemotePciInfo_v2` at startup and matches each active link to its peer GPU index (`NV4↔5`, `NV4↔6`, etc., `NV4-5` in `--ascii` mode, `NVx↔SW` for NVSwitch). Focusing any GPU highlights its partner badge and left stripe in cyan.
- **NVML throttle badges:** Reads `nvmlDeviceGetCurrentClocksEventReasons` (with fallback to `nvmlDeviceGetCurrentClocksThrottleReasons`) and displays `PWR`, `THM`, `HWS`, `HWT`, or `HWP` badges when a GPU is actively throttled, ignoring idle, application-clock, and display bits.
- **System RAM, ECC, and DIMMs:** Fixed-height 3-box header (never jumps when opening processes) with a 3-segment stacked bar (`Used` / `Cache & reclaimable` / `Free`), world-readable EDAC `ECC CE/UE` badge (`/sys/devices/system/edac/mc/mc*`), dedicated `SWAP` gauge, and `jc42` / `spd5118` DIMM temperature display supporting 0 to 8+ sensors. Retries transient SMBus reads once (`15 ms`) and holds the previous value for up to 2 ticks with a `~` marker during BMC bus contention.
- **CPU telemetry:** Single `/proc/stat` snapshot per interval via `psutil.cpu_times(percpu=True)` giving per-thread load, aggregate `usr` / `sys` / `iow` breakdown, average/peak GHz, `1m / 5m / 15m` load averages, uptime, and `k10temp` / `zenpower` / `coretemp` primary plus hottest CCD temperature (for example, showing `Tccd5` whenever a die is hotter than `Tctl`).
- **8-metric outlier & averages band:** Always displays `GPU avg`, `VRAM used`, `CPU load`, auto-zoomed `RAM used`, `Core max` (with hottest `#GPU`), `VRAM max` (with hottest `#GPU`), `CPU temp` (with hottest CCD tag), and `Power / cap` in a 2x4 grid with inline Braille sparklines or multi-row line charts.
- **Non-blocking UI & lazy `/proc` scanning:** A daemon thread handles concurrent NVML/NvAPI/host polling so scrolling, filtering, and resizing stay responsive with no sampling stall. Only active GPU PIDs are read from `/proc` while on the main dashboard; full `/proc` scans run only when the full process table (`p`) is open. Per-process utilization tracks NVML's own microsecond timestamp so idle GPU processes report `0%` instead of blanks or dashes, reserving dashes strictly for NVML query failures.

---

## Controls

Press `?` inside RigTop for a centered help modal listing every binding.

| Key | Action |
| --- | --- |
| `l` | Cycle GPU layout (`Auto`, `Expanded`, `Compact`, `3x3 Grid`, `2-Col`) |
| `G` (`Shift+G`) | Toggle bottom GPU process dock |
| `p` or `Tab` | Toggle full system process table |
| `Left` / `Right` | Focus previous / next GPU (highlights card and NVLink partner) |
| `0`-`9` | Quick-focus GPU by index (press again to return to all) |
| Mouse click / wheel | Click any GPU row/card to focus; scroll active list or GPU rows |
| `i` | Toggle extended GPU detail (`RX/TX`, `Enc/Dec`, PCI bus, UUID, sensor source) |
| `h` | Cycle inline GPU sparkline metric |
| `t` | Toggle GHz readout inside narrow CPU thread cells |
| `e` / `f` | Hide or show `[peer]` rows / filter GPU dock to focused GPU |
| `Space` | Pause or resume live telemetry updates |
| `R` (`Shift+R`) | Reset session peak VRAM temperature and power |
| `S` (`Shift+S`) | Save current preferences to `~/.config/rigtop/config.toml` |
| `a` `c` `m` `v` `g` `P` | Sort process table (Auto, CPU, RAM, VRAM, GPU/card, PID ascending) |
| `r` | Reverse active process sort direction |
| `x` | Toggle full redacted `/proc/<pid>/cmdline` in process views |
| `/` | Filter processes by name, command line, user, or PID |
| `Up`/`Dn`, `PgUp`/`PgDn`, `Home`/`End` | Scroll active list or overflowing GPU rows |
| `Esc` | Step back one layer (edit -> help -> processes -> dock -> focus) |
| `q` | Quit |

---

## Thermal Color Thresholds

| Sensor | Mint (cool) | Gold | Amber | Orange | Red (critical) |
| --- | --- | --- | --- | --- | --- |
| VRAM junction | `< 55°C` | `55-71°C` | `72-83°C` | `84-91°C` | `>= 92°C` |
| GPU core / CPU | `< 55°C` | `55-69°C` | - | `70-81°C` | `>= 82°C` |
| GPU hotspot | `< 65°C` | `65-79°C` | - | `80-91°C` | `>= 92°C` |
| DIMM | `< 45°C` | `45-54°C` | - | `55-64°C` | `>= 65°C` |

---

## Project Structure

| File | Responsibility |
| --- | --- |
| `rigtop` | CLI entrypoint, `curses` palette, mouse/key handling, flicker-free rendering, and background sampler thread |
| `gpu.py` | Read-only `ctypes` NVML collector (concurrent per-GPU polling, throttle flags, NVLink peer PCI mapping, process utilization) |
| `thermals.py` | Optional read-only `libnvidia-api.so.1` primary memory and hotspot thermal channel reader |
| `host.py` | Linux CPU (`cpu_times` single-read breakdown), CCD temps, RAM/swap, EDAC ECC, `jc42`/`spd5118` retry/stale cache, and redacted `/proc` scanner |
| `widgets.py` | Pure rendering primitives (Unicode/ASCII glyph sets, centerline meters, stacked bars, Bresenham Braille traces, boxes, thermal tones) |
| `state.py` | View state, 300-sample ring buffers, session peaks, transient toasts, and TOML config persistence |
| `gpu_view.py` | GPU renderers (1-GPU-per-row auto-scaling bands, 6-row expanded cards, compact table, optional `grid3`/`grid2`, thermal pill block) |
| `layout.py` | Top-level responsive frame composer (banner, RAM/swap/DIMM band, CPU grid, 8-metric outlier band, GPU dock, process table, help modal) |
| `tests/test_rigtop.py` | Unit tests covering `cmdline` redaction, peer tagging, NVML helpers, widgets, NVLink labels, config round-trip, and a 2,200+ frame resize matrix |

---

## Sensor & Privacy Notes

- **NvAPI VRAM temperatures:** Standard NVML (`NVML_FI_DEV_MEMORY_TEMP`) is queried first. On consumer GeForce cards where NVML returns no reading, `thermals.py` calls undocumented, read-only `nvapi_QueryInterface` thermal channel IDs in `libnvidia-api.so.1` (matching community implementations such as [LACT](https://github.com/ilya-zlobintsev/LACT/blob/master/lact-daemon/src/server/gpu_controller/nvidia/nvapi.rs) and [Oryn](https://github.com/rusty725/oryn/blob/main/src/nvapi.rs)). Checked against GA102 BAR0 `0x0000E2A8` junction reads on RTX 3090 under load (exact degree match on driver 595.112.07), and tested on RTX 5060 Ti for memory temperature readings. Cards without an exposed memory temperature sensor (such as GDDR6 RTX 3060) leave VRAM temperature blank rather than substituting core temperature. Ambiguous multi-domain PCI bus matches are dropped, and `--nvml-only` disables `libnvidia-api.so.1` completely.
- **Process argument redaction:** Flags such as `--api-key`, `--apikey`, `--token`, `--access-token`, `--hf-token`, `--password`, `--passwd`, `--secret`, `--auth`, and `*_KEY=...` / `*_TOKEN=...` / `*_SECRET=...` / `*_PASSWORD=...` assignments are replaced with `[redacted]` before display.
- **Physical DIMM count:** Some server boards expose only a subset of installed RDIMMs to Linux `jc42` over SMBus (with the rest behind a BMC or mux). If you want the header to show `DIMMS (4/8)` instead of `DIMMS (4)`, add `expected_dimms = 8` to `~/.config/rigtop/config.toml`.

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Related Projects

- [local-llm-hardware-benchmarks](https://github.com/TheInfamousJrod/local-llm-hardware-benchmarks) - Hardware x model local LLM benchmark hub and reproducible serving recipes
- [llm-gpu-oc-undervolt-toolkit](https://github.com/TheInfamousJrod/llm-gpu-oc-undervolt-toolkit) - V/F undervolting, GDDR6X telemetry, jitter gating, and 30-minute thermal soak tools
- [vllm-nvlink-pair-comm](https://github.com/TheInfamousJrod/vllm-nvlink-pair-comm) - User-space CUDA AllReduce and AllGather for NVLink-paired PCIe workstations

---

## License

[Apache License 2.0](LICENSE)
