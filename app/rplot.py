"""
Charts and their analysis, worked out and drawn by R (ggplot2).

For each chart the notebook writes an R script (`script`) that holds the table's values as
the page works them out, does the chart's analysis (repeats combined into a mean with SD or
SE, a straight-line fit, log axes) and draws it. The notebook runs that script as it is
(`run`), so the chart on the page, in the exports and on the chart's "R code" page all come
from the same code, and anyone can run it again in R and get the same.

The script is made only from the table's values and the chart's settings, every text in it
written as an R string (`r_string`), so nothing typed into a table runs as code. Results are
kept by the script's text: the same table and chart draw at once the second time.
"""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import OrderedDict
from html import escape
from typing import Any, Dict, List, Optional

WIDTH, HEIGHT = 640, 360
FONT = 'system-ui, -apple-system, &quot;Segoe UI&quot;, Roboto, sans-serif'
INK, MUTED, GRID = '#2b2620', '#6f665c', '#efe9df'
# Each plotted column's marker, so the columns differ in more than colour: circle, square, triangle, diamond.
SHAPES = [16, 15, 17, 18]
HARNESS = os.path.join(os.path.dirname(__file__), 'r', 'harness.R')
TIMEOUT = 30
_CACHE: 'OrderedDict[str, dict]' = OrderedDict()
_CACHE_SIZE = 256
_LOCK = threading.Lock()
_RUNNING = threading.Semaphore(2)         # R runs at most two at a time


class RError(Exception):
    """R could not run the chart's script; the message says why, in words."""


# --- writing R -----------------------------------------------------------------------

def r_string(text: Any) -> str:
    """Text as an R string literal: quotes, backslashes and control characters escaped."""
    out = []
    for ch in str(text):
        o = ord(ch)
        if ch == '\\':
            out.append('\\\\')
        elif ch == '"':
            out.append('\\"')
        elif ch == '\n':
            out.append('\\n')
        elif ch == '\t':
            out.append('\\t')
        elif o < 32 or o == 127 or 0x2028 <= o <= 0x2029:
            out.append(f'\\u{o:04x}')
        else:
            out.append(ch)
    return '"' + ''.join(out) + '"'


def r_number(v: Optional[float]) -> str:
    if v is None or not math.isfinite(v):
        return 'NA'
    text = repr(float(v))
    return text[:-2] if text.endswith('.0') else text


def _vector(items: List[str], per_line: int = 8, indent: str = '    ') -> str:
    if len(items) <= per_line:
        return 'c(' + ', '.join(items) + ')'
    lines = [', '.join(items[k:k + per_line]) for k in range(0, len(items), per_line)]
    return 'c(\n' + ',\n'.join(indent + '  ' + line for line in lines) + '\n' + indent + ')'


def _comment(text: str) -> str:
    return ' '.join(str(text).split())


def _column_index(letter: str) -> int:
    index = 0
    for ch in letter:
        index = index * 26 + (ord(ch) - 64)
    return index - 1


def script(data: dict, chart: dict, colours: List[str], frame: dict) -> str:
    """
    The R script for a chart. `frame` is chart.frame's: the table as a CSV, which the script reads into a
    data frame, `data`, and the R names of its columns. `data` is chart.series's: each plotted column's
    name and points, and the words along the bottom when they are words.
    """
    kind = chart['kind']
    numeric = data['x']['numeric']
    combine = bool(chart.get('combine'))
    spread = chart.get('spread') if chart.get('spread') in ('sd', 'se') else 'sd'
    log_x = bool(chart.get('logX')) and numeric
    log_y = bool(chart.get('logY'))
    fit = chart.get('fit') == 'linear' and kind != 'bar'
    names = [s['name'] for s in data['series']]
    errs = chart.get('err') or {}
    has_err = combine or bool(errs)
    title = chart.get('title') or ''
    xname = chart.get('xLabel') or data['x']['name']
    many = len(names) > 1
    columns = data.get('columns') or names
    by = chart.get('by') if combine and data.get('by') else None
    yname = chart.get('yLabel') or (columns[0] if len(columns) == 1 else '')

    def column(letter: str, number: bool) -> str:
        """A column of `data`: as numbers (text in it read as NA), or as words."""
        c = _column_index(letter)
        ref = f'data${frame["names"][c]}'
        if number and not frame['numeric'][c]:
            return f'suppressWarnings(as.numeric({ref}))'
        if not number and frame['numeric'][c]:
            return f'as.character({ref})'
        return ref

    lines: List[str] = []
    say = lines.append
    table = frame.get('title') or ''
    say(f'# Chart{" " + r_string(title) if title else ""}'
        f'{" of the table " + r_string(table) if table else ""}, from Lab Notebook.')
    say('# The notebook ran this script to draw the chart and work out its numbers. Run it in R')
    say('# (with ggplot2: install.packages("ggplot2")) to get the same chart, chart.svg, and output.')
    say('library(ggplot2)')
    say('')
    say('# The table, as the page works it out: a row per row of the table (its number in row),')
    say('# a column per column. A cell with nothing in it, or still to be filled in, is NA.')
    say(f'# Keep {frame["file"]} beside this script, or give read.csv its full path.')
    say(f'data <- read.csv({r_string(frame["file"])}, na.strings = "")')
    say('')
    say('# The values plotted, one row each: series is the column plotted, x the value along the bottom'
        + (', err the error bar\'s size.' if has_err and not combine else '.'))
    x = column(chart['x'], numeric)
    parts = []
    for k, letter in enumerate(chart['y']):
        fields = [f'series = {r_string(columns[k])}', f'x = {x}', f'y = {column(letter, True)}']
        if by:
            fields.append(f'group = {column(by, False)}')
        if has_err and not combine:
            fields.append(f'err = abs({column(errs[letter], True)})' if errs.get(letter) else 'err = NA')
        fields.append('row = data$row')
        parts.append('data.frame(' + ', '.join(fields) + ')')
    say('values <- ' + (parts[0] if len(parts) == 1 else 'rbind(\n  ' + ',\n  '.join(parts) + '\n)'))
    say('values <- values[!is.na(values$x) & !is.na(values$y), ]')
    if by:
        say('')
        say(f'# Repeats are told apart by {_comment(data["by"])}: each of its values is a series of its own,')
        say('# in the order they first come in the table.')
        say('values$group[is.na(values$group)] <- "(blank)"')
        say('values$series <- ' + ('paste(values$series, values$group, sep = " \\u00b7 ")' if len(columns) > 1 else 'values$group'))
        say('values$group <- NULL')
        say('values$series <- factor(values$series, levels = unique(values$series))')
    else:
        say(f'values$series <- factor(values$series, levels = c({", ".join(r_string(n) for n in names)}))')
    if not numeric:
        cats = data['categories']
        if not combine and len(set(cats)) < len(cats):
            say('# Rows with the same name along the bottom are each a place of their own, told apart by their row.')
            say('named <- unique(values[c("row", "x")])')
            say('shared <- values$x %in% named$x[duplicated(named$x)]')
            say('values$x[shared] <- paste0(values$x[shared], " (row ", values$row[shared], ")")')
        say('values$x <- factor(values$x, levels = unique(values$x[order(values$row)]))   # in the table\'s order')

    for on, axis in ((log_x, 'x'), (log_y, 'y')):
        if on:
            say('')
            say(f'# A log scale cannot show 0 or less: those values are left out.')
            say(f'gone <- values${axis} <= 0')
            say(f'if (any(gone)) cat("Left out", sum(gone), "value(s) of 0 or less, which the log {axis} axis cannot show.\\n")')
            say('values <- values[!gone, ]')

    if fit:
        lhs = 'log10(y)' if log_y else 'y'
        rhs = 'log10(x)' if log_x else 'x'
        say('')
        say('# A straight line through each column\'s values, by least squares (as SLOPE, INTERCEPT and')
        say('# RSQ in a table work it out)' + (', through their logarithms, so it is straight on the log axes.'
                                               if log_x or log_y else '.'))
        say('fits <- do.call(rbind, lapply(split(values, values$series, drop = TRUE), function(d) {')
        say('  if (length(unique(d$x)) < 2) return(NULL)')
        say(f'  m <- lm({lhs} ~ {rhs}, data = d)')
        say('  data.frame(series = d$series[1], intercept = coef(m)[[1]], slope = coef(m)[[2]],')
        say('             r.squared = summary(m)$r.squared, n = nrow(d))')
        say('}))')
        say('if (!is.null(fits)) {')
        say('  print(fits, row.names = FALSE)')
        say(f'  fits$equation <- sprintf("%s = %s %s %s %s, R\\u00b2 = %.3f", {r_string(lhs)},')
        say(f'    signif(fits$intercept, 4), ifelse(fits$slope < 0, "\\u2212", "+"), signif(abs(fits$slope), 4),')
        say(f'    {r_string("× " + rhs)}, fits$r.squared)')
        say('}')

    if combine:
        what = 'standard deviation (SD)' if spread == 'sd' else 'standard error of the mean (SE)'
        err = 'sd(d$y)' if spread == 'sd' else 'sd(d$y) / sqrt(nrow(d))'
        say('')
        say(f'# Repeats combined: the rows with the same x{" (and the same " + _comment(data["by"]) + ")" if by else ""} are one point, their mean, with the')
        say(f'# {what} as its error bar; n is how many rows.')
        say('plotted <- do.call(rbind, lapply(split(values, list(values$series, values$x), drop = TRUE), function(d) {')
        say(f'  data.frame(series = d$series[1], x = d$x[1], y = mean(d$y), err = if (nrow(d) > 1) {err} else NA,')
        say('             n = nrow(d), row = paste(d$row, collapse = ", "))')
        say('}))')
        say('plotted <- plotted[order(plotted$series, plotted$x), ]')
        say('print(plotted, row.names = FALSE)')
    else:
        say('plotted <- values')

    say('')
    if by:
        say(f'colours <- c({", ".join(r_string(c) for c in colours)})   # the series in turn')
    else:
        say(f'colours <- c({", ".join(f"{r_string(n)} = {r_string(c)}" for n, c in zip(names, colours))})')
    say('')
    lines_of_plot: List[str] = []
    add = lines_of_plot.append
    if kind == 'bar':
        add('ggplot(plotted, aes(x, y, fill = series, group = series))')
        add('geom_col(position = position_dodge(width = 0.8), width = 0.8)')
    else:
        if by:
            say(f'shapes <- rep_len(c({", ".join(str(v) for v in SHAPES)}), {len(names)})')
        else:
            say(f'shapes <- c({", ".join(f"{r_string(n)} = {SHAPES[k % len(SHAPES)]}" for k, n in enumerate(names))})')
        add('ggplot(plotted, aes(x, y, colour = series, shape = series, group = series))')
        if kind == 'line':
            add('geom_line(linewidth = 0.8)')
        add('geom_point(size = 2.6)')
    if has_err:
        low = 'ifelse(y - err > 0, y - err, y)' if log_y else 'y - err'
        if kind == 'bar':
            add(f'geom_errorbar(aes(ymin = {low}, ymax = y + err), position = position_dodge(width = 0.8), '
                f'width = 0.25, colour = {r_string(INK)}, na.rm = TRUE)')
        else:
            add(f'geom_errorbar(aes(ymin = {low}, ymax = y + err), width = {r_number(_cap_width(data, log_x))}, na.rm = TRUE)')
    if fit:
        add('geom_smooth(data = values, method = "lm", formula = y ~ x, se = FALSE, linetype = "dashed", linewidth = 0.6)')
    if kind == 'bar':
        add('scale_fill_manual(values = colours)')
    else:
        add('scale_colour_manual(values = colours)')
        add('scale_shape_manual(values = shapes)')
    if log_x:
        add('scale_x_log10()')
    if log_y:
        add('scale_y_log10()')
    labs = [f'title = {r_string(title) if title else "NULL"}', f'x = {r_string(xname)}',
            f'y = {r_string(yname) if yname else "NULL"}', 'colour = NULL', 'fill = NULL', 'shape = NULL']
    if fit:
        labs.append('caption = if (!is.null(fits)) paste(' + ('paste0(fits$series, ": ", fits$equation)' if many
                                                             else 'fits$equation') + ', collapse = "\\n")')
    add(f'labs({", ".join(labs)})')
    add('theme_minimal(base_size = 12)')
    add('theme(plot.background = element_rect(fill = "white", colour = NA),\n'
        f'        text = element_text(colour = {r_string(INK)}), axis.text = element_text(colour = {r_string(MUTED)}),\n'
        f'        panel.grid.major = element_line(colour = {r_string(GRID)}), panel.grid.minor = element_blank(),\n'
        '        plot.title = element_text(face = "bold", hjust = 0.5), plot.caption = element_text(hjust = 0),\n'
        f'        legend.position = {r_string("top" if many else "none")})')
    say('p <- ' + ' +\n  '.join(lines_of_plot))
    say(f'ggsave("chart.svg", p, width = {WIDTH} / 72, height = {HEIGHT} / 72)')
    return '\n'.join(lines) + '\n'


def _cap_width(data: dict, log_x: bool) -> float:
    """Error bars' caps: a fortieth of the bottom axis's span (of its logarithms on a log axis)."""
    if not data['x']['numeric']:
        return 0.15
    xs = [p[0] for s in data['series'] for p in s['points'] if not log_x or p[0] > 0]
    if log_x:
        xs = [math.log10(x) for x in xs]
    span = (max(xs) - min(xs)) if xs else 0
    return round(span / 40, 6) if span > 0 else 0.1


# --- running R -------------------------------------------------------------------------

def available() -> bool:
    return shutil.which('Rscript') is not None


def run(code: str, files: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """
    Run a chart's script, with the files it reads (its table's CSV) beside it: {svg, output}. Kept by the
    script and its files, so the same chart draws at once again.
    """
    files = files or {}
    for name in files:
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,40}\.csv', name):
            raise RError('A chart reads only its own table')
    key = hashlib.sha256(json.dumps([code, sorted(files.items())]).encode()).hexdigest()
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    if not available():
        raise RError('R is not installed here, so charts cannot be drawn')
    with _RUNNING, tempfile.TemporaryDirectory(prefix='chart-') as folder:
        with open(os.path.join(folder, 'chart.R'), 'w', encoding='utf-8') as f:
            f.write(code)
        for name, text in files.items():
            with open(os.path.join(folder, name), 'w', encoding='utf-8') as f:
                f.write(text)
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': folder, 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8',
               'R_LIBS_USER': '/nonexistent'}
        try:
            done = subprocess.run(['Rscript', '--vanilla', HARNESS, folder], cwd=folder, env=env,
                                  capture_output=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise RError(f'R took longer than {TIMEOUT} seconds')
        result = _read(folder, done)
    with _LOCK:
        _CACHE[key] = result
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return result


def _read(folder: str, done: subprocess.CompletedProcess) -> Dict[str, Any]:
    def text(name: str) -> str:
        path = os.path.join(folder, name)
        return open(path, encoding='utf-8', errors='replace').read() if os.path.exists(path) else ''

    output = text('output.txt')
    error = text('error.txt').strip()
    picture = text('chart.svg')
    if error or not picture:
        reason = error or done.stderr.decode('utf-8', 'replace').strip().splitlines()[-1:] or ['it stopped']
        raise RError(f'R could not draw it: {reason if isinstance(reason, str) else reason[0]}'[:400])
    try:
        marks = json.loads(text('marks.json') or '{}')
    except ValueError:
        marks = {}
    return {'svg': tidy(picture, marks), 'output': output.rstrip()}


# --- the drawing as the page and the exports take it ----------------------------------

_ROOT = re.compile(r'<svg\b[^>]*>')
_STYLE = re.compile(r'<defs>\s*<style\b.*?</style>\s*</defs>', re.S)
_SHAPE = re.compile(r'<(line|polyline|polygon|path|rect|circle)\b')
_FAMILY = re.compile(r'font-family: *(&quot;|")[^;"\']*(&quot;|");')


def tidy(picture: str, marks: dict) -> str:
    """
    svglite's drawing made to sit in a page: no XML prolog, sized in pixels, its style sheet (which
    would reach the whole page) written onto its shapes instead (as attributes, which each shape's own
    style overrides, as the style sheet did), the suite's font, and a hover target with its value over
    each point or bar (R's drawing has none).
    """
    picture = picture[picture.index('<svg'):]
    label = escape(marks.get('title') or 'Chart')
    picture = _ROOT.sub(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                        f'viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}" role="img" '
                        f'aria-label="{label}" xml:space="preserve">', picture, count=1)
    picture = _STYLE.sub('', picture, count=1)
    picture = _SHAPE.sub(r'<\1 fill="none" stroke="#000000" stroke-linecap="round" stroke-linejoin="round" '
                         r'stroke-miterlimit="10"', picture)
    picture = _FAMILY.sub(f'font-family: {FONT};', picture)
    hover = []
    for m in marks.get('marks') or []:
        tip = f'<title>{escape(str(m.get("tip") or ""))}</title>'
        if m.get('kind') == 'bar':
            x0, x1, y0, y1 = (float(m[k]) for k in ('x0', 'x1', 'y0', 'y1'))
            hover.append(f'<rect x="{min(x0, x1):.1f}" y="{min(y0, y1):.1f}" width="{abs(x1 - x0):.1f}" '
                         f'height="{max(abs(y1 - y0), 2):.1f}" fill="transparent">{tip}</rect>')
        else:
            hover.append(f'<circle cx="{float(m["x"]):.1f}" cy="{float(m["y"]):.1f}" r="7" fill="transparent">{tip}</circle>')
    if hover:
        picture = picture.replace('</svg>', f'<g class="chart-hover" stroke="none">{"".join(hover)}</g></svg>')
    return picture
