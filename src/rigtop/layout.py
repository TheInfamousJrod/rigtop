"""Top-level responsive dashboard frame composer."""

from math import ceil
import time

from .gpu_view import render_gpu_history_grid, render_gpu_section
from .host import combined_processes
from .state import GRAPHS, LAYOUT_LABELS, SECTIONS, SORT
from .widgets import (
    GIB,
    MIB,
    UNICODE,
    box,
    box_bottom,
    box_top,
    bps_str,
    cap_str,
    clip_text,
    compact_int,
    fit,
    gib,
    hbox,
    meter,
    number,
    overlay_centered,
    plain,
    pressure_tone,
    row,
    size,
    span_ids,
    split_widths,
    stacked_bar,
    temp_tone,
    text_width,
    threshold,
    uptime_str,
)


def short_cpu_name(model):
    text = model or "CPU"
    for prefix in ("AMD Ryzen ", "AMD ", "Intel "):
        text = text.removeprefix(prefix)
    text = text.replace(" Processor", "").replace("(R)", "").replace("(TM)", "")
    return " ".join(text.split())


def _dimm_labels(dimms):
    names = [addr.split("-")[-1].lstrip("0") or addr for addr, _, _ in dimms]
    if len(names) != len(set(names)):
        return [addr for addr, _, _ in dimms]
    return names


def render_banner(state, w, g):
    cards = state.cards
    host = state.host
    left = row((" RIGTOP ", "brand"), (" " + clip_text(state.hostname, 14, g), "bold"))

    # Never replace fleet telemetry with non-fatal notes like "NvAPI unavailable".
    if state.note and not cards:
        left += row((f" {g.v} ", "border"), (state.note, "amber"))
    else:
        n = len(cards)
        active = sum(1 for c in cards if (c.get("gpu") or 0) > 0)
        watts = [c["watts"] for c in cards if c.get("watts") is not None]
        limits = [c["limit"] for c in cards if c.get("limit")]
        sensors = sum(1 for c in cards if c.get("junction") is not None)
        hot_v = max((c for c in cards if c.get("junction") is not None), key=lambda c: c["junction"], default=None)
        hot_c = max((c for c in cards if c.get("core") is not None), key=lambda c: c["core"], default=None)

        left += row((f" {g.v} ", "border"), (f"{n} GPUs", "mint"))
        if n and w >= 100:
            left += row((f" ({active}/{n} busy)", "dim"))
        if watts:
            tot_w = sum(watts)
            if len(limits) == len(watts) and sum(limits) and w >= 108:
                w_pct = 100.0 * tot_w / sum(limits)
                left += row(("  ", "plain"), (f"{number(tot_w, 0, '', g)}", pressure_tone(w_pct, "bold", 90, 100, strict_crit=True)),
                            (f"/{number(sum(limits), 0, '', g)}W", "dim"))
            else:
                left += row((f"  {number(tot_w, 0, 'W', g)}", "bold"))
        if n and w >= 72:
            left += row((f"  VRAM {sensors}/{n}", "gold" if sensors else "dim"))
            if hot_v is not None:
                left += row((" ", "plain"), (f"{number(hot_v['junction'], 0, g.deg, g)}", temp_tone(hot_v["junction"], "vram", state.thresholds)),
                            (f" #{hot_v['index']}", "dim"))
        if n and w >= 138 and hot_c is not None:
            left += row(("  Core ", "dim"), (f"{number(hot_c['core'], 0, g.deg, g)}", temp_tone(hot_c["core"], "core", state.thresholds)),
                        (f" #{hot_c['index']}", "dim"))

        cpu = short_cpu_name(host["model"])
        up = uptime_str(host.get("uptime"))
        extra = f" {g.v} {cpu}" + (f"  {up}" if up and w >= 142 else "")
        right_est = 10 + (10 if state.view.paused else 0) + (12 if state.sampler_error else 0)
        if text_width(plain(left)) + text_width(extra) + right_est <= w:
            left += row((f" {g.v} ", "border"), (cpu, "violet"))
            if up and w >= 142:
                left += row((f"  {up}", "dim"))

    right = []
    if state.sampler_error:
        right += row((" ERR ", "badge_crit"), (" ", "plain"))
    elif not state.view.paused and state.last_sample_ts > 0:
        age = time.monotonic() - state.last_sample_ts
        if age > max(4.0, 3.0 * state.interval):
            right += row((f" STALE {int(age)}s ", "badge_warn"), (" ", "plain"))
    swap = host.get("swap")
    if swap and swap.total:
        sw_pct = 100.0 * swap.used / swap.total
        if sw_pct >= 90 and w >= 100:
            right += row((f" SWAP {sw_pct:.0f}% ", "badge_crit"), (" ", "plain"))
    if state.note and cards and "NvAPI" in state.note and w >= 115:
        right += row((" NVML ", "dim"), (" ", "plain"))
    if state.view.paused:
        right += row((" PAUSED ", "badge_warn"), (" ", "plain"))
    right += row((f"{state.clock} ", "dim"))
    return fit(left, max(1, w - text_width(plain(right)))) + right


def render_memory_band(state, w, g):
    """Fixed-height System RAM, Swap, and DIMM panel (4 rows at w>=96, 2 rows below)."""
    host = state.host
    mem, swap = host["ram"], host["swap"]
    total = mem.total or 1
    used_b = max(0, mem.total - mem.available)
    free_b = max(0, mem.free)
    reclaim_b = max(0, mem.available - free_b)
    used_pct = 100.0 * used_b / total
    reclaim_pct = 100.0 * reclaim_b / total
    swap_pct = 100.0 * swap.used / swap.total if swap.total else None

    dimms = host["dimms"]
    d_names = _dimm_labels(dimms)
    ecc = host.get("ecc")

    if w < 96:
        u_txt, t_txt, r_txt = gib(used_b, g), gib(mem.total, g), gib(reclaim_b, g)
        a_txt = gib(mem.available, g)
        prefix = row((" RAM ", "brand"), (f" {used_pct:4.1f}% ", pressure_tone(used_pct, "aqua", 85, 95)))
        if w >= 76:
            suffix = row((f" {u_txt}/{t_txt} GB ", "bold"), (f"R:{r_txt} GB ", "teal"), (f"A:{a_txt} GB ", "dim"))
        else:
            suffix = row((f" {u_txt}/{t_txt} GB ", "bold"), (f"R:{r_txt} GB ", "teal"))
        bar_w = max(2, w - text_width(plain(prefix)) - text_width(plain(suffix)))
        line1 = fit(prefix + stacked_bar([
            (used_b / total, g.seg_used, pressure_tone(used_pct, "aqua", 85, 95)),
            (reclaim_b / total, g.seg_cache, "teal"),
        ], bar_w, g) + suffix, w)

        sw_tone_sm = pressure_tone(swap_pct, "blue", 70, 90)
        sw = row((" Swap ", "dim"), (f"{gib(swap.used, g)}/{gib(swap.total, g)} GB", sw_tone_sm), ("  ", "plain"))
        if dimms:
            sw += row(("DIMM ", "dim"))
            for name, (_, val, stale) in zip(d_names, dimms[:8]):
                t_str = f"{'~' if stale else ''}{number(val, 0, g.deg, g)}" if val is not None else g.missing
                sw += row((f"{name}:", "dim"), (t_str + " ", temp_tone(val, "dimm", state.thresholds)))
        else:
            sw += row(("DIMM: none", "dim"))
        if ecc is not None and w >= 72:
            ce, ue = ecc
            sw += row((f" ECC {ce}/{ue}", "crit" if ue else ("amber" if ce else "dim")))
        return [line1, fit(sw, w)]

    dimm_w = min(38, max(28, 36 if len(dimms) > 4 else 29))
    swap_w = min(24, max(18, w // 7))
    ram_w = w - dimm_w - swap_w - 2

    ram_title = row((" SYSTEM RAM ", "aqua_bold"), (f"{gib(mem.total, g)} GB ", "dim"))
    ram_right = []
    if ecc is not None:
        ce, ue = ecc
        etone = "badge_crit" if ue else ("badge_warn" if ce else "mint")
        ram_right = row((f" ECC {ce}/{ue} ", etone))
    u_tone = pressure_tone(used_pct, "aqua", 85, 95)
    r_inner = ram_w - 2
    u_s, rc_s, f_s, a_s = gib(used_b, g), gib(reclaim_b, g), gib(free_b, g), gib(mem.available, g)
    # Match the 3 legend swatches strictly to the 3 stacked bar segments (Used, Reclaim, Free).
    legend_candidates = [
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f" ({used_pct:.1f}%)", u_tone),
            (f"   {g.swatch_cache} ", "teal"), ("Reclaim ", "dim"), (f"{rc_s} GB", "teal"),
            (f" ({reclaim_pct:.1f}%)", "dim"),
            (f"   {g.swatch_free} ", "dim"), ("Free ", "dim"), (f"{f_s} GB", "plain"),
            ("   Avail ", "dim"), (f"{a_s} GB", "plain"),
        ),
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f" ({used_pct:.1f}%)", u_tone),
            (f"  {g.swatch_cache} ", "teal"), ("Reclaim ", "dim"), (f"{rc_s} GB", "teal"),
            (f"  {g.swatch_free} ", "dim"), ("Free ", "dim"), (f"{f_s} GB", "dim"),
        ),
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f" ({used_pct:.1f}%)", u_tone),
            (f"  {g.swatch_cache} ", "teal"), ("Rclm ", "dim"), (f"{rc_s} GB", "teal"),
            (f"  {g.swatch_free} ", "dim"), ("Free ", "dim"), (f"{f_s} GB", "dim"),
        ),
        row(
            (f" {g.swatch_used}", u_tone), (f" {u_s} GB ({used_pct:.1f}%)", "bold"),
            (f"  {g.swatch_cache}", "teal"), (f" {rc_s} GB", "teal"),
            (f"  {g.swatch_free}", "dim"), (f" {f_s} GB", "dim"),
        ),
    ]
    legend = next((cand for cand in legend_candidates if text_width(plain(cand)) <= r_inner), legend_candidates[-1])
    ram_bar = row(" ") + stacked_bar([
        (used_b / total, g.seg_used, u_tone),
        (reclaim_b / total, g.seg_cache, "teal"),
    ], max(4, r_inner - 2), g) + row(" ")
    ram_box = box(ram_title, ram_right, [legend, ram_bar], ram_w, "border", g)

    # Keep SWAP amber at >=70% and red at >=90% unconditionally per user preference.
    sw_tone = pressure_tone(swap_pct, "blue", 70, 90)
    sw_title = row((" SWAP ", "blue_bold"))
    sw_right = row((f" {number(swap_pct, 1, '%', g)} ", sw_tone)) if swap.total else row((" off ", "dim"))
    sw_inner = swap_w - 2
    sw_line1 = row((f" {gib(swap.used, g)} / {gib(swap.total, g)} GB" if swap.total else " No swap", "plain"))
    sw_line2 = row(" ") + meter(swap_pct, max(2, sw_inner - 2), sw_tone, g) + row(" ")
    swap_box = box(sw_title, sw_right, [sw_line1, sw_line2], swap_w, "border", g)

    count_tag = f"{len(dimms)}/{state.expected_dimms}" if state.expected_dimms else str(len(dimms))
    d_title = row((" DIMMS ", "gold_bold"), (f"({count_tag}) ", "dim"))
    valid_d = [val for _, val, _ in dimms if val is not None]
    d_right = row((f" pk {number(max(valid_d), 0, g.deg, g)} ", temp_tone(max(valid_d), "dimm", state.thresholds))) if valid_d else []
    d_inner = dimm_w - 2
    if not dimms:
        d_body = [row((" No DIMM sensors", "dim")), row((" exposed by kernel", "dim"))]
    elif len(dimms) <= 4:
        cw = max(1, d_inner // len(dimms))
        l1, l2 = [], []
        for name, (_, val, stale) in zip(d_names, dimms):
            l1.append((clip_text(name, cw, g).center(cw), "dim"))
            txt = f"{'~' if stale else ''}{val:.1f}{g.deg}" if val is not None else g.missing
            l2.append((txt.center(cw), temp_tone(val, "dimm", state.thresholds)))
        d_body = [l1, l2]
    else:
        per_row = ceil(len(dimms) / 2)
        cw = max(1, d_inner // per_row)
        d_body = []
        for start in (0, per_row):
            ln = []
            for name, (_, val, stale) in list(zip(d_names, dimms))[start:start + per_row]:
                t_txt = f"{'~' if stale else ''}{number(val, 0, g.deg, g)}" if val is not None else g.missing
                short_n = clip_text(name, 2, g) if len(name) > 2 else name
                if cw >= 8:
                    ln.append((f"{short_n}:", "dim"))
                    ln.append((t_txt.ljust(cw - len(short_n) - 1), temp_tone(val, "dimm", state.thresholds)))
                else:
                    ln.append((t_txt.center(cw), temp_tone(val, "dimm", state.thresholds)))
            d_body.append(ln)
    dimm_box = box(d_title, d_right, d_body, dimm_w, "border", g)
    return hbox([ram_box, swap_box, dimm_box], [ram_w, swap_w, dimm_w], gap=1, total_width=w)


def _cpu_header_spans(state, g, compact=False):
    host = state.host
    bd = host.get("breakdown") or {}
    valid_freqs = [f for f in (host.get("freqs") or []) if f is not None and f > 0]
    temps = host["temps"]
    p_lbl, p_val = temps["primary"]
    pk_lbl, pk_val = temps["peak"]
    loadavg = host.get("loadavg")

    left = row((" CPU ", "violet_bold"), (f"{host['cpu']:4.1f}% ", "bold"))
    if not compact and bd:
        left += row((f"usr {bd['user']:.0f}% sys {bd['system']:.0f}% iow {bd['iowait']:.0f}% ", "dim"))
    if valid_freqs:
        avg_f = sum(valid_freqs) / len(valid_freqs) / 1000.0
        max_f = max(valid_freqs) / 1000.0
        left += row((f"{g.dot} {avg_f:.2f}/{max_f:.2f} GHz ", "blue"))
    if loadavg and not compact:
        left += row((f"{g.dot} load {loadavg[0]:.1f} {loadavg[1]:.1f} {loadavg[2]:.1f} ", "dim"))

    right = row((f" {p_lbl} ", "dim"), (number(p_val, 1, g.deg + "C", g), temp_tone(p_val, "cpu", state.thresholds)))
    if pk_val is not None and pk_lbl != p_lbl and (p_val is None or pk_val >= p_val + 0.5 or not compact):
        right += row((f" {g.dot} {pk_lbl} ", "dim"), (number(pk_val, 1, g.deg, g), temp_tone(pk_val, "cpu", state.thresholds)))
    right.append((" ", "plain"))
    return left, right


def render_cpu_line(state, w, g):
    host = state.host
    left, right = _cpu_header_spans(state, g, compact=w < 105)
    bw = max(0, w - text_width(plain(left)) - text_width(plain(right)) - 2)
    if bw >= 6:
        return fit(left + row(" ") + meter(host["cpu"], bw, "violet", g) + row(" ") + right, w)
    gap = max(1, w - text_width(plain(left)) - text_width(plain(right)))
    return fit(left + row(" " * gap) + right, w)


def render_cpu_section(state, w, budget, g, boxed=True):
    if budget <= 1:
        return [render_cpu_line(state, w, g)]
    framed = boxed or w >= 80
    inner = w - 2 if framed else w
    thread_rows = max(1, budget - (2 if boxed else 1))
    loads = state.host["loads"]
    freqs = state.host["freqs"]
    n = len(loads)
    left, right = _cpu_header_spans(state, g, compact=inner < 98)

    if n == 0:
        body = [row((" No CPU threads reported", "dim"))]
        return box(left, right, body, w, "border", g) if boxed else [render_cpu_line(state, w, g)] + body

    if n >= 16 and thread_rows >= 8 and inner >= 96 and n <= 32:
        rows = 8
    elif n >= 16 and thread_rows >= 4 and inner >= 76 and n <= 32:
        rows = 4
    elif n > 32:
        max_cols = max(1, inner // 11)
        rows = min(thread_rows, max(1, ceil(n / max_cols)))
    else:
        rows = min(thread_rows, max(1, ceil(n / max(1, inner // 10))))

    cols = max(1, min(max(1, inner // 9), ceil(n / rows)))
    cw = max(4, inner // cols)
    ghz_mode = state.view.threads_ghz
    has_freqs = len(freqs) == n
    show_both = has_freqs and cw >= 18 and not ghz_mode
    max_cells = rows * cols
    truncated = n > max_cells

    body = []
    for r_idx in range(rows):
        start = r_idx * cols
        if start >= n:
            break
        line = []
        for c_idx in range(cols):
            idx = start + c_idx
            if idx >= n:
                break
            if truncated and r_idx == rows - 1 and c_idx == cols - 1:
                more_n = n - idx
                line.extend(fit([(f" +{more_n} thr", "dim")], cw))
                break
            load = loads[idx]
            fval = freqs[idx] if has_freqs else None
            fq = f"{fval / 1000.0:.2f}" if (fval is not None and fval > 0) else g.missing
            sep = " " if c_idx == 0 else g.v
            if cw < 9:
                line.append((f"{load:2.0f}%".rjust(cw), "violet"))
                continue
            ident = f"{sep} {idx:02d} " if (cw >= 13 and idx < 100 and not (show_both and cw == 18)) else f"{sep}{idx:02d} "
            val_txt = fq if ghz_mode else f"{load:3.0f}%"
            val_tone = "blue" if ghz_mode else "plain"
            if show_both:
                if cw >= 26:
                    clock_txt = f" {fq} GHz " if fq != g.missing else f" {fq} "
                else:
                    fq_short = f"{fval / 1000.0:.1f}G" if (fval is not None and fval > 0) else g.missing
                    clock_txt = f" {fq_short} "
            else:
                clock_txt = " "
            bw = cw - len(ident) - 1 - len(val_txt) - len(clock_txt)
            if bw < 1:
                part = [(f"{sep}{idx:02d} ", "dim"), (val_txt.rjust(4) + " ", val_tone)]
            else:
                part = [(ident, "dim")] + meter(load, bw, "violet", g) + [(" " + val_txt, val_tone), (clock_txt, "blue")]
            line.extend(fit(part, cw))
        body.append(fit(line, inner))

    if boxed:
        return box(left, right, body, w, "border", g)
    if framed:
        out = [box_top(left, right, w, "border", g)]
        for ln in body:
            out.append([(g.v, "border")] + fit(ln, inner) + [(g.v, "border")])
        # Keep the bottom edge cleanly closed if budget allows, otherwise end with horizontal rule.
        if len(out) < budget:
            out.append(box_bottom(w, "border", g))
        elif len(out) >= 2:
            out[-1] = box_bottom(w, "border", g)
        return out
    return [render_cpu_line(state, w, g)] + body


def render_summary_band(state, w, budget, g, once=False):
    """Compact 2-to-4-row 4x2 RIG AVERAGES & OUTLIERS strip (numeric, no sparklines)."""
    hist = state.history
    cards = state.cards
    host = state.host
    hot_c = max((c for c in cards if c.get("core") is not None), key=lambda c: c["core"], default=None)
    hot_v = max((c for c in cards if c.get("junction") is not None), key=lambda c: c["junction"], default=None)
    c_max = hot_c["core"] if hot_c else None
    v_max = hot_v["junction"] if hot_v else None
    ct_lbl, ct_val = host["temps"]["primary"]
    pk_lbl, pk_val = host["temps"]["peak"]
    if pk_val is not None and (ct_val is None or pk_val > ct_val):
        ct_val = pk_val
        ct_tag = pk_lbl.replace("Tccd", "C").replace("Core ", "C")
    else:
        ct_tag = ""

    gpu_avg = hist["gpu"][-1] if hist["gpu"] else None
    vram_pct = hist["fill"][-1] if hist["fill"] else None
    cpu_pct = hist["cpu"][-1] if hist["cpu"] else None
    ram_pct = hist["ram"][-1] if hist["ram"] else None
    pwr_pct = hist["watts"][-1] if hist["watts"] else None

    items = [
        ("GPU avg", "GPU", number(gpu_avg, 1, "%", g), "", "mint"),
        ("VRAM used", "VRAM", number(vram_pct, 1, "%", g), "", pressure_tone(vram_pct, "blue", threshold(state.thresholds, "vram_fill_warn"), threshold(state.thresholds, "vram_fill_crit"))),
        ("CPU load", "CPU", number(cpu_pct, 1, "%", g), "", "violet"),
        ("RAM used", "RAM", number(ram_pct, 1, "%", g), "", pressure_tone(ram_pct, "aqua", 85, 95)),
        ("Core max", "Core^", number(c_max, 0, g.deg + "C", g), f"#{hot_c['index']}" if hot_c else "", temp_tone(c_max, "core", state.thresholds)),
        ("VRAM max", "VRAM^", number(v_max, 0, g.deg + "C", g), f"#{hot_v['index']}" if hot_v else "", temp_tone(v_max, "vram", state.thresholds)),
        ("CPU temp", f"CPU{g.deg}", number(ct_val, 0, g.deg + "C", g), ct_tag, temp_tone(ct_val, "cpu", state.thresholds)),
        ("Power / cap", "Pwr%", number(pwr_pct, 1, "%", g), "", pressure_tone(pwr_pct, "mint", threshold(state.thresholds, "pwr_warn"), threshold(state.thresholds, "pwr_crit"), strict_crit=True)),
    ]

    inner = w - 2
    cw_list = split_widths(inner if budget >= 3 else w, 4, gap=1)
    body = []
    for tier in (0, 4):
        ln = []
        for ci in range(4):
            lbl, slbl, val, tag, tone = items[tier + ci]
            cw = cw_list[ci]
            if ci:
                ln.append((g.v, "border"))
            r_txt = f"{val} {tag}".rstrip()
            name = lbl if len(lbl) + len(r_txt) + 3 <= cw else slbl
            gap = max(1, cw - len(name) - len(r_txt) - 2)
            cell = [(" " + name, "dim"), (" " * gap, "plain"), (val, tone),
                    (" " + tag if tag else "", "bold"), (" ", "plain")]
            ln.extend(fit(cell, cw))
        body.append(ln)

    if budget == 2:
        return [fit(b, w) for b in body]
    tl = row((" RIG AVERAGES & OUTLIERS ", "aqua_bold"))
    return [box_top(tl, [], w, "border", g),
            [(g.v, "border")] + fit(body[0], inner) + [(g.v, "border")],
            [(g.v, "border")] + fit(body[1], inner) + [(g.v, "border")],
            box_bottom(w, "border", g)][:budget]


def _format_nic_speed(mbps):
    if not mbps:
        return ""
    if mbps >= 1000:
        gbps = mbps / 1000.0
        return f"{gbps:.0f}G" if abs(gbps - round(gbps)) < 0.05 else f"{gbps:.1f}G"
    return f"{mbps}M"


def render_summary_box_2col(state, w, g):
    """Crisp 6-row 2-column RIG AVERAGES & OUTLIERS box (Core 8 metrics, no sparklines)."""
    hist = state.history
    cards = state.cards
    host = state.host
    hot_c = max((c for c in cards if c.get("core") is not None), key=lambda c: c["core"], default=None)
    hot_v = max((c for c in cards if c.get("junction") is not None), key=lambda c: c["junction"], default=None)
    c_max = hot_c["core"] if hot_c else None
    v_max = hot_v["junction"] if hot_v else None
    ct_lbl, ct_val = host["temps"]["primary"]
    pk_lbl, pk_val = host["temps"]["peak"]
    if pk_val is not None and (ct_val is None or pk_val > ct_val):
        ct_val = pk_val
        ct_tag = pk_lbl.replace("Tccd", "C").replace("Core ", "C")
    else:
        ct_tag = ""

    gpu_avg = hist["gpu"][-1] if hist["gpu"] else None
    vram_pct = hist["fill"][-1] if hist["fill"] else None
    cpu_pct = hist["cpu"][-1] if hist["cpu"] else None
    ram_pct = hist["ram"][-1] if hist["ram"] else None
    pwr_pct = hist["watts"][-1] if hist["watts"] else None
    deg_c = g.deg + "C"

    rows_4 = [
        (("GPU avg", number(gpu_avg, 1, "%", g), "", "mint"),
         ("Core max", number(c_max, 0, deg_c, g), f"#{hot_c['index']}" if hot_c else "", temp_tone(c_max, "core", state.thresholds))),
        (("VRAM used", number(vram_pct, 1, "%", g), "", pressure_tone(vram_pct, "blue", threshold(state.thresholds, "vram_fill_warn"), threshold(state.thresholds, "vram_fill_crit"))),
         ("VRAM max", number(v_max, 0, deg_c, g), f"#{hot_v['index']}" if hot_v else "", temp_tone(v_max, "vram", state.thresholds))),
        (("CPU load", number(cpu_pct, 1, "%", g), "", "violet"),
         ("CPU temp", number(ct_val, 0, deg_c, g), ct_tag, temp_tone(ct_val, "cpu", state.thresholds))),
        (("RAM used", number(ram_pct, 1, "%", g), "", pressure_tone(ram_pct, "aqua", 85, 95)),
         ("Power / cap", number(pwr_pct, 1, "%", g), "", pressure_tone(pwr_pct, "mint", threshold(state.thresholds, "pwr_warn"), threshold(state.thresholds, "pwr_crit"), strict_crit=True))),
    ]

    inner = max(20, w - 2)
    col_l = (inner - 1) // 2
    col_r = inner - 1 - col_l

    def _cell(lbl, val, tag, tone, cw):
        r_txt = f"{val} {tag}".rstrip()
        name = lbl if len(lbl) + len(r_txt) + 3 <= cw else lbl.replace(" / ", "/")
        gap = max(1, cw - len(name) - len(r_txt) - 2)
        return fit([(" " + name, "dim"), (" " * gap, "plain"), (val, tone),
                    (" " + tag if tag else "", "bold"), (" ", "plain")], cw)

    tl = row((" RIG AVERAGES & OUTLIERS ", "aqua_bold"))
    out = [box_top(tl, [], w, "border", g)]
    for l_it, r_it in rows_4:
        out.append([(g.v, "border")] + _cell(*l_it, col_l) + [(g.v, "border")] + _cell(*r_it, col_r) + [(g.v, "border")])
    out.append(box_bottom(w, "border", g))
    return out


def render_storage_net_box(state, w, g):
    """Crisp 10-row 2-column STORAGE & NETWORK box (4 storage rows + rule + 3 network rows)."""
    host = state.host
    sto = host.get("storage") or {}
    net = host.get("network") or {}
    peaks = state.io_peaks
    deg_c = g.deg + "C"

    d_used = sto.get("used")
    d_free = sto.get("free")
    full_p = sto.get("fullest_pct")
    full_m = sto.get("fullest_mount") or ""
    if len(full_m) > 6:
        full_m = "/" + full_m.rstrip("/").rsplit("/", 1)[-1][:5]
    nvme_t = sto.get("nvme_max")
    rd_bps = sto.get("rd_bps")
    wr_bps = sto.get("wr_bps")
    rd_pk = peaks.get("disk_rd")
    wr_pk = peaks.get("disk_wr")

    rx_bps = net.get("rx_bps")
    tx_bps = net.get("tx_bps")
    rx_pk = peaks.get("net_rx")
    tx_pk = peaks.get("net_tx")
    link_mbps = net.get("link_mbps")
    link_up = net.get("link_up", False)
    err_c = net.get("err")
    drp_c = net.get("drop")
    err_d = net.get("err_delta", 0)
    drp_d = net.get("drop_delta", 0)

    link_bps = (link_mbps * 1_000_000.0 / 8.0) if link_mbps else None
    rx_sat = (100.0 * rx_bps / link_bps) if (link_bps and rx_bps is not None) else None
    tx_sat = (100.0 * tx_bps / link_bps) if (link_bps and tx_bps is not None) else None
    rx_tone = pressure_tone(rx_sat, "aqua", 80, 95) if rx_sat is not None else ("aqua" if rx_bps is not None else "dim")
    tx_tone = pressure_tone(tx_sat, "violet", 80, 95) if tx_sat is not None else ("violet" if tx_bps is not None else "dim")

    spd_lbl = _format_nic_speed(link_mbps)
    if spd_lbl:
        rx_right = (f"RX / {spd_lbl}", number(rx_sat, 1, "%", g), "", pressure_tone(rx_sat, "aqua", 80, 95))
        nic_val = f"{spd_lbl} up" if link_up else f"{spd_lbl} dn"
        nic_tone = "mint" if link_up else "amber"
    else:
        rx_right = ("RX peak", bps_str(rx_pk, g), "", "plain" if rx_pk is not None else "dim")
        nic_val = "up" if link_up else ("down" if net.get("rx_bps") is not None else g.missing)
        nic_tone = "mint" if link_up else "dim"

    if err_c is not None and drp_c is not None:
        ed_txt = f"{compact_int(err_c)}/{compact_int(drp_c)}"
        # Highlight errors immediately and drops only on sustained bursts (>= 10/s) so LAN multicast noise stays calm.
        drop_rate = drp_d / max(0.5, getattr(state, "interval", 1.0))
        ed_tone = "crit" if err_d > 0 else ("amber" if drop_rate >= 10.0 else "dim")
    else:
        ed_txt, ed_tone = g.missing, "dim"

    s_rows = [
        (("Disk used", cap_str(d_used, g), "", "blue" if d_used is not None else "dim"),
         ("Disk free", cap_str(d_free, g), "", "plain" if d_free is not None else "dim")),
        (("Fullest", number(full_p, 0, "%", g), full_m if full_p is not None else "", pressure_tone(full_p, "plain", 85, 95)),
         ("NVMe max", number(nvme_t, 0, deg_c, g), "", temp_tone(nvme_t, "nvme", state.thresholds))),
        (("Disk Rd", bps_str(rd_bps, g), "", "mint" if (rd_bps or 0) > 1024 else ("plain" if rd_bps is not None else "dim")),
         ("Rd peak", bps_str(rd_pk, g), "", "dim" if rd_pk is None else "plain")),
        (("Disk Wr", bps_str(wr_bps, g), "", "gold" if (wr_bps or 0) > 1024 else ("plain" if wr_bps is not None else "dim")),
         ("Wr peak", bps_str(wr_pk, g), "", "dim" if wr_pk is None else "plain")),
    ]
    n_rows = [
        (("Net RX", bps_str(rx_bps, g), "", rx_tone), rx_right),
        (("Net TX", bps_str(tx_bps, g), "", tx_tone),
         ("TX peak", bps_str(tx_pk, g), "", "dim" if tx_pk is None else "plain")),
        (("NIC link", nic_val, "", nic_tone),
         ("Err/Drp", ed_txt, "", ed_tone)),
    ]

    inner = max(20, w - 2)
    col_l = (inner - 1) // 2
    col_r = inner - 1 - col_l

    def _cell(lbl, val, tag, tone, cw):
        r_txt = f"{val} {tag}".rstrip()
        name = lbl if text_width(lbl) + text_width(r_txt) + 3 <= cw else lbl.replace(" / ", "/")
        gap = max(1, cw - text_width(name) - text_width(r_txt) - 2)
        return fit([(" " + name, "dim"), (" " * gap, "plain"), (val, tone),
                    (" " + tag if tag else "", "dim" if tag.startswith("/") else "bold"), (" ", "plain")], cw)

    tl = row((" STORAGE & NETWORK ", "gold_bold"))
    out = [box_top(tl, [], w, "border", g)]
    for l_it, r_it in s_rows:
        out.append([(g.v, "border")] + _cell(*l_it, col_l) + [(g.v, "border")] + _cell(*r_it, col_r) + [(g.v, "border")])
    out.append([(g.ml + g.h * col_l + g.cross + g.h * col_r + g.mr, "border")])
    for l_it, r_it in n_rows:
        out.append([(g.v, "border")] + _cell(*l_it, col_l) + [(g.v, "border")] + _cell(*r_it, col_r) + [(g.v, "border")])
    out.append(box_bottom(w, "border", g))
    return out


def _compose_left_bottom(state, sum_w, avail_h, g):
    v = state.view
    if v.show_summary and v.show_storage:
        top_box = render_summary_box_2col(state, sum_w, g)
        if avail_h >= 17:
            return top_box + [[]] + render_storage_net_box(state, sum_w, g)
        if avail_h >= 16:
            return top_box + render_storage_net_box(state, sum_w, g)
        return top_box
    if v.show_summary:
        return render_summary_box_2col(state, sum_w, g)
    if v.show_storage and avail_h >= 10:
        return render_storage_net_box(state, sum_w, g)
    return []


def _render_bottom_panels(state, w, rem_sum, y_start, g, once=False):
    v = state.view
    if rem_sum < 2:
        return []
    want_s = v.show_summary
    want_io = v.show_storage
    want_gp = v.show_gpu_procs
    if not (want_s or want_io or want_gp):
        return []

    if want_gp and (want_s or want_io) and w >= 96 and rem_sum >= 6:
        sum_w = 45 if w >= 106 else 43
        left_box = _compose_left_bottom(state, sum_w, rem_sum, g)
        if left_box:
            proc_w = w - sum_w - 1
            state.gpu_proc_box = (y_start, y_start + rem_sum, sum_w + 1, w)
            right_box = render_gpu_process_dock(state, proc_w, rem_sum, g, compact=True)
            return hbox([left_box, right_box], [sum_w, proc_w], gap=1, total_width=w)

    if want_gp and not want_s and (not want_io or rem_sum < 10):
        if rem_sum >= 3:
            state.gpu_proc_box = (y_start, y_start + rem_sum, 0, w)
            return render_gpu_process_dock(state, w, rem_sum, g, compact=False)
        return []

    if want_s and want_io and not want_gp and w >= 90 and rem_sum >= 10:
        left_w, right_w = split_widths(w, 2, gap=1)
        left_box = render_summary_box_2col(state, left_w, g)
        right_box = render_storage_net_box(state, right_w, g)
        return hbox([left_box, right_box], [left_w, right_w], gap=1, total_width=w)

    if want_io and not want_s and not want_gp:
        if rem_sum >= 10:
            return render_storage_net_box(state, w, g)
        return []

    if want_s:
        return render_summary_band(state, w, min(4, rem_sum), g, once=once)
    return []


def _format_vram(vb, g):
    if vb is None:
        return g.missing
    if vb >= GIB:
        return f"{gib(vb, g)} GB"
    return f"{vb / MIB:.0f} MB"


def render_gpu_process_dock(state, w, budget, g, compact=False):
    """nvidia-smi-style bottom GPU process dock (compact=True for side-by-side persistent pane)."""
    v = state.view
    procs = combined_processes(state.host["processes"], state.cards, expand=True)
    has_peers = v.hide_peers or any(p.get("peer") for p in procs)
    if v.hide_peers:
        procs = [p for p in procs if not p.get("peer")]
    focus = state.focused_card()
    if v.filter_focus and focus is not None:
        procs = [p for p in procs if p["devices"][0] == focus["index"]]
    if v.query:
        q = v.query.casefold()
        procs = [p for p in procs if q in f"{p['label']} {p['cmdline']} {p['user']} {p['pid']}".casefold()]
    procs.sort(key=lambda p: (p["devices"][0], bool(p.get("peer")), -(p["vram"] or -1), p["pid"]))

    inner = w - 2
    inner_rows = max(1, budget - 2)
    count = len(procs)
    cols = 2 if (not compact and inner >= 140 and count > max(1, inner_rows - 1)) else 1
    col_w = (inner - (cols - 1) * 3) // cols
    v.gpu_proc_page = max(1, inner_rows - 1)
    v.gpu_proc_offset = max(0, min(v.gpu_proc_offset, max(0, ceil(count / cols) - v.gpu_proc_page)))
    first = v.gpu_proc_offset * cols
    last = min(count, first + v.gpu_proc_page * cols)

    partial = any(c.get("incomplete") for c in state.cards)
    tags = []
    if v.filter_focus and focus is not None:
        tags.append(f"GPU #{focus['index']}")
    if v.hide_peers:
        tags.append("no peers")
    if v.query:
        tags.append(f"/{v.query}")
    if partial:
        tags.append("incomplete")
    tl = row((" GPU PROCESSES ", "mint_bold"))
    if compact and count:
        tl += row((f"({count}) ", "dim"))
    if tags:
        tl += row((" " + "  ".join(tags) + " ", "dim"))
    if count:
        can_up = first > 0
        can_dn = last < count
        arrows = (g.up if can_up else "") + (g.down if can_dn else "")
        if compact:
            peer_hint = "e: peers  " if has_peers else ""
            if arrows:
                cand_st = f" {arrows} {first + 1}-{last}/{count}  {peer_hint}g: expand "
                base_st = f" {arrows} {first + 1}-{last}/{count}  g: expand "
            else:
                cand_st = f" {peer_hint}g: expand "
                base_st = " g: expand "
            st = cand_st if (has_peers and text_width(plain(tl)) + text_width(cand_st) + 4 <= w) else base_st
        else:
            st = f" {first + 1}-{last} of {count} "
            if arrows:
                st = f" {arrows} scroll " + st
    else:
        st = " no data " if (partial or not state.cards) else " none running "
    tr = row((st, "dim"))

    if not count:
        empty_body = [row((" No active GPU processes match.", "dim"))] + [[]] * max(0, inner_rows - 1)
        return box(tl, tr, empty_body, w, "border", g)

    show_user = (not compact) or (inner >= 80)
    if compact:
        overhead = 32 + (10 if show_user else 0)
    else:
        overhead = 50
    name_w = max(8, col_w - overhead)

    def _entry(p):
        if p is None:
            if compact:
                u_hdr = f"  {'USER':<8}" if show_user else ""
                return row((f" GPU      PID  {'PROCESS':<{name_w}}{u_hdr}  {'SM%':>4}  {'VRAM':>8}", "dim"))
            return row((f" GPU      PID  TYPE  {'PROCESS':<{name_w}}  {'USER':<9}  {'SM%':>4}  {'VRAM':>8}", "dim"))
        is_peer = bool(p.get("peer"))
        is_foc = focus is not None and p["devices"][0] == focus["index"]
        raw_name = p["cmdline"] if v.cmdline else p["label"]
        # Reserve space for " [peer]" BEFORE clipping so the marker itself is never truncated.
        if is_peer and not raw_name.endswith("[peer]"):
            suffix = " [peer]"
            txt = clip_text(raw_name, max(1, name_w - len(suffix)), g) + suffix
        else:
            txt = clip_text(raw_name, name_w, g)
        mem = _format_vram(p["vram"], g)
        sm = number(p["gpu"], 0, "%", g)
        base_tone = "peer" if is_peer else ("aqua_bold" if is_foc else "bold")
        sm_tone = "peer" if is_peer else ("mint" if (p["gpu"] or 0) > 0 else "dim")
        if compact:
            parts = [
                (f" {p['devices'][0]:>3}", "peer" if is_peer else "mint"),
                (f"  {p['pid']:>7}", "peer" if is_peer else "plain"),
                (f"  {txt.ljust(name_w)}", base_tone),
            ]
            if show_user:
                parts.append((f"  {clip_text(p['user'], 8, g):<8}", "peer" if is_peer else "dim"))
            parts.extend([
                (f"  {sm:>4}", sm_tone),
                (f"  {mem:>8}", "peer" if is_peer else "blue"),
            ])
            return row(*parts)
        return row(
            (f" {p['devices'][0]:>3}", "peer" if is_peer else "mint"),
            (f"  {p['pid']:>7}", "peer" if is_peer else "plain"),
            (f"  {p['kind']:<4}  ", "peer" if is_peer else "gold"),
            (txt.ljust(name_w), base_tone),
            (f"  {clip_text(p['user'], 9, g):<9}", "peer" if is_peer else "dim"),
            (f"  {sm:>4}", sm_tone),
            (f"  {mem:>8}", "peer" if is_peer else "blue"),
        )

    def _pair(items):
        ln = []
        for i, it in enumerate(items):
            if i:
                ln.append((f" {g.v} ", "border"))
            ln.extend(fit(_entry(it), col_w))
        return ln

    body = [_pair([None] * cols)]
    for i in range(first, last, cols):
        body.append(_pair(procs[i:i + cols]))
    while len(body) < inner_rows:
        body.append([])
    return box(tl, tr, body, w, "border", g)


def render_process_table(state, w, height, g):
    v = state.view
    procs = combined_processes(state.host["processes"], state.cards, expand=(v.sort == "g"))
    if v.query:
        q = v.query.casefold()
        procs = [p for p in procs if q in f"{p['label']} {p['cmdline']} {p['user']} {p['pid']}".casefold()]

    key_map = {"a": "rss", "g": "vram", "c": "cpu", "m": "rss", "v": "vram", "p": "pid"}
    field = key_map[v.sort]
    desc = (v.sort != "p") ^ v.reverse

    def _sort_key(p):
        val = p[field]
        missing = val is None
        num = 0 if missing else (-val if desc else val)
        if v.sort == "a":
            return (0 if p["devices"] else 1, missing, num, p["pid"])
        return (missing, num, p["pid"])

    procs.sort(key=_sort_key)
    inner = w - 2
    v.proc_page = max(1, height - 3)
    v.proc_offset = max(0, min(v.proc_offset, max(0, len(procs) - v.proc_page)))
    count = len(procs)

    arrow = g.down if desc else g.up
    tl = row((" PROCESSES ", "aqua_bold"), (f" {SORT[v.sort]} {arrow} ", "bold"))
    if v.cmdline:
        tl += row((" cmdline ", "dim"))
    if v.query:
        tl += row((f" /{v.query} ", "amber"))
    if any(c.get("incomplete") for c in state.cards):
        tl += row((" GPU PIDs incomplete ", "amber"))
    where = f" {v.proc_offset + 1}-{min(count, v.proc_offset + v.proc_page)} of {count} " if count else " no matches "
    tr = row((where, "dim"))

    columns = [
        ("pid", "PID", 7), ("user", "USER", 8 if inner < 76 else 9), ("cpu", "CPU%", 6), ("rss", "RSS", 9),
        ("devices", "GPU", 5), ("gpu", "SM%" if v.sort == "g" else "SMmax%", 6), ("vram", "VRAM", 9),
    ]
    if inner >= 76:
        columns.insert(5, ("kind", "CTX", 3))
    if inner >= 94:
        columns[2:2] = [("state", "S", 1), ("threads", "THR", 4)]
    if inner >= 114:
        columns += [("mem", "MC%", 4), ("enc", "ENC%", 4), ("dec", "DEC%", 4)]
    if inner >= 130:
        columns.insert(6, ("ram", "RAM%", 5))
    name_w = max(8, inner - sum(cw + 1 for _, _, cw in columns) - 1)
    columns.insert(1, ("name", "COMMAND (redacted)" if v.cmdline else "PROCESS", name_w))
    active_col = {"p": "pid", "c": "cpu", "m": "rss", "a": "rss", "v": "vram", "g": "vram"}[v.sort]

    def _fields(p=None):
        line = []
        for key, head, length in columns:
            if p is None:
                txt, tone = head, ("aqua_bold" if key == active_col else "dim")
            else:
                val = p[key] if key != "name" else (p["cmdline"] if v.cmdline else p["label"])
                tone = "plain"
                if key in ("rss", "vram"):
                    txt, tone = size(val, g), ("blue" if val is not None else "dim")
                elif key in ("cpu", "ram"):
                    txt = number(val, 1, "", g)
                elif key == "devices":
                    txt = span_ids(val, g)
                elif key in ("gpu", "mem", "enc", "dec", "threads"):
                    txt = number(val, 0, "", g)
                elif key == "name":
                    if p.get("peer"):
                        s_raw = str(val)
                        txt = s_raw if s_raw.endswith("[peer]") else clip_text(s_raw, max(1, length - 7), g) + " [peer]"
                        tone = "peer"
                    else:
                        txt = str(val)
                        tone = "bold"
                else:
                    txt = str(val)
                if key in ("devices", "gpu", "kind") and p["devices"]:
                    tone = "peer" if p.get("peer") else ("mint" if key != "gpu" or (p["gpu"] or 0) > 0 else "dim")
                if txt == g.missing:
                    tone = "dim"
            txt = clip_text(txt, length, g)
            cell = txt.ljust(length) if key in ("name", "user") else txt.rjust(length)
            line.append((" " + cell, tone))
        return line

    body = [_fields()]
    ram_tot = state.host["ram"].total or 1
    for p in procs[v.proc_offset:v.proc_offset + v.proc_page]:
        p["ram"] = 100.0 * p["rss"] / ram_tot if p["rss"] is not None else None
        body.append(_fields(p))
    while len(body) < max(1, height - 2):
        body.append([])
    return box(tl, tr, body, w, "border", g)


def render_help_modal(w, g, version="1.2.0"):
    mw = min(w - 4, 78)
    inner = mw - 2
    entries = [
        ("VIEWS & LAYOUT", [
            ("v", "Open Panels menu (toggle sections on/off)"),
            ("l", "Cycle GPU layout (Auto/Expanded/Compact/3x3/2-Col)"),
            ("g / G", "Toggle / expand nvidia-smi GPU process dock"),
            ("p / Tab", "Toggle full system process table"),
            ("t", "Cycle color theme (Dark/Transp/Light/CVD/Solid/nvtop)"),
            ("Space", "Pause / resume live telemetry updates"),
            ("Esc", "Close active overlay / unwind focus"),
        ]),
        ("GPU & TELEMETRY", [
            ("Left / Right", "Focus GPU (highlights card + NVLink partner)"),
            ("0 - 9", "Quick-focus GPU by index (repeat for All)"),
            ("i", "Toggle detail (RX/TX, E/D, PCI bus, UUID, Src)"),
            ("h", "Toggle scrollable per-GPU history chart grid"),
            ("m / H", "Cycle history chart metric (Load/VRAM/MC/Temp/...)"),
            ("Shift+T", "Toggle GHz view in narrow CPU thread cells"),
            ("e / f", "Hide [peer] rows / filter dock to focused GPU"),
            ("Shift+R", "Reset session peak VRAM temp, power, and I/O"),
        ]),
        ("PROCESSES & APP", [
            ("a c m v g P", "Sort (Auto/CPU/RAM/VRAM/GPU/PID asc) in procs"),
            ("r", "Reverse active sort direction"),
            ("x", "Toggle full redacted /proc/<pid>/cmdline"),
            ("/", "Filter processes by name, cmdline, user, PID"),
            ("Up/Dn PgUp/Dn", "Scroll active list or GPU rows"),
            ("u", "Check GitHub Releases for updates (opt-in)"),
            ("Shift+S / q", "Save prefs to ~/.config/rigtop/config.toml / quit"),
        ]),
    ]
    body = []
    for sec_i, (heading, items) in enumerate(entries):
        if sec_i:
            body.append([])
        body.append(row((f" {heading}", "aqua_bold")))
        for k, desc in items:
            body.append(row((f"  {k:<14}", "keycap"), (" " + clip_text(desc, max(10, inner - 17), g), "plain")))
    return box(row((f" RIGTOP v{version} HELP ", "brand")), row((" ? or Esc to close ", "dim")), body, mw, "border_focus", g)


def render_panels_modal(state, w, h, g):
    mw = min(w - 4, 62)
    inner = mw - 2
    v = state.view
    n = len(state.cards)
    tight_map = {}
    est_body = max(1, h - (6 if v.show_ram else 2))
    tight_storage = v.show_storage and (est_body - max(5, n * 2 + 2) < 16)
    tight_gprocs = v.show_gpu_procs and (est_body - max(5, n * 2 + 2) < 6) and not v.gpu_list
    if tight_storage:
        tight_map["storage"] = "(tight)"
    if tight_gprocs:
        tight_map["gpu_procs"] = "(tight)"

    body = [
        row((clip_text(" Toggle sections on/off (layout reflows automatically):", inner, g), "dim")),
        [],
    ]
    for idx, (key, label) in enumerate(SECTIONS):
        on = v.section_enabled(key)
        sel = idx == v.menu_cursor
        ptr = f" {g.pointer} " if sel else "   "
        chk = "[x]" if on else "[ ]"
        chk_tone = "mint_bold" if on else "dim"
        lbl_tone = "aqua_bold" if sel else ("bold" if on else "dim")
        note = f" {tight_map[key]}" if (on and key in tight_map) else ""
        max_lbl = max(8, inner - 12 - len(note))
        spans = [
            (ptr, "aqua_bold" if sel else "plain"),
            (chk, chk_tone),
            (f" {idx + 1}  ", "keycap" if sel else "dim"),
            (clip_text(label, max_lbl, g), lbl_tone),
        ]
        if note:
            spans.append((note, "dim"))
        body.append(row(*spans))
    body.extend([
        [],
        row((clip_text(" Up/Dn move  1-6/Space toggle  a all  Shift+S save", inner, g), "dim")),
    ])
    return box(row((" RIGTOP PANELS ", "brand")), row((" v or Esc to close ", "dim")), body, mw, "border_focus", g)


def _focus_key_label(state):
    n = len(state.cards)
    if n <= 1:
        return None
    hi = min(9, n - 1)
    return f"0-{hi}"


def render_footer(state, w, g):
    v = state.view
    if v.editing:
        return fit([(f" Find /{v.query}_   Enter apply   Esc clear", "keys")], w, "keys")
    if v.menu:
        items = [("Up/Dn", "move"), ("1-6/Space", "toggle"), ("a", "all"), ("Shift+S", "save")]
        pinned = [("v/Esc", "close"), ("q", "quit")]
    elif v.processes:
        items = [("p", "close"), ("v", "panels"), ("a/c/m/v/g/P", "sort"), ("r", "rev"), ("x", "cmd"), ("/", "find")]
        pinned = [("?", "help"), ("q", "quit")]
    elif v.charts:
        mlabel = GRAPHS[v.graph % len(GRAPHS)][1].replace("\u00b0", g.deg)
        items = [("h", "close"), ("m", f"metric:{mlabel}"), ("Up/Dn", "scroll"), ("v", "panels"), ("g", "GPU procs"), ("p", "SYS processes")]
        fk = _focus_key_label(state)
        if fk:
            items.insert(3, (fk, "focus"))
        pinned = [("?", "help"), ("q", "quit")]
    elif v.gpu_list:
        items = [("g", "close"), ("l", "layout"), ("v", "panels"), ("e", "peers"), ("f", "only#"), ("x", "cmd"), ("p", "SYS processes")]
        pinned = [("?", "help"), ("q", "quit")]
    else:
        pc = state.host.get("proc_count", len(state.host["processes"]))
        items = [
            ("l", LAYOUT_LABELS[v.layout].split()[0]),
            ("v", "panels"),
            ("h", "charts"),
            ("g", "GPU procs"),
            ("p", f"SYS processes({pc})" if w >= 145 else "SYS processes"),
            ("t", f"theme:{v.theme}" if w >= 145 else "theme"),
            ("u", "update"),
        ]
        fk = _focus_key_label(state)
        if fk:
            items.append((fk, "focus"))
        items.extend([
            ("i", "info"),
            ("S", "save"),
            ("Space", "pause"),
        ])
        pinned = [("?", "help"), ("q", "quit")]

    def _build_pinned(sep):
        out = []
        for idx, (key, label) in enumerate(pinned):
            out.append((key, "keycap"))
            tail = sep if idx < len(pinned) - 1 else " "
            out.append((f" {label}{tail}", "keys"))
        return out

    toast = state.active_toast()
    pin_2 = _build_pinned("  ")
    pin_w2 = text_width(plain(pin_2))
    right_t = ""
    if toast:
        toast_cap = max(10, w - pin_w2 - 14)
        right_t = f" {clip_text(toast, toast_cap, g)} "
    toast_w = text_width(right_t)

    # Use double-space separation when everything fits; otherwise tighten to single-space so key actions stay visible.
    total_double = 1 + sum(text_width(f"{k} {lbl}") for k, lbl in items) + max(0, len(items) - 1) * 2
    sep = "  " if total_double <= max(0, w - pin_w2 - toast_w - 1) else " "
    pin_spans = pin_2 if sep == "  " else _build_pinned(" ")
    pin_w = text_width(plain(pin_spans))

    if toast:
        toast_cap = max(10, w - pin_w - 14)
        right_t = f" {clip_text(toast, toast_cap, g)} "
        toast_w = text_width(right_t)

    spans = [(" ", "keys")]
    budget = max(0, w - pin_w - toast_w - 1)
    for idx, (key, label) in enumerate(items):
        cur_w = text_width(plain(spans))
        chunk_w = text_width(f"{key} {label}")
        if cur_w + chunk_w > budget:
            break
        spans.append((key, "keycap"))
        tail = sep if idx < len(items) - 1 else ""
        spans.append((f" {label}{tail}", "keys"))

    if toast_w:
        left_w = max(0, w - toast_w - pin_w)
        return fit(spans, left_w, "keys") + [(right_t, "brand")] + pin_spans
    return fit(spans, max(0, w - pin_w), "keys") + pin_spans


def render(state, w, h, glyphs=UNICODE, once=False, version="1.2.0"):
    """Render full terminal frame of exactly h lines, each of exact display width w."""
    g = glyphs
    state.gpu_hitboxes = []
    state.gpu_proc_box = None
    state.gpu_cards_overflow = False
    if w < 60 or h < 12:
        msg = f" RigTop needs >=60x12 (now {w}x{h}). q quit"
        lines = [fit(row((msg, "amber")), w)] + [[(" " * w, "plain")]] * max(0, h - 1)
        return lines[:h]
    if state.host is None:
        lines = [fit(row((" RIGTOP ", "brand"), (" Collecting telemetry...", "dim")), w)]
        lines += [[(" " * w, "plain")]] * max(0, h - 2)
        return lines + ([fit([(" q quit", "keys")], w, "keys")] if not once else [[(" " * w, "plain")]])

    v = state.view
    footer_h = 0 if once else 1
    usable_h = h - footer_h

    lines = [render_banner(state, w, g)]
    if v.show_ram:
        lines.extend(render_memory_band(state, w, g))
        if h >= 42 and not v.processes and w >= 96:
            lines.append([])

    body_h = max(1, usable_h - len(lines))
    n = len(state.cards)

    if v.processes:
        gpu_lines = render_gpu_section(state, w, max(4, n + 3), body_h, len(lines), g)
        lines.extend(gpu_lines)
        lines.append(render_cpu_line(state, w, g))
        rem = usable_h - len(lines)
        if rem >= 4:
            lines.extend(render_process_table(state, w, rem, g))
        else:
            lines.append(fit(row((" Enlarge window for process list", "amber")), w))
    elif v.charts:
        want_bot = v.show_summary or v.show_storage or v.show_gpu_procs
        tall_charts = w >= 76 and body_h >= n * 3 + 36
        if v.show_gpus:
            if tall_charts:
                gpu_max = max(6, n * 3 - 1)
                cpu_want = 5 if v.show_cpu else 0
                sum_want = 4 if want_bot else 0
            else:
                gpu_max = max(4, min(n + 3, max(4, body_h - 10)))
                cpu_want = (1 if body_h < 42 else 5) if v.show_cpu else 0
                sum_want = (3 if body_h >= 24 else (2 if body_h >= 18 else 0)) if want_bot else 0
            lines.extend(render_gpu_section(state, w, gpu_max, body_h, len(lines), g))
        else:
            cpu_want = (1 if body_h < 32 else 5) if v.show_cpu else 0
            sum_want = (3 if body_h >= 22 else 0) if want_bot else 0
        rem = max(0, usable_h - len(lines))
        chart_min = 7
        if rem >= chart_min + cpu_want + sum_want:
            chart_h = rem - cpu_want - sum_want
            if tall_charts and cpu_want:
                max_chart = min(35, max(18, chart_h))
                extra = max(0, chart_h - max_chart)
                chart_h = max_chart
                cpu_want += extra
        elif rem >= chart_min + (1 if cpu_want else 0):
            sum_want = 0
            cpu_want = 1 if (cpu_want and rem >= chart_min + 1) else 0
            chart_h = rem - cpu_want
        else:
            sum_want = 0
            cpu_want = 0
            chart_h = rem
        if chart_h >= 6:
            if tall_charts and chart_h >= 20:
                lines.append([])
                chart_h -= 1
            lines.extend(render_gpu_history_grid(state, w, chart_h, len(lines), g))
        elif chart_h >= 1:
            lines.append(fit(row((" Enlarge window for GPU history charts", "amber")), w))
        rem2 = max(0, usable_h - len(lines))
        if cpu_want >= 1 and rem2 > 0:
            use_cpu = min(cpu_want, max(1, rem2 - sum_want))
            lines.extend(render_cpu_section(state, w, use_cpu, g, boxed=use_cpu >= 6 and w >= 90))
        rem3 = max(0, usable_h - len(lines))
        if sum_want >= 2 and rem3 >= 2:
            lines.extend(_render_bottom_panels(state, w, rem3, len(lines), g, once=once))
    else:
        want_gpus = v.show_gpus
        want_cpu = v.show_cpu
        want_bot = v.show_summary or v.show_storage or v.show_gpu_procs
        if not (v.show_ram or want_gpus or want_cpu or want_bot or v.gpu_list):
            pad_top = max(0, (body_h - 3) // 2)
            lines.extend([[]] * pad_top)
            msg = "All panels hidden. Press v to open Panels menu (a = show all)."
            lines.append(fit(row((msg.center(w), "amber")), w))
        else:
            if v.gpu_list:
                cpu_min = (5 if body_h >= (n * 3 + 12) else 1) if want_cpu else 0
                sum_min = (3 if body_h >= (n * 3 + 10) else (2 if body_h >= 20 else 0)) if v.show_summary else 0
                dock_min = 8 if body_h >= 26 else (5 if body_h >= 18 else 3)
                gpu_max = max(5, body_h - cpu_min - sum_min - dock_min)
            else:
                cpu_min = (5 if body_h >= 18 else 1) if want_cpu else 0
                if want_bot:
                    if v.show_storage and not v.show_summary and not v.show_gpu_procs:
                        sum_min = 10 if body_h >= 24 else 0
                    elif v.show_gpu_procs and not v.show_summary and not v.show_storage:
                        sum_min = 6 if body_h >= 20 else 3
                    else:
                        sum_min = 3 if body_h >= 22 else (2 if body_h >= 16 else 0)
                else:
                    sum_min = 0
                gpu_max = max(5, body_h - cpu_min - sum_min)

            if want_gpus:
                eff_body = body_h if (want_cpu or want_bot or v.gpu_list) else (body_h + 10)
                gpu_lines = render_gpu_section(state, w, gpu_max, eff_body, len(lines), g)
                lines.extend(gpu_lines)

            rem = max(0, usable_h - len(lines))
            if v.gpu_list:
                sum_h = (3 if rem >= 11 else (2 if rem >= 7 else 0)) if v.show_summary else 0
                avail = rem - sum_h
                if want_cpu:
                    if avail >= 14:
                        cpu_h = 6 if (avail >= 16 and w >= 90) else 5
                        dock_h = max(8, avail - cpu_h)
                    elif avail >= 5:
                        cpu_h = 1
                        dock_h = avail - 1
                    else:
                        cpu_h = 1
                        dock_h = max(0, avail - 1)
                    lines.extend(render_cpu_section(state, w, cpu_h, g, boxed=cpu_h >= 6 and w >= 90))
                else:
                    dock_h = avail
                if dock_h >= 3:
                    lines.extend(render_gpu_process_dock(state, w, dock_h, g))
                if sum_h >= 2:
                    lines.extend(render_summary_band(state, w, sum_h, g, once=once))
            else:
                if want_cpu and want_bot:
                    if rem >= 12 and w >= 96:
                        sum_h = 8 if rem >= 18 else 6
                        cpu_h = min(10, rem - sum_h)
                    elif rem >= 9:
                        sum_h = 4
                        cpu_h = rem - sum_h
                    elif rem >= 8:
                        sum_h = 3
                        cpu_h = rem - sum_h
                    elif rem >= 4:
                        sum_h = 2
                        cpu_h = rem - sum_h
                    else:
                        sum_h = 0
                        cpu_h = rem
                elif want_cpu:
                    cpu_h = min(10, rem) if want_gpus else rem
                    sum_h = 0
                elif want_bot:
                    cpu_h = 0
                    sum_h = rem
                else:
                    cpu_h = sum_h = 0

                cpu_boxed = cpu_h >= 6 and w >= 90
                if cpu_h >= 1:
                    lines.extend(render_cpu_section(state, w, cpu_h, g, boxed=cpu_boxed))
                rem_sum = max(0, usable_h - len(lines))
                if rem_sum >= 2 and sum_h >= 2:
                    lines.extend(_render_bottom_panels(state, w, rem_sum, len(lines), g, once=once))

    frame = [fit(line, w) for line in lines[:usable_h]]
    while len(frame) < usable_h:
        frame.append([(" " * w, "plain")])
    if not once:
        frame.append(render_footer(state, w, g))

    if v.menu and w >= 40 and h >= 14:
        modal = render_panels_modal(state, w, h, g)
        frame = overlay_centered(frame, modal, w, h)
    elif v.help and w >= 40 and h >= 18:
        modal = render_help_modal(w, g, version=version)
        frame = overlay_centered(frame, modal, w, h)
    return frame
