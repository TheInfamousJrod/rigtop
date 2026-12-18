"""Pure terminal rendering primitives (bars, stacked meters, charts, boxes, tones)."""

from dataclasses import dataclass


TIB = 1 << 40
GIB = 1 << 30
MIB = 1 << 20
_BRAILLE_DOTS = ((1, 2, 4, 64), (8, 16, 32, 128))


@dataclass(frozen=True)
class Glyphs:
    tl: str
    tr: str
    bl: str
    br: str
    h: str
    v: str
    tm: str
    bm: str
    bar_full: str
    bar_half: str
    bar_track: str
    bar_none: str
    block_half: str
    seg_used: str
    seg_cache: str
    seg_free: str
    swatch_used: str
    swatch_cache: str
    swatch_free: str
    missing: str
    ellipsis: str
    times: str
    deg: str
    dot: str
    pointer: str
    up: str
    down: str
    braille: bool
    guide: str
    accent: str
    link: str
    ml: str
    mr: str
    cross: str


UNICODE = Glyphs(
    tl="╭", tr="╮", bl="╰", br="╯", h="─", v="│", tm="┬", bm="┴",
    bar_full="━", bar_half="╸", bar_track="─", bar_none="┄",
    block_half="▌",
    seg_used="█", seg_cache="▓", seg_free="░",
    swatch_used="■", swatch_cache="■", swatch_free="■",
    missing="\u2014", ellipsis="…", times="×", deg="°", dot="·",
    pointer="▸", up="▲", down="▼", braille=True, guide="┈",
    accent="┃", link="↔", ml="├", mr="┤", cross="┼",
)

ASCII = Glyphs(
    tl="+", tr="+", bl="+", br="+", h="-", v="|", tm="+", bm="+",
    bar_full="=", bar_half="-", bar_track=".", bar_none="-",
    block_half="=",
    seg_used="#", seg_cache="+", seg_free=".",
    swatch_used="#", swatch_cache="+", swatch_free=".",
    missing="-", ellipsis="~", times="x", deg="", dot=".",
    pointer=">", up="^", down="v", braille=False, guide=".",
    accent="|", link="-", ml="+", mr="+", cross="+",
)


def row(*items):
    return [item if isinstance(item, tuple) else (item, "plain") for item in items]


def plain(line):
    return "".join(s for s, _ in line)


def fit(line, width, theme="plain"):
    """Clip and pad a styled span list to exact width."""
    if width <= 0:
        return []
    out = []
    rem = width
    for text, color in line:
        if rem <= 0:
            break
        if text:
            chunk = text[:rem]
            out.append((chunk, color))
            rem -= len(chunk)
    if rem > 0:
        out.append((" " * rem, theme))
    return out


def clip_text(text, width, glyphs=UNICODE):
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width == 1:
        return text[:1]
    return text[:width - 1] + glyphs.ellipsis


def number(value, decimals=0, suffix="", glyphs=UNICODE):
    return glyphs.missing if value is None else f"{value:.{decimals}f}{suffix}"


def gib(value, glyphs=UNICODE):
    if value is None:
        return glyphs.missing
    text = f"{value / GIB:.1f}"
    return "<0.1" if value and text == "0.0" else text


def size(value, glyphs=UNICODE):
    if value is None:
        return glyphs.missing
    if value >= GIB:
        gv = value / GIB
        return f"{gv:.1f} GB" if gv >= 100 else f"{gv:.2f} GB"
    if value and value < MIB:
        return f"{value / 1024:.0f} KB"
    return f"{value / MIB:.0f} MB"


def rate(kib_per_s, glyphs=UNICODE):
    if kib_per_s is None:
        return glyphs.missing
    mib = kib_per_s / 1024.0
    if mib >= 1000:
        return f"{mib / 1024:.1f} GB"
    if mib >= 100:
        return f"{mib:.0f}"
    return f"{mib:.1f}"


def rate_pair(rx_kib, tx_kib, glyphs=UNICODE):
    """Format an RX/TX pair using one consistent unit (M/s or GB/s) so mixed rates stay accurate."""
    if rx_kib is None and tx_kib is None:
        return f"{glyphs.missing}/{glyphs.missing}"
    rx_m = None if rx_kib is None else rx_kib / 1024.0
    tx_m = None if tx_kib is None else tx_kib / 1024.0
    if (rx_m is not None and rx_m >= 1000) or (tx_m is not None and tx_m >= 1000):
        def _gb(v):
            return glyphs.missing if v is None else f"{v / 1024:.1f}"
        return f"{_gb(rx_m)}/{_gb(tx_m)} GB/s"

    def _mb(v):
        if v is None:
            return glyphs.missing
        return f"{v:.0f}" if v >= 100 else f"{v:.1f}"
    return f"{_mb(rx_m)}/{_mb(tx_m)} M/s"


def cap_str(value, glyphs=UNICODE):
    """Format byte capacity cleanly as TB or GB with a single space."""
    if value is None:
        return glyphs.missing
    if value >= TIB:
        tv = value / TIB
        return f"{tv:.1f} TB" if tv < 100 else f"{tv:.0f} TB"
    if value >= GIB:
        gv = value / GIB
        return f"{gv:.1f} GB" if gv < 100 else f"{gv:.0f} GB"
    return f"{value / MIB:.0f} MB"


def bps_str(value, glyphs=UNICODE):
    """Format bytes/sec cleanly as GB/s, M/s, or K/s."""
    if value is None:
        return glyphs.missing
    if value >= 1000 * MIB:
        return f"{value / GIB:.1f} GB/s"
    if value >= 100 * MIB:
        return f"{value / MIB:.0f} M/s"
    if value >= MIB:
        return f"{value / MIB:.1f} M/s"
    if value >= 1024:
        return f"{value / 1024:.0f} K/s"
    return "0.0 M/s"


def uptime_str(seconds):
    if seconds is None or seconds < 0:
        return ""
    mins = int(seconds // 60)
    days, rem = divmod(mins, 1440)
    hours, mins = divmod(rem, 60)
    if days:
        return f"up {days}d {hours}h"
    if hours:
        return f"up {hours}h {mins}m"
    return f"up {mins}m"


def span_ids(ids, glyphs=UNICODE):
    parts = []
    start = last = None
    for i in sorted(ids):
        if last is None or i != last + 1:
            start = i
            parts.append(str(i))
        else:
            parts[-1] = f"{start}-{i}"
        last = i
    return ",".join(parts) or glyphs.missing


def temp_tone(deg, kind="core"):
    """Semantic thermal tone (cool -> warm -> amber -> orange -> critical red)."""
    if deg is None:
        return "dim"
    if kind == "vram":
        if deg >= 92:
            return "crit"
        if deg >= 84:
            return "orange"
        if deg >= 72:
            return "amber"
        if deg >= 55:
            return "gold"
        return "mint"
    if kind == "hot":
        if deg >= 92:
            return "crit"
        if deg >= 80:
            return "orange"
        if deg >= 65:
            return "gold"
        return "mint"
    if kind == "nvme":
        if deg >= 75:
            return "crit"
        if deg >= 70:
            return "orange"
        if deg >= 62:
            return "amber"
        if deg >= 50:
            return "gold"
        return "mint"
    if kind == "dimm":
        if deg >= 65:
            return "crit"
        if deg >= 55:
            return "orange"
        if deg >= 45:
            return "gold"
        return "mint"
    # GPU core / CPU package & CCD.
    if deg >= 82:
        return "crit"
    if deg >= 70:
        return "orange"
    if deg >= 55:
        return "gold"
    return "mint"


def temp_pill(deg, kind="core"):
    """High-contrast tinted background pill role matching temp_tone()."""
    return "tpill_" + temp_tone(deg, kind)


def pressure_tone(percent, base="blue", warn=85, crit=96, strict_crit=False):
    if percent is None:
        return "dim"
    if (percent > crit) if strict_crit else (percent >= crit):
        return "crit"
    if percent >= warn:
        return "amber"
    return base


def meter(percent, width, color, glyphs=UNICODE):
    """Clean centerline horizontal meter with half-cell precision (no vertical fusing)."""
    if width <= 0:
        return []
    if percent is None:
        return [(glyphs.bar_none * width, "track")]
    clamped = min(100.0, max(0.0, float(percent)))
    units = round(clamped * width * 2 / 100.0)
    if clamped > 0 and units == 0:
        units = 1
    full, half = divmod(min(width * 2, units), 2)
    fill = glyphs.bar_full * full + (glyphs.bar_half if half else "")
    rest = glyphs.bar_track * max(0, width - len(fill))
    out = []
    if fill:
        out.append((fill, color))
    if rest:
        out.append((rest, "track"))
    return out


def block_meter(percent, width, color, glyphs=UNICODE):
    """Chunky full-height block meter with half-cell horizontal precision."""
    if width <= 0:
        return []
    if percent is None:
        return [(glyphs.bar_none * width, "track")]
    clamped = min(100.0, max(0.0, float(percent)))
    units = round(clamped * width * 2 / 100.0)
    if clamped > 0 and units == 0:
        units = 1
    full, half = divmod(min(width * 2, units), 2)
    fill = glyphs.seg_used * full + (glyphs.block_half if half else "")
    rest = glyphs.seg_free * max(0, width - len(fill))
    out = []
    if fill:
        out.append((fill, color))
    if rest:
        out.append((rest, "track"))
    return out


def stacked_bar(segments, width, glyphs=UNICODE):
    """Render a multi-segment horizontal bar summing to width.

    segments is a list of (fraction_0_to_1, char, tone). Remaining cells use seg_free.
    """
    if width <= 0:
        return []
    out = []
    used_cells = 0
    for frac, ch, tone in segments:
        if used_cells >= width:
            break
        f = max(0.0, min(1.0, float(frac)))
        cells = round(f * width)
        if f > 0.002 and cells == 0 and used_cells < width:
            cells = 1
        cells = min(cells, width - used_cells)
        if cells > 0:
            out.append((ch * cells, tone))
            used_cells += cells
    if used_cells < width:
        out.append((glyphs.seg_free * (width - used_cells), "track"))
    return out


def _bresenham(x0, y0, x1, y1):
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        yield x, y
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def multi_trace(series_list, width, height, ceiling=100, warn_at=None, glyphs=UNICODE):
    """Plot 1..N overlaid continuous line curves into width x height styled lines.

    series_list: list of (samples_iterable, tone). Later series take color precedence.
    Returns a list of `height` styled span lines, each of exact length `width`.
    """
    if width <= 0 or height <= 0:
        return []
    ceil_val = ceiling if ceiling > 0 else 100
    if not glyphs.braille:
        return _ascii_trace(series_list, width, height, ceil_val, warn_at, glyphs)

    sub_w = width * 2
    sub_h = height * 4
    bottom = sub_h - 1
    dots = [[0] * width for _ in range(height)]
    tones = [[None] * width for _ in range(height)]

    for samples, tone in series_list:
        pts = list(samples)[-sub_w:]
        offset = sub_w - len(pts)
        prev = None
        for idx, val in enumerate(pts):
            if val is None:
                prev = None
                continue
            sx = offset + idx
            ratio = min(1.0, max(0.0, val / ceil_val))
            sy = bottom - round(bottom * ratio)
            if prev is None:
                dots[sy // 4][sx // 2] |= _BRAILLE_DOTS[sx % 2][sy % 4]
                tones[sy // 4][sx // 2] = tone
            else:
                for bx, by in _bresenham(prev[0], prev[1], sx, sy):
                    dots[by // 4][bx // 2] |= _BRAILLE_DOTS[bx % 2][by % 4]
                    tones[by // 4][bx // 2] = tone
            prev = (sx, sy)

    warn_row = None
    if warn_at is not None and 0 < warn_at < ceil_val:
        warn_sy = bottom - round(bottom * (warn_at / ceil_val))
        warn_row = warn_sy // 4
    mid_row = height // 2 if height >= 3 else None

    lines = []
    for r in range(height):
        spans = []
        cur_tone = None
        buf = []
        for c in range(width):
            mask = dots[r][c]
            if mask:
                ch = chr(0x2800 + mask)
                t = tones[r][c] or "plain"
            elif r == warn_row:
                ch = glyphs.guide
                t = "warn_guide"
            elif r == mid_row:
                ch = glyphs.guide
                t = "track"
            else:
                ch = " "
                t = "plain"
            if t == cur_tone:
                buf.append(ch)
            else:
                if buf:
                    spans.append(("".join(buf), cur_tone))
                cur_tone = t
                buf = [ch]
        if buf:
            spans.append(("".join(buf), cur_tone))
        lines.append(spans)
    return lines


def _ascii_trace(series_list, width, height, ceil_val, warn_at, glyphs):
    grid = [[(" ", "plain")] * width for _ in range(height)]
    bottom = height - 1
    if warn_at is not None and 0 < warn_at < ceil_val:
        wr = bottom - round(bottom * (warn_at / ceil_val))
        for c in range(width):
            grid[wr][c] = (glyphs.guide, "warn_guide")
    markers = ("*", "o", "+", "x")
    for s_idx, (samples, tone) in enumerate(series_list):
        pts = list(samples)[-width:]
        offset = width - len(pts)
        prev = None
        mark = markers[s_idx % len(markers)]
        for i, val in enumerate(pts):
            if val is None:
                prev = None
                continue
            x = offset + i
            y = bottom - round(bottom * min(1.0, max(0.0, val / ceil_val)))
            if prev is not None and abs(y - prev[1]) > 1:
                step = 1 if y > prev[1] else -1
                for by in range(prev[1] + step, y, step):
                    grid[by][x] = ("|", tone)
            grid[y][x] = (mark, tone)
            prev = (x, y)
    return [[cell for cell in r] for r in grid]


def box_top(left_spans, right_spans, width, border_tone="border", glyphs=UNICODE):
    inner = max(0, width - 2)
    l_len = len(plain(left_spans))
    r_len = len(plain(right_spans))
    if l_len + r_len + 2 > inner:
        right_spans = []
        r_len = 0
    if l_len > inner - 1:
        left_spans = fit(left_spans, max(0, inner - 1), border_tone)
        l_len = len(plain(left_spans))
    lead = glyphs.h if l_len else ""
    fill = max(0, inner - len(lead) - l_len - r_len)
    spans = [(glyphs.tl + lead, border_tone)] + left_spans + [(glyphs.h * fill, border_tone)] + right_spans + [(glyphs.tr, border_tone)]
    return fit(spans, width, border_tone)


def box_bottom(width, border_tone="border", glyphs=UNICODE, left_spans=None, right_spans=None):
    if width < 2:
        return [(glyphs.h * width, border_tone)]
    if not left_spans and not right_spans:
        return [(glyphs.bl + glyphs.h * (width - 2) + glyphs.br, border_tone)]
    inner = width - 2
    ls = left_spans or []
    rs = right_spans or []
    l_len = len(plain(ls))
    r_len = len(plain(rs))
    if l_len + r_len + 2 > inner:
        rs = []
        r_len = 0
    if l_len > inner - 1:
        ls = fit(ls, max(0, inner - 1), border_tone)
        l_len = len(plain(ls))
    lead = glyphs.h if l_len else ""
    fill = max(0, inner - len(lead) - l_len - r_len)
    spans = [(glyphs.bl + lead, border_tone)] + ls + [(glyphs.h * fill, border_tone)] + rs + [(glyphs.br, border_tone)]
    return fit(spans, width, border_tone)


def box(left_spans, right_spans, body_lines, width, border_tone="border", glyphs=UNICODE,
        bottom_left=None, bottom_right=None):
    """Wrap body_lines in a rounded/ASCII box of exact width."""
    inner = max(0, width - 2)
    out = [box_top(left_spans, right_spans, width, border_tone, glyphs)]
    for body in body_lines:
        out.append([(glyphs.v, border_tone)] + fit(body, inner) + [(glyphs.v, border_tone)])
    out.append(box_bottom(width, border_tone, glyphs, bottom_left, bottom_right))
    return out


def hbox(panels, widths, gap=1, total_width=None):
    """Join equal-height styled line panels horizontally with blank gap columns."""
    if not panels:
        return []
    height = max(len(p) for p in panels)
    out = []
    for r in range(height):
        line = []
        for i, (panel, w) in enumerate(zip(panels, widths)):
            if i and gap:
                line.append((" " * gap, "plain"))
            spans = panel[r] if r < len(panel) else []
            line.extend(fit(spans, w))
        if total_width is not None:
            line = fit(line, total_width)
        out.append(line)
    return out


def split_widths(total, count, gap=0):
    """Distribute `total` columns evenly across `count` slots with `gap` between them."""
    if count <= 0:
        return []
    usable = max(0, total - gap * (count - 1))
    base, rem = divmod(usable, count)
    return [base + (1 if i < rem else 0) for i in range(count)]


def overlay_centered(base_lines, modal_lines, width, height):
    """Composite a centered modal box cleanly over base_lines."""
    out = [fit(line, width) for line in base_lines]
    mh = len(modal_lines)
    if mh == 0:
        return out
    mw = len(plain(modal_lines[0]))
    top = max(0, (height - mh) // 2)
    left = max(0, (width - mw) // 2)
    for r, mline in enumerate(modal_lines):
        y = top + r
        if y >= height - 1:
            break
        bg_left = _slice_spans(out[y], 0, left)
        bg_right = _slice_spans(out[y], left + mw, width)
        out[y] = fit(bg_left + fit(mline, mw) + bg_right, width)
    return out


def _slice_spans(spans, start, end):
    if end <= start:
        return []
    out = []
    pos = 0
    for text, tone in spans:
        nxt = pos + len(text)
        if nxt > start and pos < end:
            lo = max(0, start - pos)
            hi = min(len(text), end - pos)
            if hi > lo:
                out.append((text[lo:hi], tone))
        pos = nxt
        if pos >= end:
            break
    return out
