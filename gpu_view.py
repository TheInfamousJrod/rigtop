"""GPU section renderers: default 1-GPU-per-row (nvtop-style) plus optional layouts."""

from math import ceil

from state import GRAPHS, LAYOUT_LABELS
from widgets import (
    GIB,
    block_meter,
    box,
    clip_text,
    fit,
    gib,
    hbox,
    meter,
    multi_trace,
    number,
    plain,
    pressure_tone,
    rate_pair,
    row,
    split_widths,
    temp_pill,
    temp_tone,
)


def short_gpu_name(name, compact=False):
    text = (name or "GPU").removeprefix("NVIDIA ").removeprefix("GeForce ")
    text = text.removeprefix("AMD ").removeprefix("Intel ")
    text = text.replace(" Workstation Edition", "").replace(" Graphics", "").replace(" Ti", "Ti")
    if compact:
        text = text.removeprefix("RTX ").removeprefix("GTX ").removeprefix("Radeon ")
    return text


def nvlink_label(card, g):
    links = card.get("nvlink", 0)
    if links <= 0:
        return ""
    peers = card.get("nvlink_peers") or []
    if peers:
        target = ",".join(str(p) for p in peers[:3])
        if len(peers) > 3:
            target += "+"
        return f"NV{links}{g.link}{target}"
    if card.get("nvlink_switch"):
        return f"NV{links}{g.link}SW"
    return f"NV{links}"


def is_nvlink_partner(card, focused_card):
    if focused_card is None or focused_card["id"] == card["id"]:
        return False
    return focused_card["index"] in (card.get("nvlink_peers") or ())


def nvlink_badge(card, focused_card, g):
    lbl = nvlink_label(card, g)
    if not lbl:
        return []
    tone = "badge_nv_focus" if is_nvlink_partner(card, focused_card) else "badge_nv"
    return [(f" {lbl} ", tone)]


def _throttle_badge(card):
    throttle = card.get("throttle") or []
    if not throttle:
        return []
    flag = throttle[0]
    tone = "badge_crit" if flag in ("THM", "HWT", "HWP") else "badge_warn"
    return [(f" {flag} ", tone)]


def _card_badges(card, focused_card, g, include_nv=True):
    spans = []
    if include_nv:
        spans.extend(nvlink_badge(card, focused_card, g))
    pstate = card.get("pstate")
    if pstate is not None:
        spans.append((f" P{pstate}", "dim"))
    tb = _throttle_badge(card)
    if tb:
        spans.append((" ", "plain"))
        spans.extend(tb)
    if spans:
        spans.append((" ", "plain"))
    return spans


def _accent_tone(card, focused, partner):
    if focused or partner:
        return "aqua_bold"
    throttle = card.get("throttle") or []
    if any(t in ("THM", "HWT", "HWP") for t in throttle):
        return "crit"
    junc = card.get("junction")
    core = card.get("core")
    if (junc is not None and junc >= 92) or (core is not None and core >= 82):
        return "crit"
    if (junc is not None and junc >= 84) or (core is not None and core >= 70):
        return "orange"
    if "PWR" in throttle or (junc is not None and junc >= 72):
        return "amber"
    if (card.get("gpu") or 0) > 0:
        return "mint"
    return "border"


def _thermal_zone_width(w):
    if w >= 138:
        return 30
    if w >= 102:
        return 26
    if w >= 80:
        return 21
    return 15


def _thermal_block(card, pk_j, inner_w, row_count, g):
    """Prominent right-hand CORE and VRAM temperature panel (1..4 rows)."""
    core = card.get("core")
    junc = card.get("junction")
    hot = card.get("hotspot")
    slow = card.get("temp_slow")
    c_tone = temp_tone(core, "core")
    j_tone = temp_tone(junc, "vram")
    h_tone = temp_tone(hot, "hot")
    cp = temp_pill(core, "core")
    jp = temp_pill(junc, "vram")

    if inner_w >= 28:
        c_lbl = f" CORE {number(core, 0, g.deg + 'C', g):>4} "
        j_lbl = f" VRAM {number(junc, 0, g.deg + 'C', g):>4} "
        gap = 2
    elif inner_w >= 23:
        c_lbl = f" CORE {number(core, 0, g.deg, g):>3} "
        j_lbl = f" VRAM {number(junc, 0, g.deg, g):>3} "
        gap = 1
    elif inner_w >= 18:
        c_lbl = f" C {number(core, 0, g.deg, g):>3} "
        j_lbl = f" V {number(junc, 0, g.deg, g):>3} "
        gap = 2
    else:
        c_lbl = f"C{number(core, 0, g.deg, g):>3}"
        j_lbl = f"V{number(junc, 0, g.deg, g):>3}"
        gap = 1

    cw = len(c_lbl)
    jw = len(j_lbl)
    r1 = fit([(c_lbl, cp), (" " * gap, "plain"), (j_lbl, jp)], inner_w)
    if row_count == 1:
        return [r1]

    c_pct = min(100.0, core) if core is not None else None
    j_pct = junc * 100.0 / 120.0 if junc is not None else None

    if row_count == 2:
        if cw >= 10:
            h_txt = f"H{number(hot, 0, g.deg, g):>3}" if hot is not None else "    "
            p_txt = f"p{pk_j:>2.0f}{g.deg}" if pk_j is not None else "    "
            cb = meter(c_pct, max(2, cw - len(h_txt) - 1), c_tone, g)
            jb = meter(j_pct, max(2, jw - len(p_txt) - 1), j_tone, g)
            r2 = fit(cb + [(" " + h_txt, h_tone), (" " * gap, "plain")] + jb + [(" " + p_txt, temp_tone(pk_j, "vram") if pk_j is not None else "dim")], inner_w)
        else:
            r2 = fit(meter(c_pct, cw, c_tone, g) + [(" " * gap, "plain")] + meter(j_pct, jw, j_tone, g), inner_w)
        return [r1, r2]

    # 3 or 4 rows: full-width dedicated Core & VRAM bars on row 2, Hot & Peak on row 3.
    r2 = fit(meter(c_pct, cw, c_tone, g) + [(" " * gap, "plain")] + meter(j_pct, jw, j_tone, g), inner_w)
    if cw >= 10:
        h_cell = f"Hot  {number(hot, 0, g.deg, g):>4}" if hot is not None else f"Hot   {g.missing}"
        p_cell = f"Peak {pk_j:>3.0f}{g.deg}" if pk_j is not None else f"Peak  {g.missing}"
    else:
        h_cell = f"H:{number(hot, 0, g.deg, g)}"
        p_cell = f"P:{pk_j:.0f}{g.deg}" if pk_j is not None else f"P:{g.missing}"
    r3 = fit([(h_cell.ljust(cw), h_tone), (" " * gap, "plain"),
              (p_cell.ljust(jw), temp_tone(pk_j, "vram") if pk_j is not None else "dim")], inner_w)
    if row_count == 3:
        return [r1, r2, r3]

    s_cell = f"Slow {slow}{g.deg}" if slow is not None else ""
    src_cell = f"Src {card.get('source') or 'n/a'}"
    r4 = fit([(s_cell.ljust(cw), "dim"), (" " * gap, "plain"), (src_cell.ljust(jw), "gold" if card.get("source") else "dim")], inner_w)
    if row_count >= 5:
        r2_thick = fit(block_meter(c_pct, cw, c_tone, g) + [(" " * gap, "plain")] + block_meter(j_pct, jw, j_tone, g), inner_w)
        return [r1, r2_thick, [], r3, r4]
    return [r1, r2, r3, r4]


def _gpu_row_band(state, card, w, row_h, id_w, therm_w, focused_card, g):
    """Render one full-width 1-GPU-per-row band (row_h in 2..4) with left accent stripe."""
    focused = focused_card is not None and focused_card["id"] == card["id"]
    partner = is_nvlink_partner(card, focused_card)
    acc = _accent_tone(card, focused, partner)
    sep_w = 3  # " │ "
    mid_w = max(24, w - 1 - id_w - sep_w - therm_w)

    ptr = g.pointer if focused else " "
    use_long = w >= 134 and id_w >= 23
    mdl = short_gpu_name(card["name"], compact=not use_long)
    nv_b = nvlink_badge(card, focused_card, g)
    id_r1 = row((f"{ptr}{card['index']} {mdl} ", "aqua_bold" if focused else "bold")) + nv_b
    if len(plain(id_r1)) > id_w - 1:
        mdl = short_gpu_name(card["name"], compact=True)
        id_r1 = row((f"{ptr}{card['index']} {mdl} ", "aqua_bold" if focused else "bold")) + nv_b

    pstate = f"P{card['pstate']}" if card.get("pstate") is not None else g.missing
    tb = _throttle_badge(card)
    fan_s = f"F:{number(card.get('fan'), 0, '%', g)}"
    rpm_val = card.get("fan_rpm")
    rpm_s = ""
    if rpm_val is not None:
        cand_rpm = f" ({rpm_val}rpm)"
        if len(f"  Fan {number(card.get('fan'), 0, '%', g)}{cand_rpm}") < id_w:
            rpm_s = cand_rpm
    bus = card.get("bus") or g.missing
    src = card.get("source") or "n/a"
    detail = state.view.detail

    gpu_p = card.get("gpu")
    fill_p = card.get("fill")
    used_s = gib(card.get("used"), g)
    tot_s = number(card["total"] / GIB, 0, "", g) if card.get("total") else g.missing
    watts = card.get("watts")
    limit = card.get("limit")
    w_pct = 100.0 * watts / limit if watts is not None and limit else None
    p_tone = pressure_tone(w_pct, "mint", 94, 100, strict_crit=True)
    m_tone = pressure_tone(fill_p, "blue", 90, 98)
    clk = f"{number(card.get('clock'), 0, '', g)}/{number(card.get('mclock'), 0, '', g)}"
    link = f"{card['gen']}{g.times}{card['width']}" if card.get("gen") and card.get("width") else g.missing
    rx_tx = rate_pair(card.get("rx"), card.get("tx"), g)
    mc_s = f"{number(card.get('mem'), 0, '%', g)}"
    ed_s = f"{number(card.get('enc'), 0, '', g)}/{number(card.get('dec'), 0, '', g)}"
    uid = (card.get("uuid") or g.missing).removeprefix("GPU-")[:8]

    pk_j = state.peaks.get((card["id"], "junction"))
    t_rows = _thermal_block(card, pk_j, therm_w, row_h, g)

    left_rows = [id_r1]
    mid_rows = []

    if row_h == 2:
        if detail:
            left_rows.append(row((f"  {bus}", "dim")))
        else:
            r2_id = row((f"  {pstate} ", "dim")) + tb + row((f" {fan_s}" if tb else f" {fan_s}", "dim"))
            left_rows.append(r2_id)

        # Middle row 1: side-by-side GPU + VRAM bars aligned to fixed columns across all GPUs.
        mem_gib = f"{used_s}/{tot_s} GB".rjust(11)
        gap_m = "   " if mid_w >= 58 else "  "
        fixed_r1 = 4 + 5 + len(gap_m) + 5 + 5 + 1 + len(mem_gib)
        avail_bars = max(4, mid_w - fixed_r1)
        gb = avail_bars // 2
        mb = avail_bars - gb
        mr1 = (row(("GPU ", "mint")) + meter(gpu_p, gb, "mint", g)
               + row((number(gpu_p, 0, "%", g).rjust(5), "mint"), (gap_m, "plain"), ("VRAM ", m_tone))
               + meter(fill_p, mb, m_tone, g)
               + row((number(fill_p, 0, "%", g).rjust(5), m_tone), (f" {mem_gib}", "plain")))
        mid_rows.append(mr1)

        # Middle row 2: fixed-width columns so clocks/MC/PCIe align vertically across all GPUs.
        if detail:
            mr2 = row((f"RX/TX {rx_tx:>13}", "plain"), (f"   E/D {ed_s:<5}", "dim"),
                      (f"   {fan_s}{rpm_s}", "plain"), ("   Src ", "dim"), (src, "gold" if card.get("source") else "dim"))
            if mid_w >= 64:
                mr2 += row((f"   UUID {uid}", "dim"))
        else:
            w_txt = f"{number(watts, 0, '', g):>3}/{number(limit, 0, '', g):<3}W"
            clk_txt = f"{clk:>10} MHz" if mid_w >= 52 else f"{clk:>10}"
            pieces = [(f" {w_txt}", p_tone), (f"   {clk_txt}", "plain")]
            if mid_w >= 46:
                pieces.append((f"   MC {mc_s:>4}", "dim"))
            if mid_w >= 58:
                pieces.append((f"   PCIe {link:<4}", "dim"))
            if mid_w >= 74:
                pieces.append((f"   {rx_tx:>13}", "dim"))
            if mid_w >= 88:
                pieces.append((f"   E/D {ed_s:<5}", "dim"))
            tail_len = len(plain(row(*pieces)))
            pb_w = min(14, max(0, mid_w - 4 - tail_len - 2))
            if pb_w >= 4:
                mr2 = row(("PWR ", p_tone)) + meter(w_pct, pb_w, p_tone, g) + row(*pieces)
            else:
                mr2 = row(("PWR", p_tone), *pieces)
        mid_rows.append(mr2)

    else:
        # 3 or 4 rows per GPU: roomy nvtop-style stacked bars + inline telemetry.
        left_rows.append(row((f"  {pstate} ", "dim")) + tb)
        left_rows.append(row((f"  Fan {number(card.get('fan'), 0, '%', g)}{rpm_s}", "plain")))
        if row_h >= 4:
            left_rows.append(row((f"  {bus}", "dim")))

        sfx_w = 18
        bar_w = max(8, mid_w - 5 - sfx_w)
        g_sfx = f" {number(gpu_p, 0, '%', g):>4}"
        m_sfx = f" {number(fill_p, 0, '%', g):>4}  {used_s}/{tot_s} GB"
        p_sfx = f" {number(w_pct, 0, '%', g):>4}  {number(watts, 0, '', g)}/{number(limit, 0, '', g)}W"

        mr1 = row(("GPU  ", "mint")) + meter(gpu_p, bar_w, "mint", g) + row((g_sfx.ljust(sfx_w), "mint"))
        mid_rows.append(mr1)

        mr2 = row(("VRAM ", m_tone)) + meter(fill_p, bar_w, m_tone, g) + row((m_sfx.ljust(sfx_w), m_tone))
        mid_rows.append(mr2)

        meta = row((f"{clk:>10} MHz", "plain"), (f"   MC {mc_s:>4}", "dim"), (f"   PCIe {link:<4}", "dim"))
        if row_h == 3:
            if detail:
                mid_rows.append(row((f"{bus}   UUID {uid}   Src ", "dim"), (src, "gold" if card.get("source") else "dim"),
                                    (f"   {rx_tx}   E/D {ed_s}", "plain")))
            else:
                pwr_col = f"{number(watts, 0, '', g):>3}/{number(limit, 0, '', g):<3}W ({number(w_pct, 0, '%', g):>4})"
                mr3 = row(("PWR ", p_tone), (pwr_col + "   ", p_tone)) + meta
                if len(plain(mr3)) + 3 + 13 <= mid_w:
                    mr3 += row((f"   {rx_tx:>13}", "dim"))
                if len(plain(mr3)) + 3 + len(f"E/D {ed_s:<5}") <= mid_w:
                    mr3 += row((f"   E/D {ed_s:<5}", "dim"))
                mid_rows.append(mr3)
        else:
            if len(plain(meta)) + 3 + 13 <= mid_w:
                meta += row((f"   {rx_tx:>13}", "dim"))
            if len(plain(meta)) + 3 + len(f"E/D {ed_s:<5}") <= mid_w:
                meta += row((f"   E/D {ed_s:<5}", "dim"))
            mr3 = row(("PWR  ", p_tone)) + meter(w_pct, bar_w, p_tone, g) + row((p_sfx.ljust(sfx_w), p_tone))
            mid_rows.append(mr3)
            if detail:
                meta = row((f"UUID {uid}   RX/TX {rx_tx}   E/D {ed_s}   Src ", "dim"), (src, "gold" if card.get("source") else "dim"))
            mid_rows.append(meta)

    out = []
    for r in range(row_h):
        ln = ([(g.accent, acc)]
              + fit(left_rows[r] if r < len(left_rows) else [], id_w)
              + fit(mid_rows[r] if r < len(mid_rows) else [], mid_w)
              + [(f" {g.v} ", "border")]
              + fit(t_rows[r], therm_w))
        out.append(fit(ln, w))
    return out


def _gpu_card_stack(state, card, width, card_h, focused_card, g):
    """Full-width 6/7-row rounded boxed nvtop-style card (Expanded mode or tall/1-GPU host)."""
    inner = max(48, width - 2)
    inner_h = max(3, card_h - 2)
    focused = focused_card is not None and focused_card["id"] == card["id"]
    partner = is_nvlink_partner(card, focused_card)
    b_tone = "border_focus" if (focused or partner) else "border"
    ptr = f" {g.pointer}" if focused else " "
    model = short_gpu_name(card["name"], compact=False)
    bus = card.get("bus") or g.missing
    link = f"PCIe {card['gen']}{g.times}{card['width']}" if card.get("gen") and card.get("width") else "PCIe " + g.missing
    uid = (card.get("uuid") or g.missing).removeprefix("GPU-")[:8]
    title_r = _card_badges(card, focused_card, g)
    r_len = len(plain(title_r))
    base_l = row((f"{ptr}GPU {card['index']} {g.dot} {model} ", "aqua_bold" if focused else "bold"))
    title_l = base_l
    for meta_txt in (f" {bus}  {link}  UUID {uid} ", f" {bus}  {link} ", f" {bus} "):
        cand = base_l + row((meta_txt, "dim"))
        if len(plain(cand)) + r_len + 4 <= inner:
            title_l = cand
            break

    therm_w = _thermal_zone_width(inner)
    rem = inner - therm_w - 3
    if inner_h >= 5:
        want_mid = 23 if rem >= 74 else 22
        min_rem = want_mid + 39
    else:
        want_mid = 23 if rem >= 70 else 21
        min_rem = want_mid + 39
    if rem >= min_rem:
        mid_w = want_mid
        left_w = rem - mid_w - 3
    else:
        left_w = rem
        mid_w = 0

    gpu_p = card.get("gpu")
    fill_p = card.get("fill")
    watts = card.get("watts")
    limit = card.get("limit")
    w_pct = 100.0 * watts / limit if watts is not None and limit else None
    m_tone = pressure_tone(fill_p, "blue", 90, 98)
    p_tone = pressure_tone(w_pct, "mint", 94, 100, strict_crit=True)
    used_s = gib(card.get("used"), g)
    tot_s = number(card["total"] / GIB, 0, "", g) if card.get("total") else g.missing
    clk = f"{number(card.get('clock'), 0, '', g)}/{number(card.get('mclock'), 0, '', g)} MHz"
    rpm = f" ({card['fan_rpm']} rpm)" if card.get("fan_rpm") is not None else ""
    rx_tx = rate_pair(card.get("rx"), card.get("tx"), g)
    ed_s = f"{number(card.get('enc'), 0, '', g)}/{number(card.get('dec'), 0, '', g)}"
    use_block = inner_h >= 5
    meter_fn = block_meter if use_block else meter

    def _bar_row(lbl, lbl_tone, pct, bar_tone, suffix):
        sfx_w = 18 if left_w >= 48 else 16
        sfx = f"{suffix:<{sfx_w}}"[:sfx_w]
        bw = max(6, left_w - 7 - len(sfx) - 2)
        lbl_style = f"{lbl_tone}_bold" if (use_block and lbl_tone in ("mint", "blue")) else lbl_tone
        return row((f" {lbl:<5} ", lbl_style)) + meter_fn(pct, bw, bar_tone, g) + row(("  " + sfx, lbl_tone))

    r_gpu = _bar_row("GPU", "mint", gpu_p, "mint", f"{number(gpu_p, 0, '%', g):>4}")
    r_vram = _bar_row("VRAM", m_tone, fill_p, m_tone, f"{number(fill_p, 0, '%', g):>4}  {used_s}/{tot_s} GB")
    r_pwr = _bar_row("PWR", p_tone, w_pct, p_tone, f"{number(w_pct, 0, '%', g):>4}  {number(watts, 0, '', g)}/{number(limit, 0, '', g)}W")

    mid_rows = []
    if mid_w:
        if inner_h >= 5:
            left_rows = [r_gpu, [], r_vram, [], r_pwr]
            c_clk = number(card.get("clock"), 0, " MHz", g)
            m_clk = number(card.get("mclock"), 0, " MHz", g)
            c_lbl = "Core Clock" if mid_w >= 22 else "Core Clk"
            m_lbl = "Memory Clock" if mid_w >= 22 else "Mem Clk"
            c_gap = max(1, mid_w - len(c_lbl) - len(c_clk))
            m_gap = max(1, mid_w - len(m_lbl) - len(m_clk))
            mc_txt = f"MC {number(card.get('mem'), 0, '%', g)}"
            ed_full = f"Enc/Dec {ed_s}"
            if len(mc_txt) + 2 + len(ed_full) <= mid_w:
                mc_row = row((mc_txt, "plain"), ("  " + ed_full, "dim"))
            elif len(mc_txt) + 1 + len(ed_full) <= mid_w:
                mc_row = row((mc_txt, "plain"), (" " + ed_full, "dim"))
            else:
                mc_row = row((mc_txt, "plain"), (f"  E/D {ed_s}", "dim"))
            mid_rows = [
                row((f"{c_lbl}{' ' * c_gap}{c_clk}", "aqua_bold")),
                row((f"{m_lbl}{' ' * m_gap}{m_clk}", "violet_bold")),
                row((f"Fan {number(card.get('fan'), 0, '%', g)}{rpm}", "plain")),
                row((f"RX/TX {rx_tx}", "dim")),
                mc_row,
            ]
        else:
            left_rows = [r_gpu, r_vram, r_pwr, []]
            mc_ed = (
                f"MC {number(card.get('mem'), 0, '%', g)}  Enc/Dec {ed_s}"
                if mid_w >= 21
                else f"MC {number(card.get('mem'), 0, '%', g)}  E/D {ed_s}"
            )
            mid_rows = [
                row((f"Clk {clk}", "plain")),
                row((f"Fan {number(card.get('fan'), 0, '%', g)}{rpm}", "plain")),
                row((f"RX/TX {rx_tx}", "dim")),
                row((mc_ed, "plain")),
            ]
    else:
        left_rows = [
            r_gpu,
            r_vram,
            r_pwr,
            row((f" {clk}   Fan {number(card.get('fan'), 0, '%', g)}{rpm}   MC {number(card.get('mem'), 0, '%', g)}", "plain")),
        ]

    t_rows = _thermal_block(card, state.peaks.get((card["id"], "junction")), therm_w, inner_h, g)
    body = []
    for i in range(inner_h):
        ln = fit(left_rows[i] if i < len(left_rows) else [], left_w)
        if mid_w:
            ln += row((f" {g.v} ", "border")) + fit(mid_rows[i] if i < len(mid_rows) else [], mid_w)
        ln += row((f" {g.v} ", "border")) + fit(t_rows[i] if i < len(t_rows) else [], therm_w)
        body.append(ln)
    return box(title_l, title_r, body, width, b_tone, g)


def _gpu_card_grid(state, card, width, card_h, focused_card, g):
    """Optional boxed card for grid3 / grid2 layouts (via `l`)."""
    inner = max(16, width - 2)
    inner_h = max(3, card_h - 2)
    focused = focused_card is not None and focused_card["id"] == card["id"]
    partner = is_nvlink_partner(card, focused_card)
    b_tone = "border_focus" if (focused or partner) else "border"
    ptr = f" {g.pointer}" if focused else " "
    model = short_gpu_name(card["name"], compact=inner < 40)
    title_l = row((f"{ptr}{card['index']} {model} ", "aqua_bold" if focused else "bold"))
    title_r = _card_badges(card, focused_card, g)
    if len(plain(title_l)) + len(plain(title_r)) + 2 > inner:
        model = short_gpu_name(card["name"], compact=True)
        title_l = row((f"{ptr}{card['index']} {model} ", "aqua_bold" if focused else "bold"))
        if len(plain(title_l)) + len(plain(title_r)) + 2 > inner:
            title_r = _card_badges(card, focused_card, g, include_nv=False)

    gpu_p = card.get("gpu")
    fill_p = card.get("fill")
    used_s = gib(card.get("used"), g)
    tot_s = number(card["total"] / GIB, 0, "", g) if card.get("total") else g.missing
    junc = card.get("junction")
    core = card.get("core")
    hot = card.get("hotspot")
    watts = card.get("watts")
    limit = card.get("limit")
    w_pct = 100.0 * watts / limit if watts is not None and limit else None
    fan = card.get("fan")
    clk = f"{number(card.get('clock'), 0, '', g)}/{number(card.get('mclock'), 0, '', g)}"
    link = f"{card['gen']}{g.times}{card['width']}" if card.get("gen") and card.get("width") else g.missing
    pk_j = state.peaks.get((card["id"], "junction"))
    m_tone = pressure_tone(fill_p, "blue", 90, 98)
    p_tone = pressure_tone(w_pct, "mint", 94, 100, strict_crit=True)

    body = []
    pct_txt = number(gpu_p, 0, "%", g).rjust(4)
    body.append(row((" GPU ", "mint")) + meter(gpu_p, max(4, inner - 11), "mint", g) + row((" " + pct_txt, "mint")))
    mem_gib = f"{used_s}/{tot_s} GB"
    body.append(row((" MEM ", m_tone)) + meter(fill_p, max(4, inner - 12 - len(mem_gib)), m_tone, g)
                + row((" " + number(fill_p, 0, "%", g).rjust(4), m_tone), (" " + mem_gib, "plain")))
    # Prominent Core & VRAM temperature pills right inside grid cards too.
    c_pill = f" CORE {number(core, 0, g.deg, g):>3} "
    v_pill = f" VRAM {number(junc, 0, g.deg, g):>3} "
    t_line = row(" ", (c_pill, temp_pill(core, "core")), " ", (v_pill, temp_pill(junc, "vram")))
    if inner >= 36 and hot is not None:
        t_line += row((" H:", "dim"), (number(hot, 0, g.deg, g), temp_tone(hot, "hot")))
    if inner >= 43 and pk_j is not None:
        t_line += row((f" pk{pk_j:.0f}{g.deg}", temp_tone(pk_j, "vram")))
    body.append(t_line)

    if inner_h >= 4:
        w_str = f"{number(watts, 0, '', g)}/{number(limit, 0, '', g)}W"
        if inner_h >= 5:
            body.append(row((" PWR ", p_tone)) + meter(w_pct, max(4, inner - 12 - len(w_str)), p_tone, g)
                        + row((" " + number(w_pct, 0, "%", g).rjust(4), p_tone), (" " + w_str, "plain")))
            body.append(row((f" {clk} MHz  F:{number(fan, 0, '%', g)}  {link}", "plain")))
        else:
            body.append(row((f" {w_str}", p_tone), (f" F:{number(fan, 0, '%', g)}", "dim"),
                            (f" {clk}", "plain"), (f" {link}", "dim")))
    return box(title_l, title_r, body[:inner_h], width, b_tone, g)


def _rig_totals_card(state, width, card_h, g):
    cards = state.cards
    inner_h = max(3, card_h - 2)
    n = len(cards)
    active = sum(1 for c in cards if (c.get("gpu") or 0) > 0)
    watts = sum(c["watts"] for c in cards if c.get("watts") is not None)
    limit = sum(c["limit"] for c in cards if c.get("limit"))
    used = sum(c["used"] for c in cards if c.get("used") is not None and c.get("total"))
    total = sum(c["total"] for c in cards if c.get("used") is not None and c.get("total"))
    pairs = sorted({tuple(sorted((c["index"], p))) for c in cards for p in (c.get("nvlink_peers") or ())})
    pair_txt = "  ".join(f"{a}{g.link}{b}" for a, b in pairs) if pairs else "none"
    pk_j = state.rig_peaks.get("junction")
    pk_w = state.rig_peaks.get("watts")
    body = [
        row((f" Active   {active}/{n} GPUs", "mint")),
        row((f" VRAM     {gib(used, g)} / {gib(total, g)} GB", "blue")),
        row((f" Power    {watts:.0f} / {limit:.0f} W" + (f"  (pk {pk_w:.0f}W)" if pk_w else ""), "plain")),
        row((f" NVLink   {pair_txt}", "aqua")),
        row((" Peak VRM ", "dim"), (f"{pk_j:.0f}{g.deg}" if pk_j is not None else g.missing, temp_tone(pk_j, "vram"))),
    ]
    return box(row((" RIG TOTALS ", "aqua_bold")), row((f" {n} GPUs ", "dim")), body[:inner_h], width, "border", g)


def _gpu_table(state, w, g, boxed=True, row_gap=0):
    """Compact 1-row-per-GPU table with prominent tinted temp pills (works down to w=60)."""
    cards = state.cards
    focused_card = state.focused_card()
    inner = w - 2 if boxed else w
    detail = state.view.detail
    max_lbl = max((len(f" {c['index']} {short_gpu_name(c['name'], compact=True)}") for c in cards), default=8)
    model_w = min(14, max(8, max_lbl + 1))

    if inner < 72:
        cols = [("model", "GPU", model_w), ("gpu", "GPU", 5), ("fill", "MEM", 5),
                ("size", "GB", 9), ("core", "Core", 6), ("junction", "VRAM", 6), ("power", "W", 5)]
    else:
        base = [
            ("model", "GPU", model_w),
            ("gpu", "Load", 6),
            ("fill", "VRAM", 6),
            ("size", "GB", 10),
            ("core", "Core" + g.deg, 7),
            ("junction", "VRAM" + g.deg, 7),
        ]
        if detail:
            more = [
                ("nv", "NVLink", 7), ("hot", "Hot" + g.deg, 5), ("source", "Src", 6),
                ("link", "PCIe", 6), ("traffic", "RX/TX", 11), ("bus", "PCI addr", 13),
                ("clocks", "GPU/MEM", 12), ("power", "W/Cap", 9),
            ]
        else:
            more = [
                ("power", "W/Cap", 9), ("fan", "Fan", 4), ("nv", "NVLink", 7),
                ("clocks", "GPU/MEM", 12), ("state", "St", 7), ("hot", "Hot" + g.deg, 5), ("mc", "MC", 3),
            ]
        room = inner - sum(n for _, _, n in base)
        min_bar = 4 if detail else 5
        extras = []
        for col in more:
            if room - col[2] >= min_bar * 2:
                extras.append(col)
                room -= col[2]
        b1 = max(2, room // 2)
        b2 = max(2, room - b1)
        cols = [(k, t, n + (b1 if k == "gpu" else b2 if k == "fill" else 0)) for k, t, n in base] + extras

    hdr = []
    for key, text, length in cols:
        if key in ("model", "gpu", "fill"):
            hdr.append((" " + text[:length - 1].ljust(length - 1), "dim"))
        else:
            hdr.append((text[:length].rjust(length), "dim"))

    rows_out = [hdr]
    hit_rows = []
    for c_idx, c in enumerate(cards):
        if c_idx > 0 and row_gap:
            rows_out.append([])
        focused = focused_card is not None and focused_card["id"] == c["id"]
        partner = is_nvlink_partner(c, focused_card)
        ptr = g.pointer if focused else " "
        mdl = f"{ptr}{c['index']} {short_gpu_name(c['name'], compact=True)}"
        junc = c.get("junction")
        core = c.get("core")
        hot = c.get("hotspot")
        fill_p = c.get("fill")
        w_pct = 100.0 * c["watts"] / c["limit"] if c.get("watts") is not None and c.get("limit") else None
        nv_txt = nvlink_label(c, g) or g.missing
        st_parts = ([f"P{c['pstate']}"] if c.get("pstate") is not None else []) + (c.get("throttle") or [])[:1]
        st_txt = " ".join(st_parts) or g.missing
        st_tone = "crit" if any(t in ("THM", "HWT", "HWP") for t in c.get("throttle") or ()) else (
            "amber" if c.get("throttle") else "dim"
        )
        used_s = gib(c.get("used"), g)
        tot_s = number(c["total"] / GIB, 0, "", g) if c.get("total") else g.missing
        link = f"{c['gen']}{g.times}{c['width']}" if c.get("gen") and c.get("width") else g.missing
        vals = {
            "model": (clip_text(mdl, model_w - 1, g) + " ", "aqua_bold" if (focused or partner) else "bold"),
            "size": (f"{used_s}/{tot_s}", "blue"),
            "core": (f" {number(core, 0, g.deg, g):>3} ", temp_pill(core, "core")),
            "junction": (f" {number(junc, 0, g.deg, g):>3} ", temp_pill(junc, "vram")),
            "hot": (number(hot, 0, g.deg, g), temp_tone(hot, "hot")),
            "nv": (nv_txt, "badge_nv_focus" if partner else ("aqua" if c.get("nvlink", 0) > 0 else "dim")),
            "power": (f"{number(c.get('watts'), 0, '', g)}/{number(c.get('limit'), 0, '', g)}" if inner >= 72 else number(c.get("watts"), 0, "W", g),
                      pressure_tone(w_pct, "plain", 94, 100, strict_crit=True)),
            "fan": (number(c.get("fan"), 0, "", g), "plain"),
            "clocks": (f"{number(c.get('clock'), 0, '', g)}/{number(c.get('mclock'), 0, '', g)}", "plain"),
            "state": (st_txt, st_tone),
            "mc": (number(c.get("mem"), 0, "", g), "plain"),
            "link": (link, "dim"),
            "source": (c.get("source") or "n/a", "gold"),
            "traffic": (rate_pair(c.get("rx"), c.get("tx"), g), "plain"),
            "bus": (c.get("bus") or g.missing, "dim"),
        }
        line = []
        for key, _, length in cols:
            if key in ("gpu", "fill") and length >= 8:
                tone = "mint" if key == "gpu" else pressure_tone(fill_p, "blue", 90, 98)
                line += row(" ") + meter(c.get(key), length - 6, tone, g)
                line.append((number(c.get(key), 0, "%", g).rjust(5), tone))
            elif key in ("gpu", "fill"):
                tone = "mint" if key == "gpu" else pressure_tone(fill_p, "blue", 90, 98)
                line.append((number(c.get(key), 0, "%", g).rjust(length), tone))
            elif key in ("core", "junction"):
                txt, tone = vals[key]
                pad_l = max(0, length - len(txt))
                if pad_l:
                    line.append((" " * pad_l, "plain"))
                line.append((txt[:length], tone))
            else:
                txt, tone = vals[key]
                cell = txt[:length].ljust(length) if key == "model" else txt[:length].rjust(length)
                line.append((cell, tone))
        hit_rows.append((len(rows_out), c["id"]))
        rows_out.append(line)

    if not boxed:
        return rows_out, hit_rows
    tl = row((" GPUS ", "mint_bold"), (f"({len(cards)}) ", "dim"))
    tr = row((" i: info  l: layout ", "dim"))
    return box(tl, tr, rows_out, w, "border", g), [(ry + 1, cid) for ry, cid in hit_rows]


def resolve_gpu_layout(state, w, body_h):
    n = len(state.cards)
    if n == 0:
        return "empty"
    if state.view.processes:
        return "table"
    if state.view.charts:
        if w >= 76 and body_h >= n * 3 + 36:
            return "rows"
        return "table"
    choice = state.view.layout
    if choice == "grid3" and w < 96:
        choice = "grid2"
    if choice == "grid2" and w < 78:
        choice = "rows" if w >= 76 else "table"
    if choice != "auto":
        return choice
    # Default Auto: always 1 GPU per row (closer to nvtop), scaling height smoothly.
    if n == 1:
        return "stack"
    if body_h >= n * 7 + 8 and w >= 78:
        return "stack"
    if w >= 76 and body_h >= n * 2 + 6:
        return "rows"
    return "table"


def render_gpu_section(state, w, max_h, body_h, y_start, g):
    mode = resolve_gpu_layout(state, w, body_h)
    cards = state.cards
    focused_card = state.focused_card()
    n = len(cards)
    if mode == "empty":
        return [fit(row((" No GPUs detected", "amber")), w)]

    if mode == "table":
        can_gap = max_h >= 2 * n and not state.view.processes
        need_rows = (2 * n - 1 if can_gap else n) + 1
        boxed = max_h >= need_rows + 2 and w >= 72
        lines, hit_rows = _gpu_table(state, w, g, boxed=boxed, row_gap=1 if can_gap else 0)
        for ry, cid in hit_rows:
            state.gpu_hitboxes.append((y_start + ry, y_start + ry + 1, 0, w, cid))
        return lines

    if mode == "rows":
        # Pick tallest per-GPU height (4, 3, or 2) with 1 blank line between GPUs that fits all GPUs.
        row_gap = 1
        row_h = 2
        for cand in (4, 3, 2):
            if n * cand + max(0, n - 1) <= max_h:
                row_h = cand
                break
        else:
            if n * 2 <= max_h:
                row_h, row_gap = 2, 0
            elif max_h < 2 * n:
                # Tight terminal: fall back cleanly to compact spaced table.
                can_gap = max_h >= 2 * n
                boxed = max_h >= n + 3 and w >= 72
                lines, hit_rows = _gpu_table(state, w, g, boxed=boxed, row_gap=1 if can_gap else 0)
                for ry, cid in hit_rows:
                    state.gpu_hitboxes.append((y_start + ry, y_start + ry + 1, 0, w, cid))
                return lines

        therm_w = _thermal_zone_width(w)
        max_id = max(
            max(
                len(f" {c['index']} {short_gpu_name(c['name'], compact=w < 134)}  {nvlink_label(c, g)}  "),
                len(f"  P{c.get('pstate') or 0}  {c['throttle'][0]}  F:{number(c.get('fan'), 0, '%', g)}   ") if c.get("throttle") else 16,
            )
            for c in cards
        )
        id_w = min(28, max(19 if w >= 100 else 16, max_id))
        if w - 1 - id_w - 3 - therm_w < 34:
            id_w = max(14, w - 1 - 3 - therm_w - 34)

        pitch = row_h + row_gap
        visible = max(1, (max_h + row_gap) // pitch)
        need_scroll = visible < n
        if need_scroll and max_h >= pitch + 1:
            visible = max(1, (max_h - 1 + row_gap) // pitch)
        state.view.gpu_page = visible
        state.view.gpu_scroll = max(0, min(state.view.gpu_scroll, max(0, n - visible)))
        state.gpu_cards_overflow = need_scroll

        lines = []
        if need_scroll:
            a = state.view.gpu_scroll + 1
            b = min(n, state.view.gpu_scroll + visible)
            lines.append(fit(row((f" GPUS {a}-{b} of {n} ", "mint_bold"),
                                 (f" {g.up}{g.down} scroll   l: layout", "dim")), w))
        for idx in range(state.view.gpu_scroll, min(n, state.view.gpu_scroll + visible)):
            if idx > state.view.gpu_scroll and row_gap:
                lines.append([])
            ry = y_start + len(lines)
            card = cards[idx]
            lines.extend(_gpu_row_band(state, card, w, row_h, id_w, therm_w, focused_card, g))
            state.gpu_hitboxes.append((ry, ry + row_h, 0, w, card["id"]))
        return lines

    # Boxed layouts: stack (1-col 6-row), grid2, grid3.
    if mode == "grid3":
        cols, col_gap = 3, 2
    elif mode == "grid2":
        cols, col_gap = 2, 2
    else:
        cols, col_gap = 1, 0

    widths = split_widths(w, cols, gap=col_gap)
    slots = list(cards)
    if mode == "grid2" and len(slots) % 2 == 1:
        slots.append(None)
    total_rows = ceil(len(slots) / cols)
    row_gap = 1 if (body_h >= 28 or mode == "stack") else 0

    if mode == "stack":
        if total_rows * 8 - 1 <= max_h:
            card_h, row_gap = 7, 1
        elif total_rows * 7 <= max_h:
            card_h, row_gap = 7, 0
        elif max_h >= 8:
            card_h, row_gap = 7, 1
        elif max_h >= 6:
            card_h, row_gap = 6, 1
        else:
            card_h, row_gap = 5, 1
    else:
        card_h = 5
        for cand in (7, 6, 5):
            if total_rows * cand + max(0, total_rows - 1) * row_gap <= max_h:
                card_h = cand
                break
        if total_rows * 5 + max(0, total_rows - 1) * row_gap > max_h and total_rows * 5 <= max_h:
            row_gap = 0

    pitch = card_h + row_gap
    visible_rows = max(1, (max_h + row_gap) // pitch)
    need_scroll = visible_rows < total_rows
    if need_scroll and max_h >= pitch + 1:
        visible_rows = max(1, (max_h - 1 + row_gap) // pitch)
    state.view.gpu_page = visible_rows
    state.view.gpu_scroll = max(0, min(state.view.gpu_scroll, max(0, total_rows - visible_rows)))
    state.gpu_cards_overflow = need_scroll

    lines = []
    if need_scroll:
        first_i = state.view.gpu_scroll * cols + 1
        last_i = min(n, (state.view.gpu_scroll + visible_rows) * cols)
        lines.append(fit(row(
            (f" GPUS {first_i}-{last_i} of {n} ", "mint_bold"),
            (f" {g.up}{g.down} scroll   l: {LAYOUT_LABELS[state.view.layout]}", "dim"),
        ), w))

    for r_idx in range(state.view.gpu_scroll, min(total_rows, state.view.gpu_scroll + visible_rows)):
        if r_idx > state.view.gpu_scroll and row_gap:
            lines.append([])
        row_y = y_start + len(lines)
        chunk = slots[r_idx * cols:(r_idx + 1) * cols]
        panels = []
        x_pos = 0
        for c_idx, item in enumerate(chunk):
            cw = widths[c_idx]
            if item is None:
                panels.append(_rig_totals_card(state, cw, card_h, g))
            elif mode == "stack" and cw >= 62:
                panels.append(_gpu_card_stack(state, item, cw, card_h, focused_card, g))
                state.gpu_hitboxes.append((row_y, row_y + card_h, x_pos, x_pos + cw, item["id"]))
            else:
                panels.append(_gpu_card_grid(state, item, cw, card_h, focused_card, g))
                state.gpu_hitboxes.append((row_y, row_y + card_h, x_pos, x_pos + cw, item["id"]))
            x_pos += cw + col_gap
        while len(panels) < cols:
            panels.append([[] for _ in range(card_h)])
        lines.extend(hbox(panels, widths, gap=col_gap, total_width=w))
    return lines


def _format_span(times, max_pts):
    if not times or len(times) < 2:
        return ""
    window = list(times)[-max_pts:]
    secs = max(0.0, window[-1] - window[0])
    if secs >= 100:
        return f"{secs / 60.0:.1f}m"
    return f"{int(round(secs))}s"


def _chart_spec(card, metric, g):
    """Return (ceiling, warn_at, unit, live_text, tone, axis_top, axis_mid, axis_bot)."""
    deg = g.deg
    if metric == "junction":
        val = card.get("junction")
        return 120, 84, deg, number(val, 0, f"{deg}C", g), temp_tone(val, "vram"), f"120{deg}", f" 60{deg}", f"  0{deg}"
    if metric == "core":
        val = card.get("core")
        return 100, 70, deg, number(val, 0, f"{deg}C", g), temp_tone(val, "core"), f"100{deg}", f" 50{deg}", f"  0{deg}"
    if metric == "fill":
        val = card.get("fill")
        tone = pressure_tone(val, "blue", 90, 98)
        used_s = gib(card.get("used"), g)
        tot_s = number(card["total"] / GIB, 0, "", g) if card.get("total") else g.missing
        live = f"{number(val, 0, '%', g)} {used_s}/{tot_s} GB" if val is not None else g.missing
        return 100, 90, "%", live, tone, "100%", " 50%", "  0%"
    if metric == "watts":
        watts = card.get("watts")
        limit = card.get("limit")
        pct = 100.0 * watts / limit if watts is not None and limit else None
        tone = pressure_tone(pct, "gold", 94, 100, strict_crit=True)
        live = f"{number(watts, 0, 'W', g)}" if watts is not None else g.missing
        return 100, 95, "%", live, tone, "100%", " 50%", "  0%"
    if metric == "clock":
        val = card.get("clock")
        return 100, None, "%", number(val, 0, " MHz", g), "aqua", "100%", " 50%", "  0%"
    if metric == "mclock":
        val = card.get("mclock")
        return 100, None, "%", number(val, 0, " MHz", g), "violet", "100%", " 50%", "  0%"
    if metric == "mem":
        val = card.get("mem")
        return 100, None, "%", number(val, 0, "%", g), "aqua", "100%", " 50%", "  0%"
    if metric == "fan":
        val = card.get("fan")
        return 100, None, "%", number(val, 0, "%", g), "blue", "100%", " 50%", "  0%"
    # Default: gpu load
    val = card.get("gpu")
    return 100, None, "%", number(val, 0, "%", g), "mint", "100%", " 50%", "  0%"


def _chart_tile(state, card, metric, width, height, focused_card, g):
    inner_w = max(8, width - 2)
    plot_h = max(2, height - 2)
    focused = focused_card is not None and focused_card["id"] == card["id"]
    partner = is_nvlink_partner(card, focused_card)
    b_tone = "border_focus" if (focused or partner) else "border"
    ptr = f" {g.pointer}" if focused else " "
    mdl = short_gpu_name(card["name"], compact=inner_w < 30)
    ceil_v, warn_at, unit, live, tone, ax_hi, ax_mid, ax_lo = _chart_spec(card, metric, g)

    tl = row((f"{ptr}{card['index']} {g.dot} {mdl} ", "aqua_bold" if focused else "bold"))
    tr = row((f" {live} ", tone))
    if len(plain(tl)) + len(plain(tr)) + 3 > inner_w:
        mdl_s = short_gpu_name(card["name"], compact=True)
        tl = row((f"{ptr}{card['index']} {mdl_s} ", "aqua_bold" if focused else "bold"))
    if len(plain(tl)) + len(plain(tr)) + 3 > inner_w and " " in live:
        tr = row((f" {live.split()[0]} ", tone))

    show_axis = inner_w >= 20
    axis_w = 5 if show_axis else 0
    plot_w = max(4, inner_w - axis_w - 1)
    max_pts = plot_w * (2 if g.braille else 1)
    samples = list(state.history[(card["id"], metric)])[-max_pts:]
    valid = [v for v in samples if v is not None]

    if not valid:
        body = [[] for _ in range(plot_h)]
        msg = "no sensor"
        mid_r = plot_h // 2
        pad_l = max(0, (inner_w - len(msg)) // 2)
        body[mid_r] = fit([(" " * pad_l + msg, "dim")], inner_w)
        bl = None
        br = None
    else:
        traced = multi_trace([(samples, tone)], plot_w, plot_h, ceiling=ceil_v, warn_at=warn_at, glyphs=g)
        mid_r = plot_h // 2 if plot_h >= 3 else -1
        body = []
        for r_i in range(plot_h):
            if show_axis:
                if r_i == 0:
                    lbl = f"{ax_hi:>4} "
                elif r_i == plot_h - 1:
                    lbl = f"{ax_lo:>4} "
                elif r_i == mid_r:
                    lbl = f"{ax_mid:>4} "
                else:
                    lbl = "     "
                body.append([(lbl, "dim")] + traced[r_i] + [(" ", "plain")])
            else:
                body.append(traced[r_i] + [(" ", "plain")])
        lo_v, hi_v = min(valid), max(valid)
        avg_v = sum(valid) / len(valid)
        stat_full = f" lo {lo_v:.0f} avg {avg_v:.0f} hi {hi_v:.0f}{unit} "
        stat_short = f" {lo_v:.0f}-{hi_v:.0f}{unit} "
        span_s = _format_span(state.history["time"], max_pts)
        br = row((f" {span_s} ", "dim")) if span_s else None
        br_len = len(plain(br)) if br else 0
        if len(stat_full) + br_len + 3 <= inner_w:
            bl = row((stat_full, "dim"))
        elif len(stat_short) + br_len + 3 <= inner_w:
            bl = row((stat_short, "dim"))
        else:
            bl = None

    return box(tl, tr, body, width, b_tone, g, bottom_left=bl, bottom_right=br)


def render_gpu_history_grid(state, w, max_h, y_start, g):
    """Render a scrollable, responsive multi-row per-GPU history chart grid."""
    cards = state.cards
    n = len(cards)
    metric, raw_label = GRAPHS[state.view.graph % len(GRAPHS)]
    mlabel = raw_label.replace("°", g.deg)
    sub = " (%cap)" if metric == "watts" else (" (%max)" if metric in ("clock", "mclock") else "")
    inner_w = max(12, w - 4)
    inner_h = max(1, max_h - 2)

    if n == 0:
        tl = row((f" GPU HISTORY {g.dot} {mlabel} ", "mint_bold"))
        return box(tl, row((" h: close ", "dim")), [row((" No GPUs detected", "amber"))], w, "border", g)

    if n == 1 or inner_w < 50:
        cols = 1
    elif n in (2, 4) or inner_w < 82:
        cols = 2
    else:
        cols = 3

    col_gap = 1 if inner_w >= cols * 24 else 0
    widths = split_widths(inner_w, cols, gap=col_gap)
    total_rows = ceil(n / cols)

    # Pick a balanced, meaningful tile height (5..10 rows = 3..8 Braille plot rows = 12..32 levels).
    row_gap = 1 if inner_h >= 12 else 0
    tile_h = 5
    for cand in (10, 9, 8, 7, 6, 5):
        if total_rows * cand + max(0, total_rows - 1) * row_gap <= inner_h:
            tile_h = cand
            break
    else:
        row_gap = 0
        for cand in (8, 7, 6, 5):
            if cand <= inner_h:
                tile_h = cand
                break
        else:
            tile_h = max(4, inner_h)

    pitch = tile_h + row_gap
    visible_rows = max(1, (inner_h + row_gap) // max(1, pitch))
    state.view.chart_page = visible_rows
    state.view.chart_scroll = max(0, min(state.view.chart_scroll, max(0, total_rows - visible_rows)))
    start_r = state.view.chart_scroll
    end_r = min(total_rows, start_r + visible_rows)
    first_i = start_r * cols
    last_i = min(n, end_r * cols)

    focused_card = state.focused_card()
    body = []
    for r_idx in range(start_r, end_r):
        if r_idx > start_r and row_gap:
            body.append([])
        row_y = y_start + 1 + len(body)
        chunk = cards[r_idx * cols:(r_idx + 1) * cols]
        panels = []
        x_pos = 2
        for c_idx, card in enumerate(chunk):
            cw = widths[c_idx]
            panels.append(_chart_tile(state, card, metric, cw, tile_h, focused_card, g))
            state.gpu_hitboxes.append((row_y, row_y + tile_h, x_pos, x_pos + cw, card["id"]))
            x_pos += cw + col_gap
        while len(panels) < cols:
            panels.append([[] for _ in range(tile_h)])
        for line in hbox(panels, widths, gap=col_gap, total_width=inner_w):
            body.append([(" ", "plain")] + line + [(" ", "plain")])

    pad_rem = inner_h - len(body)
    if pad_rem >= 2 and total_rows <= visible_rows:
        body.insert(0, [])
        # Shift chart hitboxes down by 1 row to match top padding.
        n_hits = last_i - first_i
        if n_hits > 0:
            state.gpu_hitboxes[-n_hits:] = [
                (y0 + 1, y1 + 1, x0, x1, cid) for (y0, y1, x0, x1, cid) in state.gpu_hitboxes[-n_hits:]
            ]
    while len(body) < inner_h:
        body.append([])

    idx_tag = f"({state.view.graph + 1}/{len(GRAPHS)})"
    tl = row((f" GPU HISTORY {g.dot} {mlabel}{sub} ", "mint_bold"), (f"{idx_tag} ", "dim"))
    scroll_hint = f"{g.up}{g.down} {first_i + 1}-{last_i}/{n}   " if total_rows > visible_rows else ""
    tr_full = row((f" {scroll_hint}m: metric   h: close ", "dim"))
    tr_short = row((f" {scroll_hint}h: close ", "dim"))
    tr = tr_full if len(plain(tl)) + len(plain(tr_full)) + 4 <= w - 2 else tr_short
    return box(tl, tr, body[:inner_h], w, "border", g)
