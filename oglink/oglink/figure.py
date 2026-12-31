"""Small line and bar figures as SVG text: the ones on the results page, and the same ones as files for a paper or a slide.

Every figure carries its own title, its unit on the axis and the name of each line at its end, so it can be read alone. The page
colours the classes for light and dark; a file has the light colours in it (``alone``).
"""
from __future__ import annotations

import math
from html import escape
from itertools import pairwise

COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600")
STYLE = ("text{font-family:Helvetica,Arial,sans-serif;fill:#666;font-size:11px}.t{fill:#191919;font-size:13px;font-weight:600}.v{fill:#191919}"
         ".g{stroke:#e7e7e7}.z{stroke:#8a8a8a}.r{fill:#191919;fill-opacity:.05}.n{font-size:9.5px}"
         + "".join(f".l{i}{{fill:none;stroke:{c};stroke-width:2;stroke-linejoin:round}}.b{i}{{fill:{c}}}" for i, c in enumerate(COLORS)))
PARTS = {"Coal": "#4a4a4a", "Oil": "#8c8c8c", "Gas": "#f47230", "Nuclear": "#ee7fac", "Hydro": "#257de0", "Geothermal": "#ec4647", "Biomass": "#008a17",
         "Solar": "#f2a600", "Wind": "#00b894", "Other": "#bdbdbd"}      # where electricity comes from: one colour each, everywhere
W, H = 360, 190


def number(v, digits, unit="", sign=True) -> str:
    """-0.5% , +2,285 : with its sign, and no minus before a zero."""
    x = round(float(v), digits) + 0.0
    mark = "\u2212" if x < 0 else "+" if x > 0 and sign else ""
    return f"{mark}{abs(x):,.{digits}f}{unit}"


def _ticks(lo, hi) -> list:
    raw = (hi - lo) / 3 or 1.0
    p = 10 ** math.floor(math.log10(raw))
    step = next(k * p for k in (1, 2, 2.5, 5, 10) if k * p >= raw * 0.999)
    a, b = math.floor(lo / step + 1e-9), math.ceil(hi / step - 1e-9)
    return [k * step for k in range(a, max(b, a + 1) + 1)]


def _wide(text, size=11) -> float:
    return 0.61 * size * len(text)


def _apart(ys, gap, low, high) -> list:
    """The same heights, moved as little as needed to be ``gap`` apart and within the frame."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for a, b in pairwise(order):
        out[b] = max(out[b], out[a] + gap)
    if order:
        over = max(0.0, out[order[-1]] - high)
        for i in reversed(order):
            out[i] -= over
            over = max(0.0, min(over, low - out[i] if out[i] < low else over))
    return out


def _head(title, unit) -> list:
    return [f'<text class="t" x="0" y="12">{escape(title)}</text>', f'<text x="0" y="28">{escape(unit)}</text>']


def lines(title, unit, series, *, digits=1, suffix="", sign=True, since=None) -> str:
    """``series``: [(name, [[year, value], ..])]. ``suffix`` goes on the axis and on the last value ("%"). The years from ``since`` on are shaded:
    the economy's debt rule works in them. One line alone also says its value in the year before."""
    series = [(n, [(int(y), float(v)) for y, v in path]) for n, path in series if path]
    many = len(series) > 1
    values = [v for _, p in series for _, v in p] + ([0.0] if sign else [])
    ticks = _ticks(min(values), max(values))
    few = max(0, -math.floor(math.log10(ticks[1] - ticks[0]) + 1e-9)) if ticks[1] - ticks[0] < 1 else 0
    few += round((ticks[1] - ticks[0]) * 10 ** few, 9) % 1 > 0
    digits = max(digits, few)                                           # small numbers are said as finely as the axis is
    ends = [(f"{n} " if many else "") + number(p[-1][1], digits, suffix, sign) for n, p in series]
    names = [number(t, few, suffix, sign) for t in ticks]
    below = many and max(map(_wide, ends)) > 125                        # long names go under the figure, not beside it
    left, right = max(map(_wide, names)) + 10, W - (12 if below else max(map(_wide, ends)) + 8)
    x0, x1 = min(y for _, p in series for y, _ in p), max(y for _, p in series for y, _ in p)
    ruled = bool(since) and x0 < since <= x1
    top, bottom, high = 48 if ruled else 42, H - 18, H + (15 * len(series) + 4 if below else 0)

    def x(year):
        return left + (year - x0) / ((x1 - x0) or 1) * (right - left)

    def y(v):
        return bottom - (v - ticks[0]) / (ticks[-1] - ticks[0]) * (bottom - top)
    out = _head(title, unit)
    if ruled:
        edge = x(since - 0.5)
        out.append(f'<rect class="r" x="{edge:.1f}" y="{top}" width="{right - edge:.1f}" height="{bottom - top}"/>'
                   f'<text class="n" x="{edge + 3:.1f}" y="{top - 3}">debt rule from {since}</text>')
        before = dict(series[0][1]).get(since - 1)
        if not many and before is not None:
            out.append(f'<text class="n v" x="{edge - 4:.1f}" y="{top - 3}" text-anchor="end">{since - 1}: {number(before, digits, suffix, sign)}</text>')
    for t, name in zip(ticks, names):
        kind = "z" if abs(t) < 1e-12 and sign else "g"
        out.append(f'<line class="{kind}" x1="{left:.1f}" x2="{right:.1f}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                   f'<text x="{left - 5:.1f}" y="{y(t) + 4:.1f}" text-anchor="end">{name}</text>')
    marks = [t for t in range(x0, x1 + 1) if t % 10 == 0]
    out += [f'<text x="{min(x(t), W - _wide(str(t)) / 2 - 1):.1f}" y="{H - 3}" text-anchor="middle">{t}</text>' for t in marks if x(t) - left > 8 or t == x0]
    for i, (_, p) in enumerate(series):
        out.append(f'<path class="l{i % 4}" d="' + "".join(f"{'L' if k else 'M'}{x(a):.1f} {y(b):.1f}" for k, (a, b) in enumerate(p)) + '"/>')
    for i, text in enumerate(ends if below else ()):
        out.append(f'<rect class="b{i % 4}" x="0" y="{H + 9 + 15 * i}" width="8" height="3"/><text class="v" x="13" y="{H + 14 + 15 * i}">{escape(text)}</text>')
    for i, (at, text) in enumerate(() if below else zip(_apart([y(p[-1][1]) for _, p in series], 13, top, bottom), ends)):
        out.append((f'<rect class="b{i % 4}" x="{right + 3:.1f}" y="{at - 4:.1f}" width="3" height="8"/>' if many else "")
                   + f'<text class="v" x="{right + (9 if many else 5):.1f}" y="{at + 4:.1f}">{escape(text)}</text>')
    half = (right - left) / ((x1 - x0) or 1) / 2
    by = [dict(p) for _, p in series]
    for t in range(x0, x1 + 1):                                         # what a mouse reads in each year
        said = [(f"{n}: " if many else "") + number(p[t], digits, suffix, sign) for (n, _), p in zip(series, by) if t in p]
        out.append(f'<rect class="h" x="{x(t) - half:.1f}" y="{top}" width="{2 * half:.1f}" height="{bottom - top}" fill="transparent">'
                   f'<title>{t}: {escape(", ".join(said))}</title></rect>')
    return _svg(out, title, unit, ends, x1, high)


def shares(title, unit, groups, order) -> str:
    """Bars that fill to 100%. ``groups``: [(year, [(name, {part: share})])], two bars a year; ``order``: the parts, the lowest first."""
    top, bottom, right = 52, H - 18, W - max(_wide(p) for p in order) - 14
    out, bar, last = _head(title, unit), min(44.0, right / max(1, len(groups)) / 2.6), None
    for g, (year, pair) in enumerate(groups):
        mid = right * (g + 0.5) / len(groups)
        for k, (name, part) in enumerate(pair):
            x, at = mid + (k - 1) * (bar + 2) + 1, bottom
            for p in order:
                high = part.get(p, 0.0) / 100 * (bottom - top)
                if high <= 0:
                    continue
                at -= high
                out.append(f'<rect fill="{PARTS[p]}" x="{x:.1f}" y="{at:.1f}" width="{bar:.1f}" height="{max(0.4, high - 0.7):.1f}">'
                           f'<title>{year}, {escape(name)}: {escape(p)} {part[p]:.0f}%</title></rect>')
                if high > 13:
                    out.append(f'<text class="w" x="{x + bar / 2:.1f}" y="{at + high / 2 + 4:.1f}" text-anchor="middle" style="fill:#fff">{part[p]:.0f}</text>')
            if g == 0:
                out.append(f'<text x="{x + bar / 2:.1f}" y="{top - 5}" text-anchor="middle">{escape(name)}</text>')
            last = part
        out.append(f'<text x="{mid:.1f}" y="{H - 3}" text-anchor="middle">{year}</text>')
    at, ys = bottom, []
    for p in order:
        high = (last or {}).get(p, 0.0) / 100 * (bottom - top)
        ys.append(at - high / 2)
        at -= high
    for p, y in zip(order, _apart(ys, 13, top, bottom)):
        out.append(f'<rect fill="{PARTS[p]}" x="{right + 2:.1f}" y="{y - 4:.1f}" width="3" height="8"/><text class="v" x="{right + 8:.1f}" y="{y + 4:.1f}">{escape(p)}</text>')
    return _svg(out, title, unit, [], "")


def _svg(parts, title, unit, ends, year, high=H) -> str:
    said = f"{title}, {unit}" + (f". In {year}: {', '.join(ends)}" if ends else "")
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {high}" role="img" aria-label="{escape(said)}">{"".join(parts)}</svg>'


def alone(svg) -> str:
    """The figure as a file of its own."""
    head, rest = svg.split(">", 1)
    return f'{head}><style>{STYLE}</style><rect width="100%" height="100%" fill="#fff"/>{rest}'
