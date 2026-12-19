"""Responsive terminal dashboard composer: banner, RAM, GPUs, CPU, 8-stat summary, procs."""

from math import ceil

from gpu_view import render_gpu_history_grid, render_gpu_section, resolve_gpu_layout
from host import combined_processes
from state import GRAPHS, LAYOUT_LABELS, SECTIONS, SORT
from widgets import (
    GIB,
    MIB,
    UNICODE,
    box,
    box_bottom,
    box_top,
    bps_str,
    cap_str,
    clip_text,
    fit,
    gib,
    hbox,
    meter,
    multi_trace,
    number,
    overlay_centered,
    plain,
    pressure_tone,
    rate,
    row,
    size,
    span_ids,
    split_widths,
    stacked_bar,
    temp_tone,
    uptime_str,
)


def short_cpu_name(model):
    text = model.removeprefix("AMD Ryzen ").removeprefix("Intel(R) Core(TM) ")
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
    left = row((" RIGTOP ", "brand"), (" " + state.hostname[:14], "bold"))
    if state.note:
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
        if len(watts) == n and watts:
            tot_w = sum(watts)
            if len(limits) == n and sum(limits) and w >= 108:
                w_pct = 100.0 * tot_w / sum(limits)
                left += row(("  ", "plain"), (f"{tot_w:.0f}", pressure_tone(w_pct, "bold", 90, 100, strict_crit=True)),
                            (f"/{sum(limits):.0f}W", "dim"))
            else:
                left += row((f"  {tot_w:.0f}W", "bold"))
        if n and w >= 72:
            left += row((f"  VRM {sensors}/{n}", "gold" if sensors else "dim"))
            if hot_v is not None:
                left += row((" ", "plain"), (f"{hot_v['junction']:.0f}{g.deg}", temp_tone(hot_v["junction"], "vram")),
                            (f"#{hot_v['index']}", "dim"))
        if n and w >= 136 and hot_c is not None:
            left += row(("  Core ", "dim"), (f"{hot_c['core']:.0f}{g.deg}", temp_tone(hot_c["core"], "core")),
                        (f"#{hot_c['index']}", "dim"))

        cpu = short_cpu_name(host["model"])
        up = uptime_str(host.get("uptime"))
        extra = f" {g.v} {cpu}" + (f"  {up}" if up and w >= 140 else "")
        right_len = 10 + (10 if state.view.paused else 0)
        if len(plain(left)) + len(extra) + right_len <= w:
            left += row((f" {g.v} ", "border"), (cpu, "violet"))
            if up and w >= 140:
                left += row((f"  {up}", "dim"))

    right = []
    if state.view.paused:
        right += row((" PAUSED ", "badge_warn"), (" ", "plain"))
    right += row((f"{state.clock} ", "dim"))
    return fit(left, max(1, w - len(plain(right)))) + right


def render_memory_band(state, w, g):
    """Fixed-height System RAM, Swap, and DIMM panel (4 rows at w>=96, 2 rows below)."""
    host = state.host
    mem, swap = host["ram"], host["swap"]
    total = mem.total or 1
    used_b = max(0, mem.total - mem.available)
    free_b = max(0, mem.free)
    reclaim_b = max(0, mem.available - free_b)
    cache_b = getattr(mem, "cached", 0) + getattr(mem, "buffers", 0)
    used_pct = 100.0 * used_b / total
    cache_pct = 100.0 * cache_b / total
    swap_pct = 100.0 * swap.used / swap.total if swap.total else None

    dimms = host["dimms"]
    d_names = _dimm_labels(dimms)
    ecc = host.get("ecc")

    if w < 96:
        u_txt, t_txt, c_txt = gib(used_b, g), gib(mem.total, g), gib(cache_b, g)
        a_txt = gib(mem.available, g)
        prefix = row((" RAM ", "brand"), (f" {used_pct:4.1f}% ", pressure_tone(used_pct, "aqua", 85, 95)))
        if w >= 76:
            suffix = row((f" {u_txt}/{t_txt} GB ", "bold"), (f"C:{c_txt} GB ", "teal"), (f"A:{a_txt} GB ", "dim"))
        else:
            suffix = row((f" {u_txt}/{t_txt} GB ", "bold"), (f"C:{c_txt} GB ", "teal"))
        bar_w = max(2, w - len(plain(prefix)) - len(plain(suffix)))
        line1 = fit(prefix + stacked_bar([
            (used_b / total, g.seg_used, pressure_tone(used_pct, "aqua", 85, 95)),
            (reclaim_b / total, g.seg_cache, "teal"),
        ], bar_w, g) + suffix, w)

        sw = row((" Swap ", "dim"), (f"{gib(swap.used, g)}/{gib(swap.total, g)} GB", "blue"), ("  ", "plain"))
        if dimms:
            sw += row(("DIMM ", "dim"))
            for name, val, stale in dimms[:8]:
                t_str = f"{'~' if stale else ''}{val:.0f}{g.deg}" if val is not None else g.missing
                short_n = name.split("-")[-1].lstrip("0")
                sw += row((f"{short_n}:", "dim"), (t_str + " ", temp_tone(val, "dimm")))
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
    u_s, c_s, a_s = gib(used_b, g), gib(cache_b, g), gib(mem.available, g)
    legend_candidates = [
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f" ({used_pct:.1f}%)", u_tone),
            (f"   {g.swatch_cache} ", "teal"), ("Cache ", "dim"), (f"{c_s} GB", "teal"),
            (f" ({cache_pct:.0f}%)", "dim"),
            (f"   {g.swatch_free} ", "dim"), ("Avail ", "dim"), (f"{a_s} GB", "plain"),
        ),
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f" ({used_pct:.1f}%)", u_tone),
            (f"  {g.swatch_cache} ", "teal"), ("Cache ", "dim"), (f"{c_s} GB", "teal"),
            (f"  {g.swatch_free} ", "dim"), ("Avail ", "dim"), (f"{a_s} GB", "dim"),
        ),
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f" ({used_pct:.1f}%)", u_tone),
            (f" {g.swatch_cache} ", "teal"), ("Cache ", "dim"), (f"{c_s} GB", "teal"),
            (f" {g.swatch_free} ", "dim"), ("Avail ", "dim"), (f"{a_s} GB", "dim"),
        ),
        row(
            (f" {g.swatch_used} ", u_tone), ("Used ", "dim"), (f"{u_s} GB", "bold"),
            (f"  {g.swatch_cache} ", "teal"), ("Cache ", "dim"), (f"{c_s} GB", "teal"),
            (f"  {g.swatch_free} ", "dim"), ("Avail ", "dim"), (f"{a_s} GB", "dim"),
        ),
        row(
            (f" {g.swatch_used}", u_tone), (f" {u_s} GB ({used_pct:.1f}%)", "bold"),
            (f"  {g.swatch_cache}", "teal"), (f" {c_s} GB", "teal"),
            (f"  {g.swatch_free}", "dim"), (f" {a_s} GB", "dim"),
        ),
    ]
    legend = next((cand for cand in legend_candidates if len(plain(cand)) <= r_inner), legend_candidates[-1])
    ram_bar = row(" ") + stacked_bar([
        (used_b / total, g.seg_used, u_tone),
        (reclaim_b / total, g.seg_cache, "teal"),
    ], max(4, r_inner - 2), g) + row(" ")
    ram_box = box(ram_title, ram_right, [legend, ram_bar], ram_w, "border", g)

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
    d_right = row((f" pk {max(valid_d):.0f}{g.deg} ", temp_tone(max(valid_d), "dimm"))) if valid_d else []
    d_inner = dimm_w - 2
    if not dimms:
        d_body = [row((" No DIMM sensors", "dim")), row((" exposed by kernel", "dim"))]
    elif len(dimms) <= 4:
        cw = max(1, d_inner // len(dimms))
        l1, l2 = [], []
        for name, (_, val, stale) in zip(d_names, dimms):
            l1.append((clip_text(name, cw, g).center(cw), "dim"))
            txt = f"{'~' if stale else ''}{val:.1f}{g.deg}" if val is not None else g.missing
            l2.append((txt.center(cw), temp_tone(val, "dimm")))
        d_body = [l1, l2]
    else:
        per_row = ceil(len(dimms) / 2)
        cw = max(1, d_inner // per_row)
        d_body = []
        for start in (0, per_row):
            ln = []
            for name, (_, val, stale) in list(zip(d_names, dimms))[start:start + per_row]:
                t_txt = f"{'~' if stale else ''}{val:.0f}{g.deg}" if val is not None else g.missing
                short_n = name[-2:]
                if cw >= 8:
                    ln.append((f"{short_n}:", "dim"))
                    ln.append((t_txt.ljust(cw - 3), temp_tone(val, "dimm")))
                else:
                    ln.append((t_txt.center(cw), temp_tone(val, "dimm")))
            d_body.append(ln)
    dimm_box = box(d_title, d_right, d_body, dimm_w, "border", g)
    return hbox([ram_box, swap_box, dimm_box], [ram_w, swap_w, dimm_w], gap=1, total_width=w)


def _cpu_header_spans(state, g, compact=False):
    host = state.host
    bd = host.get("breakdown") or {}
    freqs = host.get("freqs") or []
    temps = host["temps"]
    p_lbl, p_val = temps["primary"]
    pk_lbl, pk_val = temps["peak"]
    loadavg = host.get("loadavg")

    left = row((" CPU ", "violet_bold"), (f"{host['cpu']:4.1f}% ", "bold"))
    if not compact and bd:
        left += row((f"usr {bd['user']:.0f}% sys {bd['system']:.0f}% iow {bd['iowait']:.0f}% ", "dim"))
    if freqs:
        avg_f = sum(freqs) / len(freqs) / 1000.0
        max_f = max(freqs) / 1000.0
        left += row((f"{g.dot} {avg_f:.2f}/{max_f:.2f} GHz ", "blue"))
    if loadavg and not compact:
        left += row((f"{g.dot} load {loadavg[0]:.1f} {loadavg[1]:.1f} {loadavg[2]:.1f} ", "dim"))

    right = row((f" {p_lbl} ", "dim"), (number(p_val, 1, g.deg + "C", g), temp_tone(p_val, "cpu")))
    if pk_val is not None and pk_lbl != p_lbl and (p_val is None or pk_val >= p_val + 0.5 or not compact):
        right += row((f" {g.dot} {pk_lbl} ", "dim"), (number(pk_val, 1, g.deg, g), temp_tone(pk_val, "cpu")))
    right.append((" ", "plain"))
    return left, right


def render_cpu_line(state, w, g):
    host = state.host
    left, right = _cpu_header_spans(state, g, compact=w < 105)
    bw = max(0, w - len(plain(left)) - len(plain(right)) - 2)
    if bw >= 6:
        return fit(left + row(" ") + meter(host["cpu"], bw, "violet", g) + row(" ") + right, w)
    gap = max(1, w - len(plain(left)) - len(plain(right)))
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
    else:
        rows = min(thread_rows, max(1, ceil(n / max(1, inner // 10))))
    cols = max(1, ceil(n / rows))
    cw = max(4, inner // cols)
    ghz_mode = state.view.threads_ghz
    show_both = len(freqs) == n and cw >= 18 and not ghz_mode

    body = []
    for start in range(0, n, cols):
        line = []
        for idx in range(start, min(n, start + cols)):
            load = loads[idx]
            fq = f"{freqs[idx] / 1000.0:.2f}" if len(freqs) == n else g.missing
            sep = " " if idx == start else g.v
            if cw < 9:
                line.append((f"{load:2.0f}%".rjust(cw), "violet"))
                continue
            ident = f"{sep} {idx:02d} " if (cw >= 13 and not (show_both and cw == 18)) else f"{sep}{idx:02d} "
            val_txt = fq if ghz_mode else f"{load:3.0f}%"
            val_tone = "blue" if ghz_mode else "plain"
            if show_both:
                clock_txt = f" {fq} GHz " if cw >= 26 else f" {fq} "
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
    if w >= 80:
        return [box_top(left, right, w, "border", g)] + [
            [(g.v, "border")] + fit(b, w - 2) + [(g.v, "border")] for b in body
        ]
    return [render_cpu_line(state, w, g)] + body


def render_summary_band(state, w, budget, g, once=False):
    """All 8 rig-wide outlier & average metrics in a 2x4 grid, scaling smoothly with height.

    Top row:    GPU avg | VRAM used | CPU load | RAM used (auto-zoomed scale)
    Bottom row: Core max (#id) | VRAM max (#id) | CPU temp (CCD) | Power / cap
    """
    if budget < 2:
        return []
    hist = state.history
    cards = state.cards
    host = state.host
    times = hist["time"]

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

    # (label, short_label, value_text, outlier_tag, tone)
    items = [
        ("GPU avg", "GPU", number(gpu_avg, 1, "%", g), "", "mint"),
        ("VRAM used", "VRAM", number(vram_pct, 1, "%", g), "", pressure_tone(vram_pct, "blue", 90, 98)),
        ("CPU load", "CPU", number(cpu_pct, 1, "%", g), "", "violet"),
        ("RAM used", "RAM", number(ram_pct, 1, "%", g), "", pressure_tone(ram_pct, "aqua", 85, 95)),
        ("Core max", "Core^", number(c_max, 0, g.deg + "C", g), f"#{hot_c['index']}" if hot_c else "", temp_tone(c_max, "core")),
        ("VRAM max", "VRM^", number(v_max, 0, g.deg + "C", g), f"#{hot_v['index']}" if hot_v else "", temp_tone(v_max, "vram")),
        ("CPU temp", f"CPU{g.deg}", number(ct_val, 0, g.deg + "C", g), ct_tag, temp_tone(ct_val, "cpu")),
        ("Power / cap", "Pwr%", number(pwr_pct, 1, "%", g), "", pressure_tone(pwr_pct, "mint", 94, 100, strict_crit=True)),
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
    if budget >= 4:
        return [box_top(tl, [], w, "border", g),
                [(g.v, "border")] + fit(body[0], inner) + [(g.v, "border")],
                [(g.v, "border")] + fit(body[1], inner) + [(g.v, "border")],
                box_bottom(w, "border", g)]
    return [box_top(tl, [], w, "border", g),
            [(g.v, "border")] + fit(body[0], inner) + [(g.v, "border")],
            [(g.v, "border")] + fit(body[1], inner) + [(g.v, "border")]]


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
         ("Core max", number(c_max, 0, deg_c, g), f"#{hot_c['index']}" if hot_c else "", temp_tone(c_max, "core"))),
        (("VRAM used", number(vram_pct, 1, "%", g), "", pressure_tone(vram_pct, "blue", 90, 98)),
         ("VRAM max", number(v_max, 0, deg_c, g), f"#{hot_v['index']}" if hot_v else "", temp_tone(v_max, "vram"))),
        (("CPU load", number(cpu_pct, 1, "%", g), "", "violet"),
         ("CPU temp", number(ct_val, 0, deg_c, g), ct_tag, temp_tone(ct_val, "cpu"))),
        (("RAM used", number(ram_pct, 1, "%", g), "", pressure_tone(ram_pct, "aqua", 85, 95)),
         ("Power / cap", number(pwr_pct, 1, "%", g), "", pressure_tone(pwr_pct, "mint", 94, 100, strict_crit=True))),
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
        ed_txt = f"{err_c}/{drp_c}"
        ed_tone = "crit" if err_c > 0 else ("amber" if drp_c > 0 else "dim")
    else:
        ed_txt, ed_tone = g.missing, "dim"

    s_rows = [
        (("Disk used", cap_str(d_used, g), "", "blue" if d_used is not None else "dim"),
         ("Disk free", cap_str(d_free, g), "", "plain" if d_free is not None else "dim")),
        (("Fullest", number(full_p, 0, "%", g), full_m if full_p is not None else "", pressure_tone(full_p, "plain", 85, 95)),
         ("NVMe max", number(nvme_t, 0, deg_c, g), "", temp_tone(nvme_t, "nvme"))),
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
         ("Net err/drp", ed_txt, "", ed_tone)),
    ]

    inner = max(20, w - 2)
    col_l = (inner - 1) // 2
    col_r = inner - 1 - col_l

    def _cell(lbl, val, tag, tone, cw):
        r_txt = f"{val} {tag}".rstrip()
        name = lbl if len(lbl) + len(r_txt) + 3 <= cw else lbl.replace(" / ", "/").replace("err/drp", "err")
        gap = max(1, cw - len(name) - len(r_txt) - 2)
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
    """Stack enabled left-bottom boxes (RIG AVERAGES & OUTLIERS + STORAGE & NETWORK)."""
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
    """Render any enabled combination of summary, storage/network, and persistent GPU procs."""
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


def render_gpu_process_dock(state, w, budget, g, compact=False):
    """nvidia-smi-style bottom GPU process dock (compact=True for side-by-side persistent pane)."""
    v = state.view
    procs = combined_processes(state.host["processes"], state.cards, expand=True)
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
        if compact:
            st = f" {g.up}{g.down} {first + 1}-{last}/{count}  g: expand " if count > last - first else " g: expand "
        else:
            st = f" {first + 1}-{last} of {count} "
            if count > last - first:
                st = f" {g.up}{g.down} scroll " + st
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
            return row((f" GPU      PID  TYPE  {'PROCESS':<{name_w}}  {'USER':<9}  {'SM%':>4}  {'VRAM MiB':>8}", "dim"))
        is_peer = bool(p.get("peer"))
        is_foc = focus is not None and p["devices"][0] == focus["index"]
        raw_name = p["cmdline"] if v.cmdline else p["label"]
        if is_peer and not raw_name.endswith("[peer]"):
            raw_name = f"{raw_name} [peer]"
        txt = clip_text(raw_name, name_w, g)
        if compact:
            vb = p["vram"]
            if vb is None:
                mem = g.missing
            elif vb >= GIB:
                mem = f"{gib(vb, g)} GB"
            else:
                mem = f"{vb / MIB:.0f} MB"
        else:
            mem = number(p["vram"] / MIB, 0, "", g) if p["vram"] is not None else g.missing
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
                    txt = str(val) + (" [peer]" if p.get("peer") else "")
                    tone = "peer" if p.get("peer") else "bold"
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


def render_help_modal(w, g):
    mw = min(w - 4, 78)
    inner = mw - 2
    entries = [
        ("VIEWS & LAYOUT", [
            ("v", "Open Panels menu (toggle sections on/off)"),
            ("l", "Cycle GPU layout (Auto/Expanded/Compact/3x3/2-Col)"),
            ("g / G", "Toggle / expand nvidia-smi GPU process dock"),
            ("p / Tab", "Toggle full system process table"),
            ("Space", "Pause / resume live telemetry updates"),
            ("Esc", "Close active overlay / unwind focus"),
        ]),
        ("GPU & TELEMETRY", [
            ("Left / Right", "Focus GPU (highlights card + NVLink partner)"),
            ("0 - 9", "Quick-focus GPU by index (repeat for All)"),
            ("i", "Toggle detail (RX/TX, E/D, PCI bus, UUID, Src)"),
            ("h", "Toggle scrollable per-GPU history chart grid"),
            ("m / H", "Cycle history chart metric (Load/VRAM/MC/Temp/...)"),
            ("t", "Toggle GHz view in narrow CPU thread cells"),
            ("e / f", "Hide [peer] rows / filter dock to focused GPU"),
            ("Shift+R", "Reset session peak VRAM temp and power"),
        ]),
        ("PROCESSES & APP", [
            ("a c m v g P", "Sort (Auto/CPU/RAM/VRAM/GPU/PID asc) in procs"),
            ("r", "Reverse active sort direction"),
            ("x", "Toggle full redacted /proc/<pid>/cmdline"),
            ("/", "Filter processes by name, cmdline, user, PID"),
            ("Up/Dn PgUp/Dn", "Scroll active list or GPU rows"),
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
    return box(row((" RIGTOP HELP ", "brand")), row((" ? or Esc to close ", "dim")), body, mw, "border_focus", g)


def render_panels_modal(state, w, g):
    mw = min(w - 4, 62)
    inner = mw - 2
    v = state.view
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
        body.append(row(
            (ptr, "aqua_bold" if sel else "plain"),
            (chk, chk_tone),
            (f" {idx + 1}  ", "keycap" if sel else "dim"),
            (clip_text(label, max(8, inner - 12), g), lbl_tone),
        ))
    body.extend([
        [],
        row((clip_text(" 1-6/Space: toggle   a: show all   S: save default", inner, g), "dim")),
    ])
    return box(row((" RIGTOP PANELS ", "brand")), row((" v or Esc to close ", "dim")), body, mw, "border_focus", g)


def render_footer(state, w, g):
    v = state.view
    if v.editing:
        return fit([(f" Find /{v.query}_   Enter apply   Esc clear", "keys")], w, "keys")
    if v.menu:
        items = [("1-6", "toggle"), ("Space", "toggle"), ("a", "show all"), ("S", "save"), ("v/Esc", "close"), ("q", "quit")]
    elif v.processes:
        items = [("p", "close"), ("a/c/m/v/g/P", "sort"), ("r", "rev"), ("x", "cmd"), ("/", "find"), ("?", "help"), ("q", "quit")]
    elif v.charts:
        mlabel = GRAPHS[v.graph % len(GRAPHS)][1].replace("°", g.deg)
        items = [("h", "close"), ("m", f"metric:{mlabel}"), ("Up/Dn", "scroll"), ("0-8", "focus"), ("v", "panels"), ("g", "GPU procs"), ("p", "SYS processes"), ("?", "help"), ("q", "quit")]
    elif v.gpu_list:
        items = [("g", "close"), ("l", "layout"), ("v", "panels"), ("e", "peers"), ("f", "only#"), ("x", "cmd"), ("p", "SYS processes"), ("?", "help"), ("q", "quit")]
    else:
        pc = state.host.get("proc_count", len(state.host["processes"]))
        items = [
            ("l", LAYOUT_LABELS[v.layout].split()[0]),
            ("v", "panels"),
            ("h", "charts"),
            ("g", "GPU procs"),
            ("p", f"SYS processes({pc})" if w >= 122 else "SYS processes"),
            ("0-8", "focus"),
            ("i", "info"),
            ("Space", "pause"),
            ("S", "save"),
            ("?", "help"),
            ("q", "quit"),
        ]
    spans = [(" ", "keys")]
    for key, label in items:
        chunk = f"{key} {label}  "
        if len(plain(spans)) + len(chunk.rstrip()) > w - 1:
            break
        spans.append((key, "keycap"))
        spans.append((f" {label}  ", "keys"))
    toast = state.active_toast()
    if toast:
        right = f" {toast} "
        if len(plain(spans)) + len(right) <= w:
            spans = fit(spans, w - len(right), "keys") + [(right, "brand")]
    return fit(spans, w, "keys")


def render(state, w, h, glyphs=UNICODE, once=False):
    """Render full terminal frame of exactly h lines, each of exact width w."""
    g = glyphs
    state.gpu_hitboxes = []
    state.gpu_proc_box = None
    state.gpu_cards_overflow = False
    state.chart_span = 0.0
    if w < 60 or h < 12:
        msg = f" RigTop needs >=60x12 (now {w}x{h}). q quit"
        lines = [fit(row((msg, "amber")), w)] + [[(" " * w, "plain")]] * max(0, h - 1)
        return lines[:h]
    if state.host is None:
        lines = [fit(row((" RIGTOP ", "brand"), (" Collecting telemetry...", "dim")), w)]
        lines += [[(" " * w, "plain")]] * max(0, h - 2)
        return lines + [fit([(" q quit", "keys")], w, "keys")]

    v = state.view
    lines = [render_banner(state, w, g)]
    if v.show_ram:
        lines.extend(render_memory_band(state, w, g))
        if h >= 42 and not v.processes and w >= 96:
            lines.append([])

    body_h = max(1, h - len(lines) - 1)
    n = len(state.cards)

    if v.processes:
        gpu_lines = render_gpu_section(state, w, max(4, n + 3), body_h, len(lines), g)
        lines.extend(gpu_lines)
        lines.append(render_cpu_line(state, w, g))
        rem = h - 1 - len(lines)
        if rem >= 4:
            lines.extend(render_process_table(state, w, rem, g))
        else:
            lines.append(fit(row((" Enlarge window for process list", "amber")), w))
    elif v.charts:
        tall_charts = w >= 76 and body_h >= n * 3 + 36
        if tall_charts:
            gpu_max = max(6, n * 3 - 1)
            cpu_want = 5
            sum_want = 4
        else:
            gpu_max = max(4, min(n + 3, max(4, body_h - 10)))
            cpu_want = 1 if body_h < 42 else 5
            sum_want = 3 if body_h >= 24 else (2 if body_h >= 18 else 0)
        lines.extend(render_gpu_section(state, w, gpu_max, body_h, len(lines), g))
        rem = max(0, h - 1 - len(lines))
        chart_min = 7
        if rem >= chart_min + cpu_want + sum_want:
            chart_h = rem - cpu_want - sum_want
            if tall_charts:
                max_chart = min(35, max(18, chart_h))
                extra = max(0, chart_h - max_chart)
                chart_h = max_chart
                cpu_want += extra
        elif rem >= chart_min + 1:
            sum_want = 0
            cpu_want = 1 if rem >= chart_min + 1 else 0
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
        rem2 = max(0, h - 1 - len(lines))
        if cpu_want >= 1 and rem2 > 0:
            use_cpu = min(cpu_want, max(1, rem2 - sum_want))
            lines.extend(render_cpu_section(state, w, use_cpu, g, boxed=use_cpu >= 6 and w >= 90))
        rem3 = max(0, h - 1 - len(lines))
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
                dock_min = 5 if body_h >= 18 else 3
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

            rem = max(0, h - 1 - len(lines))
            if v.gpu_list:
                sum_h = (3 if rem >= 11 else (2 if rem >= 7 else 0)) if v.show_summary else 0
                avail = rem - sum_h
                if want_cpu:
                    if avail >= 11:
                        cpu_h = 6 if (avail >= 13 and w >= 90) else 5
                        dock_h = max(5, avail - cpu_h)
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
                rem_sum = max(0, h - 1 - len(lines))
                if rem_sum >= 2 and sum_h >= 2:
                    lines.extend(_render_bottom_panels(state, w, rem_sum, len(lines), g, once=once))

    frame = [fit(line, w) for line in lines[:h - 1]]
    while len(frame) < h - 1:
        frame.append([(" " * w, "plain")])
    frame.append(render_footer(state, w, g))

    if v.menu and w >= 40 and h >= 14:
        modal = render_panels_modal(state, w, g)
        frame = overlay_centered(frame, modal, w, h)
    elif v.help and w >= 40 and h >= 18:
        modal = render_help_modal(w, g)
        frame = overlay_centered(frame, modal, w, h)
    return frame
