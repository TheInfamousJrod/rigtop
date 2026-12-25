# RigTop

The rootless SSH cockpit for multi-GPU local-AI and compute servers. It puts `nvtop`-style per-GPU telemetry (including rootless GeForce GDDR6X/GDDR7 VRAM junction temperatures and NVLink peer pairing) alongside CPU threads, system RAM, SWAP, EDAC ECC, DIMM sensors, Storage & Network saturation, and readable `vLLM` / `llama-server` process attribution in one screen, with no root daemon and nothing left running after you quit.

![RigTop default 1-GPU-per-row view (simulated 9-GPU load, 115x40)](assets/rigtop-default.png)

*Simulated 9-GPU workload at `115x40` showing `GPU 0` focused (bright cyan stripe, `100%` power amber), its NVLink partner `GPU 5` (distinct teal accent + bright `NV4↔0` badge, `101%` power red), severity-ordered `THM`/`PCAP` throttle badges, `!VRAM` critical pill markers for non-color readability, aligned `Used`/`Reclaim`/`Free` system RAM swatches, consistent `GB` formatting, ECC `CE/UE` counters, and right-pinned `? help  q quit`.*

---

## RigTop vs. Existing Monitors

| Tool | GeForce VRAM Junction (Rootless) | NVLink Peer Highlight & `[peer]` Dimming | Host RAM / ECC / DIMMs / Storage / NIC | AMD / Intel DRM | Machine Output |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **RigTop** | **Yes** (`libnvidia-api.so.1`) | **Yes** | **Yes** (single SSH screen) | Experimental (`sysfs`/`hwmon`/`fdinfo`) | `--once`, `--json`, `--jsonl`, `--diagnose` |
| `nvtop` | No (NVML only) | No | No | Mature | No |
| `btop` | No | No | CPU/RAM/Disk/Net (no ECC/DIMM) | Basic | No |
| `nvitop` | No (NVML only) | No | Minimal | No | Python API |
| `gpustat` | No (NVML only) | No | No | No | `--json` |
| `amdgpu_top` | N/A | N/A | No | Deepest AMD counters | JSON / GUI / TUI |
| `intel_gpu_top` | N/A | N/A | No | Deepest Intel PMU (`CAP_PERFMON`) | JSON / TUI |

---

## Quick Start

### Ubuntu / Debian (`apt` with automatic updates)

Add the signed APT repository once and install `rigtop`:

```bash
curl -fsSL https://theinfamousjrod.github.io/rigtop/rigtop.gpg | sudo tee /usr/share/keyrings/rigtop.gpg >/dev/null
echo "deb [signed-by=/usr/share/keyrings/rigtop.gpg] https://theinfamousjrod.github.io/rigtop stable main" | sudo tee /etc/apt/sources.list.d/rigtop.list >/dev/null
sudo apt update && sudo apt install rigtop
```

- **GPG key fingerprint:** `D274F26361514998E906A7CD56889BF96F0C7426`
- Update RigTop cleanly (without touching system kernels or custom GPU drivers) via `sudo apt update && sudo apt install --only-upgrade rigtop`.
- **Uninstall:** `sudo apt remove rigtop && sudo rm -f /etc/apt/sources.list.d/rigtop.list /usr/share/keyrings/rigtop.gpg`

### Universal Python (`uvx` / `pipx` / `pip`)

*(Once published to PyPI, or directly from Git today)*

```bash
# Zero-install run from Git:
uvx --from git+https://github.com/TheInfamousJrod/rigtop rigtop

# Or install into an isolated environment:
pipx install git+https://github.com/TheInfamousJrod/rigtop
```

### Nix / NixOS

```bash
nix run github:TheInfamousJrod/rigtop
```

### Arch Linux (PKGBUILD included)

A ready-to-build `PKGBUILD` lives at [packaging/aur/PKGBUILD](packaging/aur/PKGBUILD) (`depends=('python>=3.10' 'python-psutil')`).

### From Source (Any Linux Distro)

```bash
sudo apt install python3-psutil   # or: dnf install python3-psutil / pacman -S python-psutil / pip install psutil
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

Update a source install anytime with `git pull` inside the cloned directory.

Run directly over SSH:

```bash
ssh -t user@host rigtop
```

---

## Requirements

- Linux with NVIDIA (`libnvidia-ml.so.1`; optional `libnvidia-api.so.1` for GeForce VRAM junction and hotspot temperatures), AMD (`amdgpu`/`radeon` DRM `sysfs`/`hwmon`/`fdinfo`), or Intel (`xe`/`i915` DRM `sysfs`/`hwmon`/`fdinfo`) GPUs, including mixed-vendor hosts
- AMD (`k10temp`/`zenpower`), Intel (`coretemp`), or ARM64 (`devicetree`/DMI) CPUs
- Python 3.10+ (includes a built-in flat-TOML fallback parser on Python 3.10 so `Shift+S` configs persist on Ubuntu 22.04 LTS)
- `psutil` (`python3-psutil`, the only non-stdlib dependency)
- UTF-8 terminal font (or `--ascii` / automatic `LC_ALL=C` ASCII fallback)

---

## CLI Options

```text
rigtop --version                        # print version and exit
rigtop --layout auto                    # auto, stack, table, grid3, grid2
rigtop --theme dark                     # dark (default), transparent, light, cvd
rigtop --transparent                    # inherit terminal background (alias for --theme transparent)
rigtop --only gpus                      # show only named sections (ram,gpus,cpu,summary,storage,gpu_procs)
rigtop --hide ram,cpu                   # hide specific sections (layout reflows automatically)
rigtop --gpu-processes                  # start with the bottom GPU process dock open
rigtop --processes                      # start with the full system process table
rigtop --hide-peers                     # hide dimmed NVLink/P2P partner-GPU rows
rigtop --no-igpu                        # hide integrated AMD/Intel GPUs
rigtop --no-mouse                       # disable mouse capture so SSH drag-select works normally
rigtop --no-config                      # ignore ~/.config/rigtop/config.toml
rigtop --config /path/to/config.toml    # load/save a custom config file
rigtop --ascii                          # plain ASCII glyphs (no Braille or Unicode box chars)
rigtop --no-color                       # disable colors (also honors NO_COLOR)
rigtop --nvml-only                      # skip optional NvAPI memory/hotspot thermal channels
rigtop --interval 2                     # refresh cadence in seconds (0.5 to 30, default 1.0)
rigtop --once --width 115 --height 40   # print a single plain-text snapshot (primed deltas, no footer)
rigtop --json                           # print a single sanitized JSON snapshot (omits GPU UUIDs)
rigtop --jsonl --count 60 --interval 1  # stream newline-delimited JSON snapshots for soak logging
rigtop --diagnose                       # print sanitized driver/sensor/DRM diagnostic JSON
rigtop --check-update                   # opt-in check against GitHub Releases (never phones home automatically)
```

---

## More Views

### Vertical Monitor Layout (`108x105`)

On tall terminals (or single-GPU hosts), `auto` switches to 7-row rounded cards with calm `─` empty tracks behind full-height `█▌` block bars, `UUID` in the top border, muted static clock labels with bright live MHz values, `HS` (hotspot) and `pk` (session peak VRAM) labels, and `RIG AVERAGES & OUTLIERS` stacked over `STORAGE & NETWORK` beside a full-height `GPU PROCESSES` dock. `Err/Drp` compacts large cumulative counters (`0/155K`) and lights amber only when drops increase during the active session.

![RigTop tall vertical monitor layout (simulated load, 108x105)](assets/rigtop-portrait.png)

### Per-GPU History Chart Grid (`h` / `m`)

Press `h` to open the responsive Braille chart grid and `m` (or `H`) to cycle through 9 metrics (`Load`, `VRAM`, `MC%`, `VRAM°`, `Core°`, `Power`, `Core MHz`, `Mem MHz`, `Fan`) shown in a compact active-metric header strip. All columns share the exact same time window, `Power` and clock charts plot raw `W` and `MHz`, and cards without a sensor (such as the RTX 3060 on `VRAM°`) display `no sensor`.

![RigTop per-GPU VRAM temperature history chart grid (simulated load, 112x83)](assets/rigtop-charts.png)

### Customizable Panels Menu (`v`)

Press `v` to open the centered `RIGTOP PANELS` checklist with a 1-cell margin separating it from the background. Toggle any of the 6 sections live with `1`-`6` or `Space`, restore all with `a`, or save defaults with `Shift+S`. Sections that do not fit the current terminal height are marked `(tight)`.

![RigTop panels toggle menu (simulated load, 115x40)](assets/rigtop-panels.png)

### Wide Terminal (`150x52`)

At wide widths, `auto` uses 3-row bands with inline `PWR` bars, `PCIe` degradation warnings (`!` when narrower/slower than max under load), `RX/TX`, `E/D`, and side-by-side CPU thread utilization and GHz.

![RigTop wide 3-row-per-GPU layout (simulated load, 150x52)](assets/rigtop-wide.png)

### Expanded GPU Process Dock (`g` / `Shift+G`)

Opening `g` collapses inter-GPU gaps automatically on tight terminals so far more worker rows fit on screen, using consistent `GB`/`MB` VRAM units, `[peer]` dimming sorted below primary allocations, and parent-process (`PPid`) model/port inheritance for `VLLM::Worker_TP*` subprocesses.

![RigTop with GPU process dock open (simulated load, 115x40)](assets/rigtop-gpu-procs.png)

---

## Key Features

- **Rootless GeForce VRAM junction & hotspot monitoring:** Queries NVML field `82` (`NVML_FI_DEV_MEMORY_TEMP`) first and falls back to read-only `libnvidia-api.so.1` thermal channels (with `(bus, slot)` matching via `NvAPI_GPU_GetBusSlotId` for Proxmox/KVM PCIe-passthrough VMs and NixOS `/run/opengl-driver/lib` fallback).
- **Severity-ordered throttle badges & power coloring:** Displays up to 2 active flags ordered `HWT`, `HWP`, `THM`, `HWS`, `PCAP` (plus `ERR` if a GPU drops off the bus) so critical thermal slowdown is never masked by routine power capping. Power bars turn amber at `94-100%` and red strictly above `100%` (customizable via `vram_fill_warn`, `vram_fill_crit`, `pwr_warn`, and `pwr_crit` in `[thresholds]`).
- **Multi-vendor GPU & CPU support:** Rootless Linux DRM `sysfs`/`hwmon`/`fdinfo` collector for AMD (`amdgpu`/`radeon`, with `pcie_bw` removed from the hot poll loop) and Intel (`xe`/`i915`, parsing upstream `drm-cycles-*` / `drm-total-cycles-*` and `gtidle`/`rc6` residency fallback), with `/dev/dri/` symlink pre-filtering to avoid full-OS `fdinfo` storms and `incomplete` warnings on `PermissionError`. Supports AMD (`k10temp`/`zenpower`), Intel (`coretemp`), and ARM64 CPUs, plus `>32`-thread EPYC/Threadripper grids without overflowing bottom panels.
- **System RAM, SWAP, ECC, & DIMMs:** Three legend swatches aligned strictly with the 3-segment RAM bar (`Used`, `Reclaim`, `Free`), unconditional `SWAP` amber (`>= 70%`) / red (`>= 90%`) alerting plus banner `SWAP` pill, EDAC `ECC CE/UE`, and `jc42`/`spd5118` DIMM readings with SMBus retry and `~` stale markers.
- **Storage & Network panel:** Sysfs-based physical disk and NIC discovery (avoiding bridge/bond/VLAN double-counting and NVMe multipath duplication), ZFS pool capacity support, `NVMe max` temp, primed Disk/Net transfer rates (`KB/s`, `MB/s`, `GB/s`) + session peaks, negotiated link speed and RX saturation %, and compact delta-toned `Err/Drp` (errors light red immediately; drops light amber on bursts `>= 10/s`).
- **ML-aware process labeling & hardened redaction:** Extracts `--served-model-name` / `-m` / `serve <model>` / `--port` (including `python -m uvicorn :port`), inherits parent launcher hints for `VLLM::Worker_TP*` and single-GPU `VLLM::EngineCore` subprocesses, shows `e: peers` in the GPU dock header when peer rows are present, reads `Uid:` from `/proc/<pid>/status`, and redacts `--*-api-key(s)`, `--*-token`, URL credentials, `Authorization: Bearer`, `hf_*`, and `sk-*` tokens.
- **Themes & accessibility:** `--theme dark` (explicit dark canvas safe on light SSH terminals), `--theme transparent`, `--theme light`, `--theme cvd` (Okabe-Ito-inspired ramp), `--theme solid` (fixed green/blue/purple solid block bars for `GPU`/`VRAM`/`PWR` with no conditional bar coloring), and `--theme nvtop` (matching fixed label colors with vertical green `|` bars and no conditional bar coloring), plus `!` markers on critical thermal pills and automatic `LC_ALL=C` ASCII fallback.
- **Reproducible demo tape:** See [assets/demo.tape](assets/demo.tape) for a ready-to-render Charm `vhs` hero recording script.

---

## Controls

Press `?` inside RigTop for the full keybinding modal.

| Key | Action |
| --- | --- |
| `l` | Cycle GPU layout (`Auto`, `Expanded`, `Compact`, `3x3 Grid`, `2-Col`) |
| `v` | Open Panels visibility checklist (`Up/Dn`, `1`-`6`/`Space`, `a` all, `Shift+S` save) |
| `h` / `m` (`H`) | Toggle per-GPU history chart grid / cycle metric (`Load`, `VRAM`, `MC%`, `VRAM°`, `Core°`, `Power`, `Core MHz`, `Mem MHz`, `Fan`) |
| `g` / `G` | Toggle or expand bottom GPU process dock (`g` sorts by GPU/card inside `p`) |
| `p` or `Tab` | Toggle full `SYS processes` table |
| `t` | Cycle color theme (`dark`, `transparent`, `light`, `cvd`, `solid`, `nvtop`) |
| `u` | Check GitHub Releases for updates (opt-in, non-blocking) |
| `Left` / `Right` / `0`-`9` | Focus GPU and cross-highlight NVLink partner (`Esc` or repeat key clears) |
| `i` | Toggle compact-mode detail (`RX/TX`, `E/D`, PCI bus, UUID, `Src`, replay/DBE counts) |
| `T` / `e` / `f` | Toggle GHz in narrow CPU cells (`Shift+T`) / hide `[peer]` rows / filter dock to focused GPU |
| `Space` / `R` / `S` | Pause updates / reset session & I/O peaks / save config atomically to `~/.config/rigtop/config.toml` |
| `a` `c` `m` `v` `g` `P` `r` `x` `/` | Sort, reverse, toggle redacted cmdline, and filter in process views |
| `Esc` / `q` | Step back one layer / quit |

---

## Hardware Support Matrix

| Hardware / Platform | Status | Notes |
| :--- | :--- | :--- |
| NVIDIA RTX 3090 (NVLink4), RTX 3060, RTX 5060 Ti | Verified on real hardware | Full NVML + NvAPI junction/hotspot temps (`3060` leaves `VRAM` blank cleanly) |
| AMD Threadripper PRO 3955WX, `jc42` DIMMs, EDAC ECC | Verified on real hardware | Partial SMBus visibility supported via `expected_dimms` in `config.toml` |
| AMD RDNA2/3/4 & CDNA (`amdgpu`/`radeon`) | Needs hardware validation | Tested on synthetic fixtures; please file a [Hardware Report](.github/ISSUE_TEMPLATE/hardware-report.yml) with `rigtop --diagnose` |
| Intel Arc A/B (`xe`/`i915`) & iGPUs | Needs hardware validation | Parses `drm-cycles-*` + `gtidle`/`rc6` fallback; hardware reports welcome |
| NVIDIA H100/A100/L40S headless & CUDA containers | Needs hardware validation | Uses NVML field `82` directly; `--nvml-only` and non-blocking banner fallback included |
| Dual-socket EPYC/Xeon (`>32` threads) & ARM64 | Needs hardware validation | Layout caps thread rows safely; ARM64 CPU model falls back to devicetree/platform |

---

## Troubleshooting

- **Blank `VRAM` badge on a card:** That GPU does not expose a memory junction sensor (for example, GDDR6 RTX 3060). RigTop leaves it blank instead of substituting core temp.
- **`NVML` badge in banner (no NvAPI):** `libnvidia-api.so.1` is absent (common in headless server packages or minimal CUDA containers). Install the full driver's NvAPI library if you want GeForce junction temps; fleet telemetry stays intact.
- **`[unavailable]` GPU processes inside Docker:** NVML returns host-namespace PIDs. Run the container with `--pid=host`.
- **Non-root `incomplete` warning on AMD/Intel:** Linux restricts `/proc/<pid>/fdinfo/*` to the process owner (`0400`). Run as the workload owner or root to inspect cross-user DRM per-process stats.
- **Light terminal colors:** Pass `--theme light`, or `--transparent` to inherit your terminal background.
- **Updates:** RigTop never phones home on startup. Use `sudo apt update && sudo apt install --only-upgrade rigtop` (APT installs, safe on custom-kernel rigs), press `u` inside the TUI, or run `rigtop --check-update` manually when you want to check GitHub Releases.

---

## Project Structure

| File | Responsibility |
| :--- | :--- |
| `src/rigtop/cli.py` | CLI flags (`--once`, `--json`, `--jsonl`, `--diagnose`, `--theme`, `--check-update`), palettes, dirty-flag `curses` loop, `Sampler` |
| `src/rigtop/gpu.py` | Read-only `ctypes` NVML collector (severity-ordered throttle decode, multi-fan RPM, v1/v2 fallbacks, replay/ECC reads, NVLink mapping) |
| `src/rigtop/gpu_drm.py` | Rootless Linux DRM `sysfs`/`hwmon`/`fdinfo` collector for AMD and Intel GPUs |
| `src/rigtop/thermals.py` | Optional read-only `libnvidia-api.so.1` channel reader with `(bus, slot)` matching |
| `src/rigtop/host.py` | CPU, AMD/Intel/ARM64 temps, RAM/swap, EDAC ECC, DIMMs, sysfs disk/NIC discovery, ZFS, `PPid` worker hints, hardened secret redaction |
| `src/rigtop/widgets.py` | Pure rendering primitives (`wcwidth`-aware `fit`, half-up rounding, `compact_int`, calm `block_meter`, Braille traces, modal margins) |
| `src/rigtop/state.py` | View state, Python 3.10 TOML fallback, atomic config saves, `[thresholds]`, raw-unit history buffers, peaks |
| `src/rigtop/gpu_view.py` | GPU renderers (auto-scaling bands, 7-row cards, table, `grid3`/`grid2`, headroom thermal pills, uniform-span raw chart grid) |
| `src/rigtop/layout.py` | Responsive frame composer (banner, RAM/SWAP/DIMM band, `>32T` CPU grid, Core-8 summary, Storage & Network, docks, modals) |
| `rigtop` / `thermals.py` | Root backward-compatibility launcher and `MemoryChannels` re-export shim |
| `pyproject.toml` / `flake.nix` | Standard Python package metadata (`uvx`/`pipx`/`pip`) and Nix flake |
| `packaging/` | Reproducible `.deb` builder (`build-deb.sh`), man page (`rigtop.1`), and Arch `PKGBUILD` |
| `tests/test_rigtop.py` | 35 unit tests including a 3,984-frame resize matrix, Python 3.10 TOML, `xe` cycles, redaction negatives, and `>32T` CPU checks |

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
