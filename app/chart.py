"""
Charts drawn from an active table's columns, as SVG.

A table keeps its charts beside its columns (content.clean_charts): each names a kind
(line, scatter or bar), the column along the bottom (x) and the columns to plot (y), by
their letters. The values are the table's own, worked out as the page shows them
(sheet.compute): a scaled column plots its amounts for the reactions set, a formula
column its answers, and a cell still waiting for a value is left out rather than drawn
as nothing. A row with nothing to plot is skipped.

One drawing, made here, serves the page (POST /api/chart) and the exports, so a chart
looks the same wherever it is seen.

- Line and scatter: numbers along the bottom are a scale, in order of their value; words
  (a sample's name, a genotype) are places along it, in the table's order.
- Bar: one group of bars per row, labelled with what that row has in the x column.
"""

import math
from html import escape
from typing import Any, Dict, List, Optional, Tuple

from app import content, palettes, sheet

WIDTH, HEIGHT = 640, 360
FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
# The suite's colours, in an order that people with the common colour-blindnesses can tell
# apart (blue, orange, green, plum...); each series also has its own marker.
PALETTE = palettes.TRELLIS
MARKERS = ['circle', 'square', 'triangle', 'diamond']
INK, MUTED, GRID, AXIS = '#2b2620', '#6f665c', '#efe9df', '#b5ab9d'


def _index(letter: str) -> int:
    return sheet.col_index(letter)


def colour_of(chart: dict, k: int) -> str:
    """The colour of a chart's k-th plotted column: the one chosen for it, else its colour set's for its place."""
    ys = chart.get('y') or []
    chosen = (chart.get('colors') or {}).get(ys[k]) if k < len(ys) else None
    if chosen:
        return chosen
    if chart.get('scheme'):
        return chart['scheme'][k % len(chart['scheme'])]
    return palettes.colours(chart.get('palette') or palettes.DEFAULT, max(len(ys), k + 1))[k]


def _value(cell: dict) -> Any:
    v = cell.get('value')
    if cell.get('error') or v is None or v is sheet.PENDING:
        return None
    if isinstance(v, str) and not v.strip():
        return None
    return v


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _label(v: Any) -> str:
    """What a cell says, as words. The table's values are plain text already (its markup taken off as
    it was worked out), so only a link ([label](stock:GL-C-0003)) is left to read as its label."""
    if _is_number(v):
        return sheet.show(v)
    return content.CELL_LINK.sub(lambda m: m.group(0)[1:m.group(0).rindex('](')], str(v)).strip()


def series(table: dict, chart: dict) -> dict:
    """
    What a chart plots: {x: {name, numeric}, series: [{name, points: [(x, y, row)]}], categories}.
    `x` of a point is a number on a numeric axis, else the index of its category.
    """
    columns = table.get('columns') or []
    shown = sheet.compute(table)
    xc = _index(chart['x'])
    ycs = [_index(y) for y in chart['y']]

    def name(c: int) -> str:
        col = columns[c] or {}
        text = content.cell_text(col.get('name')).strip() or sheet.col_name(c)
        return f'{text} ({col["unit"]})' if col.get('unit') else text

    rows = []
    for r, line in enumerate(shown):
        x = _value(line[xc]) if xc < len(line) else None
        ys = [(_value(line[c]) if c < len(line) else None) for c in ycs]
        ys = [y if _is_number(y) else None for y in ys]
        if x is None or all(y is None for y in ys):
            continue
        rows.append((r, x, ys))

    numeric = chart['kind'] != 'bar' and bool(rows) and all(_is_number(x) for _, x, _ in rows)
    categories: List[str] = []
    out = [{'name': name(c), 'points': []} for c in ycs]
    for r, x, ys in rows:
        if numeric:
            at = float(x)
        else:
            categories.append(_label(x))
            at = float(len(categories) - 1)
        for k, y in enumerate(ys):
            if y is not None:
                out[k]['points'].append((at, float(y), r))
    if numeric and chart['kind'] == 'line':
        for s in out:
            s['points'].sort(key=lambda p: p[0])
    return {'x': {'name': name(xc), 'numeric': numeric}, 'series': out, 'categories': categories}


def nice_ticks(lo: float, hi: float, count: int = 6) -> Tuple[float, float, List[float]]:
    """Round numbers to mark an axis from lo to hi with about `count` ticks: (start, end, ticks)."""
    if hi < lo:
        lo, hi = hi, lo
    if hi == lo:
        pad = abs(lo) * 0.1 or 1.0
        lo, hi = lo - pad, hi + pad
    raw = (hi - lo) / max(count - 1, 1)
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw * 0.999)
    start = math.floor(lo / step + 1e-9) * step
    end = math.ceil(hi / step - 1e-9) * step
    n = int(round((end - start) / step))
    return start, end, [start + i * step for i in range(n + 1)]


def tick_label(v: float, step: float) -> str:
    if abs(v) < step * 1e-6:
        v = 0.0
    if v != 0 and (abs(v) >= 1e6 or abs(v) < 1e-4):
        return f'{v:.3g}'
    # As many decimals as the step needs to be written exactly: 2.5 needs one, 0.25 two.
    decimals = next((d for d in range(7) if abs(round(step, d) - step) <= step * 1e-6), 6) if step > 0 else 0
    text = f'{v:.{decimals}f}'
    return text.rstrip('0').rstrip('.') if '.' in text else text      # 5, not 5.0, as Excel shows it


def _text_width(text: str, size: float = 12) -> float:
    return len(text) * size * 0.56


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _marker(shape: str, x: float, y: float, colour: str, tip: str) -> str:
    tip = f'<title>{escape(tip)}</title>'
    if shape == 'square':
        return f'<rect x="{x - 3.5:.1f}" y="{y - 3.5:.1f}" width="7" height="7" fill="{colour}">{tip}</rect>'
    if shape == 'triangle':
        return f'<path d="M{x:.1f},{y - 4.5:.1f}L{x + 4.5:.1f},{y + 3.5:.1f}L{x - 4.5:.1f},{y + 3.5:.1f}Z" fill="{colour}">{tip}</path>'
    if shape == 'diamond':
        return f'<path d="M{x:.1f},{y - 4.5:.1f}L{x + 4.5:.1f},{y:.1f}L{x:.1f},{y + 4.5:.1f}L{x - 4.5:.1f},{y:.1f}Z" fill="{colour}">{tip}</path>'
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{colour}">{tip}</circle>'


def _empty(message: str, width: int, height: int) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{escape(message)}" font-family=\'{FONT}\'>'
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="6" fill="#ffffff" stroke="{GRID}"/>'
            f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" font-size="13" fill="{MUTED}">{escape(message)}</text></svg>')


def svg(table: dict, chart: dict, width: int = WIDTH, height: int = HEIGHT) -> Tuple[str, int]:
    """The chart as SVG, and how many points it shows."""
    data = series(table, chart)
    points = sum(len(s['points']) for s in data['series'])
    if not points:
        return _empty('Nothing to plot yet: fill in numbers in the columns this chart shows.', width, 90), 0

    kind = chart['kind']
    numeric = data['x']['numeric']
    cats = data['categories']
    ys = [p[1] for s in data['series'] for p in s['points']]
    y0, y1 = min(ys), max(ys)
    if kind == 'bar':
        y0, y1 = min(y0, 0.0), max(y1, 0.0)
    ystart, yend, yticks = nice_ticks(y0, y1)
    ystep = yticks[1] - yticks[0] if len(yticks) > 1 else 1.0
    ylabels = [tick_label(t, ystep) for t in yticks]

    if numeric:
        xs = [p[0] for s in data['series'] for p in s['points']]
        xstart, xend, xticks = nice_ticks(min(xs), max(xs))
        xstep = xticks[1] - xticks[0] if len(xticks) > 1 else 1.0

    title = chart.get('title') or ''
    many = len(data['series']) > 1
    top = 14 + (24 if title else 0) + (22 if many else 0)
    left = 18 + max(_text_width(t) for t in ylabels) + 8 + 18
    bottom = 50
    right = 18
    pw, ph = width - left - right, height - top - bottom

    def sy(v: float) -> float:
        return top + ph - (v - ystart) / (yend - ystart) * ph

    if numeric:
        def sx(v: float) -> float:
            return left + (v - xstart) / (xend - xstart) * pw
    else:
        slot = pw / max(len(cats), 1)

        def sx(v: float) -> float:
            return left + slot * (v + 0.5)

    out: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{escape(title or "Chart")}" font-family=\'{FONT}\' font-size="12">',
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="6" fill="#ffffff" stroke="{GRID}"/>',
    ]
    if title:
        out.append(f'<text x="{width / 2}" y="24" text-anchor="middle" font-size="14" font-weight="600" fill="{INK}">'
                   f'{escape(_short(title, 80))}</text>')
    if many:
        # The legend, in a row above the plot.
        x, y = left, top - 12
        for k, s in enumerate(data['series']):
            colour, shape = colour_of(chart, k), MARKERS[k % len(MARKERS)]
            label = _short(s['name'], 28)
            if kind == 'bar':
                out.append(f'<rect x="{x:.1f}" y="{y - 5:.1f}" width="10" height="10" fill="{colour}"/>')
            else:
                out.append(_marker(shape, x + 5, y, colour, s['name']))
            out.append(f'<text x="{x + 14:.1f}" y="{y + 4:.1f}" fill="{INK}">{escape(label)}</text>')
            x += 14 + _text_width(label) + 18

    # Grid and the y axis's numbers.
    for t, label in zip(yticks, ylabels):
        y = sy(t)
        out.append(f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{left + pw:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
        out.append(f'<text x="{left - 6:.1f}" y="{y + 4:.1f}" text-anchor="end" fill="{MUTED}">{escape(label)}</text>')
    # The x axis's numbers or names; names thinned out when they would run into each other.
    if numeric:
        for t in xticks:
            x = sx(t)
            out.append(f'<line x1="{x:.1f}" y1="{top + ph:.1f}" x2="{x:.1f}" y2="{top + ph + 4:.1f}" stroke="{AXIS}"/>')
            out.append(f'<text x="{x:.1f}" y="{top + ph + 17:.1f}" text-anchor="middle" fill="{MUTED}">'
                       f'{escape(tick_label(t, xstep))}</text>')
    else:
        limit = max(3, int(slot / 7))
        widest = max(_text_width(_short(c, limit)) for c in cats) if cats else 0
        every = max(1, math.ceil((widest + 8) / slot)) if slot else 1
        for i, c in enumerate(cats):
            if i % every:
                continue
            x = sx(i)
            out.append(f'<text x="{x:.1f}" y="{top + ph + 17:.1f}" text-anchor="middle" fill="{MUTED}">'
                       f'<title>{escape(c)}</title>{escape(_short(c, limit * every))}</text>')
    # Axes: the bottom one at zero when zero is in view (bars stand on it), else at the foot.
    base = sy(0.0) if ystart <= 0 <= yend else top + ph
    out.append(f'<line x1="{left:.1f}" y1="{top:.1f}" x2="{left:.1f}" y2="{top + ph:.1f}" stroke="{AXIS}"/>')
    out.append(f'<line x1="{left:.1f}" y1="{base:.1f}" x2="{left + pw:.1f}" y2="{base:.1f}" stroke="{AXIS}"/>')
    # Axis titles: the columns' names unless the chart gives its own.
    xname = chart.get('xLabel') or data['x']['name']
    yname = chart.get('yLabel') or (data['series'][0]['name'] if not many else '')
    out.append(f'<text x="{left + pw / 2:.1f}" y="{height - 10}" text-anchor="middle" fill="{INK}">'
               f'{escape(_short(xname, 70))}</text>')
    if yname:
        cy = top + ph / 2
        out.append(f'<text x="16" y="{cy:.1f}" text-anchor="middle" fill="{INK}" transform="rotate(-90 16 {cy:.1f})">'
                   f'{escape(_short(yname, 50))}</text>')

    xname_tip = data['x']['name']
    for k, s in enumerate(data['series']):
        colour, shape = colour_of(chart, k), MARKERS[k % len(MARKERS)]

        def tip(p) -> str:
            at = sheet.show(p[0]) if numeric else cats[int(p[0])]
            return f'{s["name"]}: {sheet.show(p[1])} at {xname_tip} {at} (row {p[2] + 1})'

        if kind == 'bar':
            group = len(data['series'])
            bw = min(36.0, slot * 0.8 / group)
            for p in s['points']:
                x = sx(p[0]) - bw * group / 2 + bw * k
                y, z = sy(p[1]), base
                out.append(f'<rect x="{x:.1f}" y="{min(y, z):.1f}" width="{max(bw - 1, 1):.1f}" height="{abs(z - y):.1f}" '
                           f'fill="{colour}"><title>{escape(tip(p))}</title></rect>')
            continue
        if kind == 'line' and len(s['points']) > 1:
            path = ' '.join(f'{sx(p[0]):.1f},{sy(p[1]):.1f}' for p in s['points'])
            out.append(f'<polyline points="{path}" fill="none" stroke="{colour}" stroke-width="2" stroke-linejoin="round"/>')
        for p in s['points']:
            out.append(_marker(shape, sx(p[0]), sy(p[1]), colour, tip(p)))
    out.append('</svg>')
    return ''.join(out), points


def draw(table: Any, chart: Any) -> Dict[str, Any]:
    """A chart of a table sent from the page, both cleaned as a saved page's would be: {svg, points}."""
    table = table if isinstance(table, dict) else {}
    columns = [c if isinstance(c, dict) else {} for c in (table.get('columns') or [])[:content.MAX_COLUMNS]]
    columns = [{'name': c.get('name'), 'kind': c.get('kind') if c.get('kind') in content.COLUMN_KINDS else 'text',
                'unit': content._text(c.get('unit'), 30), 'formula': content._text(c.get('formula'), 500)} for c in columns]
    rows = []
    for row in (table.get('rows') or [])[:content.MAX_ROWS]:
        cells = row.get('cells') if isinstance(row, dict) and isinstance(row.get('cells'), list) else []
        rows.append({'cells': [v if isinstance(v, (str, int, float, dict)) or v is None else None
                               for v in cells[:len(columns)]]})
    scale = table.get('scale') if isinstance(table.get('scale'), dict) else None
    clean = {'columns': columns, 'rows': rows, 'scale': scale}
    charts = content.clean_charts([chart], len(columns))
    if not charts:
        raise ValueError('Choose a column along the bottom and at least one other column to plot')
    picture, points = svg(clean, charts[0])
    return {'svg': picture, 'points': points}


def of_table(block: dict) -> List[str]:
    """The drawings of a saved table's charts, in its order, for the exports (a chart with nothing to plot yet is left out)."""
    out = []
    for chart in content.clean_charts(block.get('charts'), len(block.get('columns') or [])):
        try:
            picture, points = svg(block, chart)
        except Exception:       # a chart that cannot be drawn should not stop the export
            continue
        if points:
            out.append(picture)
    return out


def png(picture: str, scale: float = 2.0) -> bytes:
    """
    A chart's SVG as a PNG, for Word, which does not take SVG: laid out by WeasyPrint (as the PDF exports
    are, so the two look the same) and drawn by PDFium at `scale` times its size (the PDF counts points, 72 to the inch; the SVG pixels, 96).
    """
    import io
    import re

    import pypdfium2
    from weasyprint import HTML

    size = re.search(r'width="(\d+)" height="(\d+)"', picture)
    w, h = (int(size.group(1)), int(size.group(2))) if size else (WIDTH, HEIGHT)
    page = (f'<style>@page {{ size: {w}px {h}px; margin: 0 }} body {{ margin: 0 }} svg {{ display: block }}</style>{picture}')
    pdf = pypdfium2.PdfDocument(HTML(string=page, url_fetcher=_fetch_nothing).write_pdf())
    try:
        image = pdf[0].render(scale=scale * 96 / 72).to_pil()
    finally:
        pdf.close()
    out = io.BytesIO()
    image.convert('RGB').save(out, 'PNG', optimize=True, dpi=(96 * scale, 96 * scale))
    return out.getvalue()


def _fetch_nothing(url: str, *args, **kwargs):
    raise ValueError('A chart fetches nothing')
