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

import csv
import io
import math
import re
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
    What a chart plots: {x: {name, numeric}, series: [{name, points: [(x, y, row)], err: {row: size}}], categories,
    columns: the plotted columns' names, by: the replicates' column's name or None}.
    `x` of a point is a number on a numeric axis, else the index of its category; `err` the error bar of each
    row's value, from the column chosen for it (chart['err'], by plotted column's letter).

    Repeats combined by a column of their own (chart['by'], a genotype say): each plotted column is a series
    per value in it, in the order they first come, named for it ("wt"; "OD600 · wt" with several columns), so
    each genotype is a line or a set of bars of its own. An empty cell there is its own group, "(blank)".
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
    by = _index(chart['by']) if chart.get('combine') and chart.get('by') else None
    if by is not None:
        group = {}
        for r, line in enumerate(shown):
            v = _value(line[by]) if by < len(line) else None
            group[r] = group_label(v)
        split = []
        for s in out:
            parts: Dict[str, dict] = {}
            for p in s['points']:
                g = group[p[2]]
                part = parts.setdefault(g, {'name': g if len(out) == 1 else f'{s["name"]} · {g}', 'points': [], 'err': {}})
                part['points'].append(p)
                if p[2] in s['err']:
                    part['err'][p[2]] = s['err'][p[2]]
            split.extend(parts.values())
        names = [s['name'] for s in out]
        out = split
    else:
        names = [s['name'] for s in out]
    if numeric and chart['kind'] == 'line':
        for s in out:
            s['points'].sort(key=lambda p: p[0])
    return {'x': {'name': name(xc), 'numeric': numeric}, 'series': out, 'categories': categories,
            'columns': names, 'by': name(by) if by is not None else None}


def group_label(v: Any) -> str:
    """A replicates' group as the chart names it: what the cell says (as R reads it from the CSV), or (blank)."""
    if v is None:
        return '(blank)'
    return rplot.r_number(float(v)) if _is_number(v) else (_label(v) or '(blank)')


def _empty(message: str, width: int, height: int) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{escape(message)}" font-family=\'{FONT}\' font-size="13">'
            f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="6" fill="#ffffff" stroke="{GRID}"/>'
            f'<text x="{width / 2}" y="{height / 2 + 4}" text-anchor="middle" fill="{MUTED}">{escape(message)}</text></svg>')


NOTHING = 'Nothing to plot yet: fill in numbers in the columns this chart shows.'


def _r_names(columns: list) -> List[str]:
    """
    The table's columns as an R data frame's names: letters, digits and _, starting with a letter
    ("OD600", "Time_h", "Per_reaction"), the column's letter when its name gives none, each once,
    and never "row", which is the table's row number.
    """
    out: List[str] = []
    for c, col in enumerate(columns):
        name = re.sub(r'[^A-Za-z0-9]+', '_', content.cell_text((col or {}).get('name')) or '').strip('_')
        name = name if name and name[0].isalpha() else (f'{sheet.col_name(c)}_{name}' if name else sheet.col_name(c))
        base, k = name[:40], 2
        while name.lower() in {n.lower() for n in out} | {'row'}:
            name, k = f'{base}_{k}', k + 1
        out.append(name)
    return out


def _slug(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:40] or 'table'


def frame(table: dict) -> dict:
    """
    The table as R takes it: a CSV with a row per row of the table (its number in `row`), each column's
    values as the page works them out (a formula's answers, a scaled column's amounts), a cell with
    nothing in it, or still to fill in, empty (NA in R), a tick-off column TRUE or FALSE.
    {file, csv, names (by column), numeric (by column: every value in it a number)}.
    """
    columns = table.get('columns') or []
    names = _r_names(columns)
    numeric = [True] * len(columns)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['row'] + names)
    for r, line in enumerate(sheet.compute(table)):
        cells = []
        for c, col in enumerate(columns):
            cell = line[c] if c < len(line) else {}
            if (col or {}).get('kind') == 'check':
                cells.append('TRUE' if cell.get('value') else 'FALSE')
                numeric[c] = False
                continue
            v = _value(cell)
            if v is None:
                cells.append('')
            elif _is_number(v):
                cells.append(rplot.r_number(float(v)))
            else:
                cells.append(_label(v))
                numeric[c] = False
        if any(v not in ('', 'FALSE') for v in cells):
            writer.writerow([r + 1] + cells)
    title = content.cell_text(table.get('title') or '').strip()
    return {'file': f'{_slug(title)}.csv', 'csv': out.getvalue(), 'names': names, 'numeric': numeric, 'title': title}


def code(table: dict, chart: dict) -> Tuple[Optional[str], int]:
    """The chart's R script and how many values it plots (no script when there is nothing to plot yet)."""
    made = r_files(table, chart)
    return (made['script'], made['points']) if made else (None, 0)


def r_files(table: dict, chart: dict) -> Optional[dict]:
    """What R gets for a chart: {script, files: {its CSV's name: the CSV}, points}; None with nothing to plot yet."""
    data = series(table, chart)
    points = sum(len(s['points']) for s in data['series'])
    if not points:
        return None
    n = len(data['series'])
    if data['by']:
        # Series by replicates' group: the chart's colour set in turn (colours chosen for a column are one each).
        colours = ([chart['scheme'][k % len(chart['scheme'])] for k in range(n)] if chart.get('scheme')
                   else palettes.colours(chart.get('palette') or palettes.DEFAULT, n))
    else:
        colours = [colour_of(chart, k) for k in range(n)]
    table_frame = frame(table)
    return {'script': rplot.script(data, chart, colours, table_frame), 'points': points,
            'files': {table_frame['file']: table_frame['csv']}}


def run(table: dict, chart: dict) -> Optional[dict]:
    """The chart worked out and drawn by R: {svg, output}; None with nothing to plot yet."""
    made = r_files(table, chart)
    return rplot.run(made['script'], made['files']) if made else None


def svg(table: dict, chart: dict) -> Tuple[str, int]:
    """The chart as SVG, drawn by R, and how many values it plots."""
    made = r_files(table, chart)
    if not made:
        return _empty(NOTHING, WIDTH, 90), 0
    return rplot.run(made['script'], made['files'])['svg'], made['points']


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
