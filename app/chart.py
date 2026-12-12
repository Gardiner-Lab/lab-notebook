"""
Charts of an active table's columns: which values they plot, and their drawings.

A table keeps its charts beside its columns (content.clean_charts): each names a kind
(line, scatter or bar), the column along the bottom (x) and the columns to plot (y), by
their letters, and what to work out (error bars, repeats combined, a fitted line, log
axes). The values are the table's own, worked out as the page shows them
(sheet.compute): a scaled column plots its amounts for the reactions set, a formula
column its answers, and a cell still waiting for a value is left out rather than drawn
as nothing. A row with nothing to plot is skipped.

The chart itself is worked out and drawn by R (app/rplot.py), from a script holding those
values: one drawing serves the page (POST /api/chart), the exports and the chart's "R code"
page, which shows the script and what it printed.

- Line and scatter: numbers along the bottom are a scale, in order of their value; words
  (a sample's name, a genotype) are places along it, in the table's order.
- Bar: one group of bars per row, labelled with what that row has in the x column.
"""

import math
from html import escape
from typing import Any, Dict, List, Optional, Tuple

from app import content, palettes, rplot, sheet

WIDTH, HEIGHT = rplot.WIDTH, rplot.HEIGHT
FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'
# The suite's colours, in an order that people with the common colour-blindnesses can tell
# apart (blue, orange, green, plum...); each series also has its own marker (rplot.SHAPES).
PALETTE = palettes.TRELLIS
INK, MUTED, GRID = rplot.INK, rplot.MUTED, rplot.GRID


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
    What a chart plots: {x: {name, numeric}, series: [{name, points: [(x, y, row)], err: {row: size}}], categories}.
    `x` of a point is a number on a numeric axis, else the index of its category; `err` the error bar of each
    row's value, from the column chosen for it (chart['err'], by plotted column's letter).
    """
    columns = table.get('columns') or []
    shown = sheet.compute(table)
    xc = _index(chart['x'])
    ycs = [_index(y) for y in chart['y']]
    errs = [(_index(chart['err'][y]) if (chart.get('err') or {}).get(y) else None) for y in chart['y']]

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
        es = [(_value(line[e]) if e is not None and e < len(line) else None) for e in errs]
        rows.append((r, x, ys, [abs(e) if _is_number(e) else None for e in es]))

    numeric = chart['kind'] != 'bar' and bool(rows) and all(_is_number(x) for _, x, _, _ in rows)
    categories: List[str] = []
    out = [{'name': name(c), 'points': [], 'err': {}} for c in ycs]
    for r, x, ys, es in rows:
        if numeric:
            at = float(x)
        else:
            categories.append(_label(x))
            at = float(len(categories) - 1)
        for k, y in enumerate(ys):
            if y is not None:
                out[k]['points'].append((at, float(y), r))
                if es[k] is not None:
                    out[k]['err'][r] = float(es[k])
    if numeric and chart['kind'] == 'line':
        for s in out:
            s['points'].sort(key=lambda p: p[0])
    return {'x': {'name': name(xc), 'numeric': numeric}, 'series': out, 'categories': categories}


def _empty(message: str, width: int, height: int) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{escape(message)}" font-family=\'{FONT}\' font-size="13">'
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="6" fill="#ffffff" stroke="{GRID}"/>'
            f'<text x="{width / 2}" y="{height / 2 + 4}" text-anchor="middle" fill="{MUTED}">{escape(message)}</text></svg>')


NOTHING = 'Nothing to plot yet: fill in numbers in the columns this chart shows.'


def code(table: dict, chart: dict) -> Tuple[Optional[str], int]:
    """The chart's R script and how many values it plots (no script when there is nothing to plot yet)."""
    data = series(table, chart)
    points = sum(len(s['points']) for s in data['series'])
    if not points:
        return None, 0
    colours = [colour_of(chart, k) for k in range(len(data['series']))]
    return rplot.script(data, chart, colours, content.cell_text(table.get('title') or '').strip()), points


def svg(table: dict, chart: dict) -> Tuple[str, int]:
    """The chart as SVG, drawn by R, and how many values it plots."""
    script, points = code(table, chart)
    if not script:
        return _empty(NOTHING, WIDTH, 90), 0
    return rplot.run(script)['svg'], points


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
    clean = {'columns': columns, 'rows': rows, 'scale': scale, 'title': content._text(table.get('title'), 200)}
    charts = content.clean_charts([chart], len(columns))
    if not charts:
        raise ValueError('Choose a column along the bottom and at least one other column to plot')
    try:
        picture, points = svg(clean, charts[0])
    except rplot.RError as err:
        raise ValueError(str(err))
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
