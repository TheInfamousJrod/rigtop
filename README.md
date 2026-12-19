# RigTop

A single-screen, read-only Linux terminal monitor for multi-GPU workstations and local AI servers (NVIDIA, AMD, and Intel GPUs; AMD and Intel CPUs). It puts `nvtop`-style per-GPU telemetry (including rootless GeForce VRAM junction temperatures and NVLink peer pairing) next to `btop`-style CPU, system RAM, ECC, DIMM temperature, Storage & Network, and process views in one SSH session, with no root required and nothing left running after you quit.

![RigTop default 1-GPU-per-row view (simulated 9-GPU load, 115x40)](assets/rigtop-default.png)

*Simulated 9-GPU workload at `115x40` showing `GPU 0` focused (at `100%` power, amber), its NVLink partner (`GPU 5`, `NV4↔0`, at `101%` power, red) highlighted in cyan, tinted `CORE` / `VRAM` temperature pills (including the red critical pill at `>= 92°C`), `PWR` and `THM` throttle badges, centered `■` legend swatches above the 3-segment system RAM bar, `GB` capacity formatting with a single space, ECC `CE/UE` counters, and the numeric 8-metric outlier strip at the bottom.*

---

## Why I Built This

I used to keep `nvtop` in one pane and `btop` in another, and neither covered everything I needed on a densely packed multi-GPU GeForce box under sustained LLM or compute load:

- `nvtop` handles GPU metrics and per-process VRAM attribution well, but standard NVML leaves out GeForce VRAM junction temperatures (GDDR6X on RTX 3090 / 3090 Ti and GDDR7 on RTX 50-series), along with host CPU threads, page cache, ECC, and DIMM sensors.
- `btop` gives a clean CPU and memory view, without GeForce VRAM junction temps, NVLink peer links, or per-process GPU attribution.
- A separate `sudo` `/dev/mem` or BAR0 MMIO reader works for GDDR6X junction checks and soak scripts, not for a monitor you want to leave open over SSH without root.

RigTop checks NVML's standard memory temperature field first. When that comes back empty on a consumer card, it falls back to the read-only primary memory and hotspot thermal channels in NVIDIA's user-mode `libnvidia-api.so.1` library (see [Sensor & Privacy Notes](#sensor--privacy-notes)).

---

## Requirements

- Linux with NVIDIA (`libnvidia-ml.so.1`; optional `libnvidia-api.so.1` for GeForce VRAM junction and hotspot temperatures), AMD (`amdgpu`/`radeon` DRM `sysfs`/`hwmon`/`fdinfo`), or Intel (`xe`/`i915` DRM `sysfs`/`hwmon`/`fdinfo`) GPUs, including mixed-vendor hosts
- AMD (`k10temp`/`zenpower`) or Intel (`coretemp`) CPUs
- Python 3.10+ (standard library `curses`, `ctypes`, `threading`; config file loading uses `tomllib` on Python 3.11+)
- `psutil` (the only non-stdlib Python dependency)
- A UTF-8 terminal font with Unicode box-drawing and Braille glyphs (such as Cascadia Mono or JetBrains Mono), or pass `--ascii` for plain ASCII output

---

## Quick Start

### Ubuntu / Debian (`apt` with automatic updates)

Add the signed APT repository once and install `rigtop`:

```bash
curl -fsSL https://theinfamousjrod.github.io/rigtop/rigtop.gpg | sudo tee /usr/share/keyrings/rigtop.gpg >/dev/null
echo "deb [signed-by=/usr/share/keyrings/rigtop.gpg] https://theinfamousjrod.github.io/rigtop stable main" | sudo tee /etc/apt/sources.list.d/rigtop.list >/dev/null
sudo apt update && sudo apt install rigtop
```

Future releases update automatically whenever you run `sudo apt update && sudo apt upgrade`.

### From Source (Any Linux Distro)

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

To update a source install later, run `git pull` inside the cloned directory.

Run directly over SSH:

```bash
ssh -t user@host rigtop
```

### CLI Options

```text
rigtop --layout auto          # auto, stack, table, grid3, grid2
rigtop --only gpus            # show only named sections (ram,gpus,cpu,summary,storage,gpu_procs)
rigtop --hide ram,cpu         # hide specific sections (layout reflows automatically)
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

### Vertical Monitor Layout (`108x105`)

On tall terminals (or single-GPU hosts), `auto` switches to 7-row rounded cards with `GPU`, `VRAM`, and `PWR` as the only lanes on the left, rendered with full-height `█▌` block bars separated by a blank row and matching block bars under `CORE` and `VRAM`. `UUID` sits in the top border, and the middle pane stays tightened to `23` columns (bold `Core Clock` and `Memory Clock` on separate lines, `Fan` with `0 rpm` preserved, `RX/TX` with consistent `M/s` or `GB/s` units, and `MC` paired with `Enc/Dec`) so the bars take the extra horizontal width. Below the CPU grid, the left column stacks `RIG AVERAGES & OUTLIERS` (the 8 core fleet metrics) over `STORAGE & NETWORK` (aggregate physical disk space, fullest mount, `NVMe max` temp, physical disk read/write throughput with session peaks, active physical NIC RX/TX, negotiated link speed and RX saturation %, TX peak, and NIC error/drop counters), paired beside a persistent `GPU PROCESSES` box that stretches flush to the footer.

![RigTop tall vertical monitor layout (simulated load, 108x105)](assets/rigtop-portrait.png)

### Customizable Panels Menu (`v`)

Press `v` to open the centered `RIGTOP PANELS` checklist and toggle any of the 6 sections (`System RAM, Swap & DIMMs`, `GPUs`, `CPU & Threads`, `Rig Averages & Outliers`, `Storage & Network`, `GPU Processes`) on or off live with `1`-`6` or `Space`. Press `a` (or `0`) to restore all panels, `Shift+S` to save your defaults to `~/.config/rigtop/config.toml`, or launch directly with `--only` / `--hide` (for example `rigtop --only gpus`). The layout reflows automatically whenever panels are hidden: hiding RAM/CPU gives GPU cards more vertical height (`--only gpus` expands 9 GPUs on a `115x40` terminal from 2-row to 3-row bands), and hiding `GPU Processes` places `RIG AVERAGES & OUTLIERS` and `STORAGE & NETWORK` side by side.

![RigTop panels toggle menu (simulated load, 115x40)](assets/rigtop-panels.png)

### Per-GPU History Chart Grid (`h` / `m`)

Per-GPU sparklines stay off by default so idle cards do not fill the screen with flat dotted lines. Press `h` to open a responsive 3x3 (or 2x2 / 1-column) `GPU HISTORY` chart grid with 12-32 vertical Braille levels, Y-axis ticks, midpoint and warning guide lines, `lo / avg / hi` stats, and window span. Press `m` (or `H`) to cycle through 9 metrics (`Load`, `VRAM`, `MC%`, `VRAM°`, `Core°`, `Power`, `Core MHz`, `Mem MHz`, and `Fan`). Cards without a sensor (such as the RTX 3060 on `VRAM°`) show `no sensor`. On shorter windows, scroll the grid with `Up`/`Down` or the mouse wheel.

![RigTop per-GPU history chart grid (simulated load, 112x83)](assets/rigtop-charts.png)

### Wide Terminal (`150x52`)

As the terminal gets taller, `auto` expands each GPU from 1 row up to 2, 3, 4, or 7 rows per card. At `>= 150` columns, each CPU thread cell shows utilization and GHz side by side, and `Fan` RPM (including `0rpm`) is shown whenever it fits the card ID column.

![RigTop wide 3-row-per-GPU layout (simulated load, 150x52)](assets/rigtop-wide.png)

### Expanded GPU Process Dock (`g` / `Shift+G`)

Press `g` (or `Shift+G`) to open or expand the full-width, `nvidia-smi`-style GPU process dock at the bottom while keeping all GPU rows and the 8-metric outlier strip on screen. RigTop reads `/proc/<pid>/cmdline` instead of the 15-character `/proc/<pid>/stat` process name, so workers like `VLLM::Worker_TP0_EP0` and `llama-server (Qwen3.5-9B)` stay distinguishable, and flags secret-bearing arguments with `[redacted]`. Low-VRAM idle NVLink/P2P partner mappings (such as 256 MB peer contexts from tensor-parallel `vLLM`) are sorted below primary allocations, dimmed, and tagged `[peer]`.

![RigTop with GPU process dock open (simulated load, 115x40)](assets/rigtop-gpu-procs.png)

---

## Key Features

- **One GPU per row by default (`l` cycles layouts):** `auto` keeps every GPU on its own full-width row with a status-colored vertical left stripe (`┃`), scaling card height (`1`, `2`, `3`, `4`, or `7` rows) and column width smoothly down to `60x12`. On tall terminals and in `Expanded` mode, 7-row rounded cards use spaced full-height `█▌` block bars strictly for `GPU`, `VRAM`, and `PWR`, move `UUID` into the top border, tighten the middle telemetry pane to `23` columns (bold `Core Clock` and `Memory Clock` lines, `Fan` keeping `0 rpm`, `RX/TX`, and `MC` + `Enc/Dec`), and avoid duplicate `NVLink` text. Press `l` to cycle through `Auto (Rows)`, `Expanded`, `Compact` (table), `3x3 Grid`, and `2-Col Cards` (with a `RIG TOTALS` card in the spare slot on odd GPU counts).
- **Prominent Core and VRAM temperatures:** Dedicated right-hand thermal zone on every GPU row with tinted, high-contrast `CORE` and `VRAM` pills, matching Core and VRAM bars (block bars in 7-row cards), hotspot (`H` / `Hot`), and session peak (`p` / `Peak`).
- **NVLink peer pairing:** Calls `nvmlDeviceGetNvLinkRemotePciInfo_v2` at startup and matches each active link to its peer GPU index (`NV4↔5`, `NV4↔6`, etc., `NV4-5` in `--ascii` mode, `NVx↔SW` for NVSwitch). Focusing any GPU highlights its partner badge and border/stripe in cyan.
- **NVML throttle badges & power coloring:** Reads `nvmlDeviceGetCurrentClocksEventReasons` (with fallback to `nvmlDeviceGetCurrentClocksThrottleReasons`) and displays `PWR`, `THM`, `HWS`, `HWT`, or `HWP` badges when a GPU is actively throttled, ignoring idle, application-clock, and display bits. GPU power bars and readouts turn amber at `94-100%` of cap and red only when strictly above `100%`.
- **System RAM, ECC, and DIMMs:** Fixed-height 3-box header (never jumps when opening processes) with centered `■` legend swatches separated cleanly from the 3-segment stacked bar (`Used` / `Cache & reclaimable` / `Free`), consistent `GB` formatting with a single space (`1024^3` binary base across RAM, swap, and VRAM), world-readable EDAC `ECC CE/UE` badge (`/sys/devices/system/edac/mc/mc*`), dedicated `SWAP` gauge, and `jc42` / `spd5118` DIMM temperature display supporting 0 to 8+ sensors. Retries transient SMBus reads once (`15 ms`) and holds the previous value for up to 2 ticks with a `~` marker during BMC bus contention.
- **CPU telemetry:** Single `/proc/stat` snapshot per interval via `psutil.cpu_times(percpu=True)` giving per-thread load, aggregate `usr` / `sys` / `iow` breakdown, average/peak GHz, `1m / 5m / 15m` load averages, uptime, and `k10temp` / `zenpower` / `coretemp` primary plus hottest CCD temperature (for example, showing `Tccd5` whenever a die is hotter than `Tctl`).
- **Multi-vendor GPU & CPU support:** NVIDIA GPUs use `ctypes` NVML plus optional rootless `libnvidia-api.so.1` for GeForce VRAM junction and hotspot temps. AMD (`amdgpu`/`radeon`) and Intel (`xe`/`i915`) GPUs are discovered automatically via rootless Linux DRM `sysfs`, `hwmon`, and `/proc/<pid>/fdinfo` (including AMD `edge`/`junction`/`mem` sensors, Intel `energy1_input` microjoule wattage, and mixed-vendor rigs). CPUs support both AMD (`k10temp`/`zenpower` Tctl + hottest CCD) and Intel (`coretemp` package + hottest core, formatted compactly as `C3`).
- **Storage & Network panel:** Aggregates physical whole-disk read/write throughput from `/proc/diskstats` (filtering out partitions, loop, ram, dm, and zram devices) with session peaks, deduplicated physical mount space (`Disk used`/`free` and `Fullest` mount %), hottest `hwmon` `nvme` drive temperature (`NVMe max`), and active physical NIC RX/TX rates, negotiated link speed (`NIC link 10G up`), RX link saturation % (amber at `>= 80%`, red at `>= 95%`), TX session peak, and error/drop counters.
- **Rig averages, outliers & persistent GPU processes:** Keeps `RIG AVERAGES & OUTLIERS` focused on 8 core fleet metrics (`GPU avg`, `VRAM used`, `CPU load`, `RAM used`, `Core max #GPU`, `VRAM max #GPU`, `CPU temp`, and `Power / cap`). On compact windows it folds into a 4x2 strip; on taller `>= 96`-column windows it stacks cleanly above `STORAGE & NETWORK` beside a full-height `GPU PROCESSES` box.
- **Customizable Panels menu (`v`, `--only`, `--hide`):** Toggle any of the 6 dashboard sections live via the `v` checklist modal (`1`-`6`, `Space`, `a` show all, `Shift+S` save) or at launch via `--only` / `--hide`. Remaining panels automatically expand into reclaimed space.
- **On-demand per-GPU history chart grid (`h` / `m`):** Off by default. Toggling `h` opens a responsive square-ish chart grid across all GPUs with Y-axis ticks, warning guides (`84°` VRAM, `70°` core, `90%` VRAM, `95%` power), 12-32 vertical Braille levels, `lo / avg / hi` stats, raw live `W` / `MHz` values, and 9 metrics (`Load`, `VRAM`, `MC%`, `VRAM°`, `Core°`, `Power`, `Core MHz`, `Mem MHz`, `Fan`).
- **Non-blocking UI & lazy `/proc` scanning:** A daemon thread handles concurrent NVML/NvAPI/host polling so scrolling, filtering, and resizing stay responsive with no sampling stall. Only active GPU PIDs are read from `/proc` while on the main dashboard; full `/proc` scans run only when the full process table (`p`) is open. Per-process utilization tracks NVML's own microsecond timestamp so idle GPU processes report `0%` instead of blanks or dashes, reserving dashes strictly for NVML query failures.

---

## Controls

Press `?` inside RigTop for a centered help modal listing every binding.

| Key | Action |
| --- | --- |
| `l` | Cycle GPU layout (`Auto`, `Expanded`, `Compact`, `3x3 Grid`, `2-Col`) |
| `v` | Open Panels visibility checklist (`1`-`6` / `Space` toggle, `a` show all, `S` save) |
| `h` | Toggle scrollable per-GPU history chart grid (off by default) |
| `m` / `H` | Cycle history chart metric (`Load`, `VRAM`, `MC%`, `VRAM°`, `Core°`, `Power`, `Core MHz`, `Mem MHz`, `Fan`) |
| `g` / `G` (`Shift+G`) | Toggle or expand bottom GPU process dock (`g` sorts by GPU/card inside `p`) |
| `p` or `Tab` | Toggle full system process table |
| `Left` / `Right` | Focus previous / next GPU (highlights card, chart tile, and NVLink partner) |
| `0`-`9` | Quick-focus GPU by index (press again to return to all) |
| Mouse click / wheel | Click any GPU row, card, or chart tile to focus; scroll active list, chart grid, persistent GPU processes box, or GPU rows |
| `i` | Toggle extended GPU detail (`RX/TX`, `Enc/Dec`, PCI bus, UUID, sensor source) |
| `t` | Toggle GHz readout inside narrow CPU thread cells |
| `e` / `f` | Hide or show `[peer]` rows / filter GPU processes to focused GPU |
| `Space` | Pause or resume live telemetry updates |
| `R` (`Shift+R`) | Reset session peak VRAM temperature, GPU power, and Storage/Network I/O peaks |
| `S` (`Shift+S`) | Save current preferences (including hidden panels, chart toggle, and metric) to `~/.config/rigtop/config.toml` |
| `a` `c` `m` `v` `g` `P` | Sort process table (Auto, CPU, RAM, VRAM, GPU/card, PID ascending) |
| `r` | Reverse active process sort direction |
| `x` | Toggle full redacted `/proc/<pid>/cmdline` in process views |
| `/` | Filter processes by name, command line, user, or PID |
| `Up`/`Dn`, `PgUp`/`PgDn`, `Home`/`End` | Scroll active list, chart grid, persistent GPU processes box (when all GPUs fit), or overflowing GPU rows |
| `Esc` | Step back one layer (edit -> panels -> help -> processes -> dock -> charts -> focus) |
| `q` | Quit |

---

## Thermal Color Thresholds

| Sensor | Mint (cool) | Gold | Amber | Orange | Red (critical) |
| --- | --- | --- | --- | --- | --- |
| VRAM junction | `< 55°C` | `55-71°C` | `72-83°C` | `84-91°C` | `>= 92°C` |
| GPU core / CPU | `< 55°C` | `55-69°C` | - | `70-81°C` | `>= 82°C` |
| GPU hotspot | `< 65°C` | `65-79°C` | - | `80-91°C` | `>= 92°C` |
| DIMM | `< 45°C` | `45-54°C` | - | `55-64°C` | `>= 65°C` |
| NVMe | `< 50°C` | `50-61°C` | `62-69°C` | `70-74°C` | `>= 75°C` |

---

## Project Structure

| File | Responsibility |
| --- | --- |
| `rigtop` | CLI entrypoint, `curses` palette, mouse/key handling, flicker-free rendering, and background sampler thread |
| `gpu.py` | Read-only `ctypes` NVML collector (concurrent per-GPU polling, throttle flags, NVLink peer PCI mapping, process utilization) |
| `gpu_drm.py` | Rootless Linux DRM `sysfs`/`hwmon`/`fdinfo` collector for AMD (`amdgpu`/`radeon`) and Intel (`xe`/`i915`) GPUs |
| `thermals.py` | Optional read-only `libnvidia-api.so.1` primary memory and hotspot thermal channel reader |
| `host.py` | Linux CPU (`cpu_times` single-read breakdown), AMD/Intel temps, RAM/swap, EDAC ECC, `jc42`/`spd5118` retry/stale cache, physical disk/NVMe/NIC telemetry, and redacted `/proc` scanner |
| `widgets.py` | Pure rendering primitives (Unicode/ASCII glyph sets, centerline and `block_meter` bars, legend swatches, stacked bars, Bresenham Braille traces, boxes with optional bottom labels, thermal tones) |
| `state.py` | View state, panel visibility set (`--only`/`--hide`), 300-sample ring buffers, session & I/O peaks, transient toasts, and TOML config persistence |
| `gpu_view.py` | GPU renderers (1-GPU-per-row auto-scaling bands, 7-row boxed cards, compact table, optional `grid3`/`grid2`, thermal pill block, scrollable per-GPU history chart grid) |
| `layout.py` | Top-level responsive frame composer (banner, RAM/swap/DIMM band, CPU grid, Core-8 summary box, Storage & Network box, persistent and expanded GPU process docks, process table, Panels and help modals) |
| `tests/test_rigtop.py` | 29 unit tests covering `cmdline` redaction, peer tagging, NVML & AMD/Intel DRM collectors, disk/NIC aggregation, Panels menu & reflow, `GB` formatting, `> 100%` power threshold, NVLink labels, chart grid, config round-trip, and a 3,900+ frame resize matrix |
| `packaging/build-deb.sh` | Reproducible `Architecture: all` Debian package builder (`dpkg-deb`) used by `.github/workflows/release-apt.yml` to publish `.deb` releases and the signed GitHub Pages APT repo |

---

## Sensor & Privacy Notes

- **NvAPI VRAM temperatures:** Standard NVML (`NVML_FI_DEV_MEMORY_TEMP`) is queried first. On consumer GeForce cards where NVML returns no reading, `thermals.py` calls undocumented, read-only `nvapi_QueryInterface` thermal channel IDs in `libnvidia-api.so.1` (matching community implementations such as [LACT](https://github.com/ilya-zlobintsev/LACT/blob/master/lact-daemon/src/server/gpu_controller/nvidia/nvapi.rs) and [Oryn](https://github.com/rusty725/oryn/blob/main/src/nvapi.rs)). Checked against GA102 BAR0 `0x0000E2A8` junction reads on RTX 3090 under load (exact degree match on driver 595.112.07), and tested on RTX 5060 Ti for memory temperature readings. Cards without an exposed memory temperature sensor (such as GDDR6 RTX 3060) leave VRAM temperature blank rather than substituting core temperature. Ambiguous multi-domain PCI bus matches are dropped, and `--nvml-only` disables `libnvidia-api.so.1` completely.
- **AMD & Intel GPU support (community testing welcome):** `gpu_drm.py` reads standard Linux DRM `sysfs`, `hwmon`, and `/proc/<pid>/fdinfo` interfaces for `amdgpu`, `radeon`, `xe`, and `i915`, and is covered by synthetic fixture tests in `tests/test_rigtop.py`. Because my own multi-GPU boxes are NVIDIA-based, real-hardware validation on AMD (RDNA / CDNA) and Intel (Arc / Battlemage) Linux rigs is welcome via issues or PRs.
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
