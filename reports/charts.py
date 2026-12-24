"""Small, dependency-free SVG charts for the daily report.

Every function returns an <svg> string that scales to its container width, so a
report is one self-contained HTML file that opens anywhere and prints cleanly.
"""

from html import escape

INK = "#2c2747"
MUTED = "#635c79"
GRID = "#e8e4f0"
ACCENT = "#a5566a"
ACCENT_SOFT = "#d58f86"
TYPICAL = "#b3aac6"
PALETTE = ["#a5566a", "#2f6fb3", "#d9873f", "#7a4fb5", "#0f7f76", "#5c7d18", "#c9a227", "#8a849c"]


def _fmt_money(v):
    if abs(v) >= 1000:
        return f"${v / 1000:.1f}k"
    return f"${v:,.0f}"


def _nice_max(v):
    if v <= 0:
        return 1
    for step in (1, 2, 2.5, 5, 10):
        magnitude = 10 ** (len(str(int(v))) - 1)
        top = step * magnitude
        if top >= v:
            return top
    return v


def line_chart(points, width=880, height=250):
    """points: [{"hour": 6, "today": 120.5, "typical": 98.0}, ...] -> today (area) vs typical (dashed)."""
    if not points:
        return _empty(width, 120, "No sales recorded")
    pad_l, pad_r, pad_t, pad_b = 52, 16, 18, 30
    w, h = width - pad_l - pad_r, height - pad_t - pad_b
    hours = [p["hour"] for p in points]
    lo, hi = min(hours), max(hours)
    span = max(hi - lo, 1)
    top = _nice_max(max(max(p["today"], p["typical"]) for p in points) * 1.08)

    def x(hr):
        return pad_l + (hr - lo) / span * w

    def y(v):
        return pad_t + h - (v / top) * h

    out = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="Revenue by hour">']
    out.append('<defs><linearGradient id="todayFill" x1="0" y1="0" x2="0" y2="1">'
               f'<stop offset="0%" stop-color="{ACCENT_SOFT}" stop-opacity="0.38"/>'
               f'<stop offset="100%" stop-color="{ACCENT_SOFT}" stop-opacity="0.02"/></linearGradient></defs>')
    lead = top / 10 ** (len(str(int(top))) - 1)
    steps = 5 if lead in (5, 2.5) else 4  # keeps every gridline a round number
    for i in range(steps + 1):
        v = top * i / steps
        yy = y(v)
        out.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{GRID}"/>')
        out.append(f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" class="ax">{_fmt_money(v)}</text>')
    for hr in hours:
        if hr % 2 == 0:
            out.append(f'<text x="{x(hr):.1f}" y="{height - 8}" text-anchor="middle" class="ax">{hr:02d}:00</text>')

    typical = " ".join(f"{x(p['hour']):.1f},{y(p['typical']):.1f}" for p in points)
    today = " ".join(f"{x(p['hour']):.1f},{y(p['today']):.1f}" for p in points)
    area = f"{x(lo):.1f},{y(0):.1f} {today} {x(hi):.1f},{y(0):.1f}"
    out.append(f'<polygon points="{area}" fill="url(#todayFill)"/>')
    out.append(f'<polyline points="{typical}" fill="none" stroke="{TYPICAL}" stroke-width="2" '
               f'stroke-dasharray="5 5" stroke-linejoin="round"/>')
    out.append(f'<polyline points="{today}" fill="none" stroke="{ACCENT}" stroke-width="2.6" stroke-linejoin="round"/>')
    peak = max(points, key=lambda p: p["today"])
    if peak["today"] > 0:
        px, py = x(peak["hour"]), y(peak["today"])
        out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="#fff" stroke="{ACCENT}" stroke-width="2.4"/>')
        anchor = "end" if px > width * 0.8 else "start"
        dx = -8 if anchor == "end" else 8
        out.append(f'<text x="{px + dx:.1f}" y="{py - 8:.1f}" text-anchor="{anchor}" class="peak">'
                   f'Peak {peak["hour"]:02d}:00 · {_fmt_money(peak["today"])}</text>')
    out.append("</svg>")
    return "".join(out)


def hbar(rows, label_key, value_key, width=420, color=None, fmt=None, sub_key=None, colors=None):
    """Horizontal bars, largest first. rows: list of dicts."""
    if not rows:
        return _empty(width, 80, "Nothing to show")
    fmt = fmt or (lambda v: f"{v:,.0f}")
    row_h = 34 if sub_key else 28
    pad_l, pad_r = 128, 70
    height = row_h * len(rows) + 4
    top = max(r[value_key] for r in rows) or 1
    w = width - pad_l - pad_r
    out = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img">']
    for i, r in enumerate(rows):
        y0 = i * row_h + 4
        bar_w = max(2.0, r[value_key] / top * w)
        c = (colors or {}).get(r[label_key]) or color or PALETTE[i % len(PALETTE)]
        label = escape(str(r[label_key]))
        out.append(f'<text x="{pad_l - 10}" y="{y0 + 14}" text-anchor="end" class="lb">{label}</text>')
        if sub_key and r.get(sub_key):
            out.append(f'<text x="{pad_l - 10}" y="{y0 + 27}" text-anchor="end" class="ax">{escape(str(r[sub_key]))}</text>')
        out.append(f'<rect x="{pad_l}" y="{y0 + 4}" width="{w}" height="14" rx="7" fill="{GRID}"/>')
        out.append(f'<rect x="{pad_l}" y="{y0 + 4}" width="{bar_w:.1f}" height="14" rx="7" fill="{c}"/>')
        out.append(f'<text x="{width - 4}" y="{y0 + 15}" text-anchor="end" class="val">{escape(fmt(r[value_key]))}</text>')
    out.append("</svg>")
    return "".join(out)


def donut(parts, size=180, label="", fmt=None):
    """parts: [(name, value)], drawn as a ring with the total in the middle. Returns (svg, legend_html)."""
    fmt = fmt or _fmt_money
    total = sum(v for _, v in parts)
    if total <= 0:
        return _empty(size, size, "No sales"), ""
    import math

    r_out, r_in = size / 2 - 4, size / 2 - 30
    cx = cy = size / 2
    angle = -math.pi / 2
    out = [f'<svg viewBox="0 0 {size} {size}" class="donut" role="img">']
    for i, (_name, v) in enumerate(parts):
        frac = v / total
        if frac <= 0:
            continue
        end = angle + frac * 2 * math.pi - (0.012 if frac < 1 else 0.0001)
        large = 1 if frac > 0.5 else 0
        p = [
            (cx + r_out * math.cos(angle), cy + r_out * math.sin(angle)),
            (cx + r_out * math.cos(end), cy + r_out * math.sin(end)),
            (cx + r_in * math.cos(end), cy + r_in * math.sin(end)),
            (cx + r_in * math.cos(angle), cy + r_in * math.sin(angle)),
        ]
        d = (f"M{p[0][0]:.2f},{p[0][1]:.2f} A{r_out},{r_out} 0 {large} 1 {p[1][0]:.2f},{p[1][1]:.2f} "
             f"L{p[2][0]:.2f},{p[2][1]:.2f} A{r_in},{r_in} 0 {large} 0 {p[3][0]:.2f},{p[3][1]:.2f} Z")
        out.append(f'<path d="{d}" fill="{PALETTE[i % len(PALETTE)]}"/>')
        angle += frac * 2 * math.pi
    out.append(f'<text x="{cx}" y="{cy - 2}" text-anchor="middle" class="donut-v">{fmt(total)}</text>')
    out.append(f'<text x="{cx}" y="{cy + 16}" text-anchor="middle" class="ax">{escape(label)}</text>')
    out.append("</svg>")
    legend = "".join(
        f'<li><i style="background:{PALETTE[i % len(PALETTE)]}"></i><span>{escape(name)}</span>'
        f'<b>{v / total * 100:.0f}%</b></li>' for i, (name, v) in enumerate(parts))
    return "".join(out), f'<ul class="legend">{legend}</ul>'


def spark_bars(values, width=120, height=28, color=ACCENT_SOFT):
    if not values:
        return ""
    top = max(values) or 1
    bw = width / len(values)
    bars = "".join(
        f'<rect x="{i * bw + 1:.1f}" y="{height - v / top * height:.1f}" width="{bw - 2:.1f}" '
        f'height="{v / top * height:.1f}" rx="1.5" fill="{color}"/>' for i, v in enumerate(values))
    return f'<svg viewBox="0 0 {width} {height}" class="spark">{bars}</svg>'


def _empty(width, height, text):
    return (f'<svg viewBox="0 0 {width} {height}" class="chart"><text x="{width / 2}" y="{height / 2}" '
            f'text-anchor="middle" class="ax">{escape(text)}</text></svg>')
