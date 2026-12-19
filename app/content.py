"""
A note's content: a list of blocks, checked and cleaned on every save.

    text     {id, type, html}                       rich text, cleaned to a safe subset
    table    {id, type, title, scale, columns, rows}  an active table (see tables.js)
    steps    {id, type, title, items}               steps to tick off
    section  {id, type, title, source, blocks}      a protocol or MoClo reaction put
                                                    into a page, with where it came from
    gel      {id, type, title, attachment, order, lanes}
                                                    a photo with numbered spots: the wells of a
                                                    gel, or plants, colonies... Each lane {id, x,
                                                    y, label, note}, x and y as fractions of the
                                                    photo's width and height. order 'rows' (a
                                                    gel): numbered row by row, top to bottom, each
                                                    left to right; 'clicks': in the order clicked

Ticks (a step done, a checkbox cell) record who ticked them and when. Those are
set here, from the person saving and the time, never taken from the browser:
a tick that is new in this save gets them, one that was already there keeps
its own.
"""

import html
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import nh3

from app import palettes

TEXT_TAGS = {'p', 'br', 'b', 'strong', 'i', 'em', 'u', 's', 'sub', 'sup', 'h1', 'h2', 'h3',
             'ul', 'ol', 'li', 'a', 'code', 'pre', 'blockquote', 'span', 'mark', 'hr', 'img', 'video'}
# A picture or file is named by its attachment, never by an address: the page
# works out where to fetch it from, so text cannot point images elsewhere.
TEXT_ATTRIBUTES = {'a': {'href', 'data-plasmid', 'data-note', 'data-seed', 'data-stock', 'data-track', 'data-task',
                         'data-attachment', 'class', 'title'},
                   'img': {'data-attachment', 'alt', 'title'},
                   # A video attached to the note (a timelapse preview, say), played in the page.
                   'video': {'data-attachment', 'title'},
                   # A citation of papers from Zotero, by their library and key ("1-ABCD2345 1-EFGH6789"), and
                   # a paper in the page's References box (notebook.js Cite).
                   'span': {'class', 'data-cite'}, 'mark': {'class'}}
# The marks a step and a table cell may carry. The same letter formatting as text,
# without the block tags and pictures: a step is one line and a cell one value, so
# nothing in them may start a paragraph, a list or a heading.
INLINE_TAGS = {'b', 'strong', 'i', 'em', 'u', 's', 'sub', 'sup', 'code', 'span', 'mark', 'a'}
INLINE_ATTRIBUTES = {'a': TEXT_ATTRIBUTES['a'], 'span': {'class', 'data-cite'}, 'mark': {'class'}}
COLUMN_KINDS = ('text', 'number', 'scaled', 'fill', 'check', 'formula')
MAX_HTML = 200_000
MAX_CELL = 2_000
MAX_COLUMNS = 40
MAX_ROWS = 500
MAX_ITEMS = 300
MAX_BLOCKS = 400
MAX_LANES = 96
# Charts drawn from a table's columns (app/chart.py): how many a table has, and how many columns one plots.
CHART_KINDS = ('line', 'scatter', 'bar')
MAX_CHARTS = 4
MAX_SERIES = 8
_COLUMN_LETTERS = re.compile(r'[A-Z]{1,2}')
_COLOUR = re.compile(r'#[0-9a-f]{6}')
_ATTACHMENT_ID = re.compile(r'^[0-9a-f]{12,48}$')

# Links to other notes, to plasmids, to the seed bank's lines, lots and plants, and to
# Lab Stocks' glycerol stocks, primers, chemicals, antibodies and plant material (by code),
# to the Genome Browser's tracks (by id), and to a project's tasks (by id, app/projects.py).
_LINK = re.compile(r'data-(note|plasmid|seed|stock|track|task)="([^"]{1,80})"')
# A link in a table cell, put there with @: [label](stock:GL-C-0003), as notebook.js CELL_LINK writes it.
CELL_LINK = re.compile(r'\[[^\]\n]{0,300}\]\((note|plasmid|seed|stock|track|task):([^)\s"]{1,80})\)')


def cell_text(value: Any) -> str:
    """A table cell as people read it: without its formatting, and its links
    ([label](stock:GL-C-0003)) as their labels, for exports and for search."""
    return CELL_LINK.sub(lambda m: m.group(0)[1:m.group(0).rindex('](')], strip_tags(value))


def cell_markup(value: Any) -> str:
    """A table cell keeping its formatting, with its links as their labels: for the
    exports that can show bold and italic. Cleaned again here, so what an export
    writes out is the safe subset even if it came from somewhere else."""
    labelled = CELL_LINK.sub(lambda m: html.escape(m.group(0)[1:m.group(0).rindex('](')], quote=False),
                             str(value if value is not None else ''))
    return clean_inline(labelled)


# What a section put into a day by another tool is, by its source's kind: shown
# on its heading, on the page and in exports.
IMPORTED_LABELS = {
    'virtual-digest': 'A virtual digest from the Sequence Editor',
    'plasmid-map': 'A plasmid map from the Sequence Editor',
    'cloning-product': 'A cloning product from the Sequence Editor',
    'pcr': 'A PCR from the Sequence Editor',
    'primers': 'Primers designed in the Sequence Editor',
    'sequencing-read': 'A sequencing read from the Sequence Editor',
    'moclo-plasmid': 'A plasmid from the MoClo Library Tool',
    'moclo-cassette': 'A cassette from the MoClo Library Tool',
    'moclo-part': 'A part from the MoClo Library Tool',
    # Kept up by the page itself: how to get rid of the chemicals linked on it, from Lab Stocks.
    'disposal': 'How and where to get rid of the chemicals on this page, from Lab Stocks',
    # Kept up by the page itself too: the papers cited in it, from Zotero, in the order they are first cited.
    'references': 'The papers cited on this page, from Zotero',
}




def section_origin(source: dict) -> str:
    """Where a section put into a page by another tool or an add-on came from, as its heading says it."""
    kind = (source or {}).get('kind')
    if kind == 'addon':
        return f"From {source.get('name') or source.get('id') or 'an add-on'} (add-on)"
    return IMPORTED_LABELS.get(kind, '')


# Wells closer in height than this (a fraction of the photo's) are one row of a gel.
ROW_GAP = 0.06


def gel_rows(lanes: List[dict]) -> List[List[dict]]:
    """
    A gel's lanes in rows, top to bottom, each row left to right: a gel may have
    a comb at the top and more further down. A well joins the row above when it
    is within ROW_GAP of that row's height. The page does the same (notebook.js).
    """
    rows: List[List[dict]] = []
    for lane in sorted(lanes, key=lambda lane: float(lane.get('y') or 0)):
        y = float(lane.get('y') or 0)
        if rows and y - sum(float(l.get('y') or 0) for l in rows[-1]) / len(rows[-1]) <= ROW_GAP:
            rows[-1].append(lane)
        else:
            rows.append([lane])
    return [sorted(row, key=lambda lane: float(lane.get('x') or 0)) for row in rows]


def order_lanes(lanes: List[dict]) -> List[dict]:
    """A gel's lanes as they are numbered: the top row left to right, then the next row."""
    return [lane for row in gel_rows(lanes) for lane in row]


def numbered(block: dict) -> List[dict]:
    """A numbered photo's spots in the order of their numbers: by rows for a gel, else as clicked."""
    lanes = block.get('lanes') or []
    return list(lanes) if block.get('order') == 'clicks' else order_lanes(lanes)


def new_id() -> str:
    return secrets.token_hex(6)


def now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def clean_html(html: Any) -> str:
    return nh3.clean(str(html or '')[:MAX_HTML], tags=TEXT_TAGS, attributes=TEXT_ATTRIBUTES,
                     url_schemes={'http', 'https', 'mailto'}, link_rel='noopener noreferrer')


_BREAK = re.compile(r'<\s*br\s*/?\s*>|</\s*(p|div|li|ul|ol|h[1-6]|pre|blockquote|tr|td)\s*>', re.I)


def clean_inline(value: Any, limit: int = MAX_CELL * 4) -> str:
    """A step or a table cell as it is kept: its letter formatting, on one line.
    A line break, or the end of a paragraph, becomes the space between the words
    rather than disappearing and running them together."""
    text = _BREAK.sub(' ', str(value if value is not None else '')[:limit])
    cleaned = nh3.clean(text, tags=INLINE_TAGS, attributes=INLINE_ATTRIBUTES,
                        url_schemes={'http', 'https', 'mailto'}, link_rel='noopener noreferrer')
    # Whatever the browser sent, a step and a cell stay one line.
    return re.sub(r'\s*[\r\n]+\s*', ' ', cleaned).strip()


def strip_tags(value: Any) -> str:
    """The words in a step or a cell, without its formatting: for numbers, formulas and search."""
    return html.unescape(_TAG.sub('', str(value if value is not None else '')))


def step_html(item: Any) -> str:
    """A step's words with their formatting. Steps were plain text before formatting
    could be put in them, so a step saved then is escaped and kept as it reads."""
    if not isinstance(item, dict):
        return ''
    if item.get('html') is not None:
        return clean_inline(item.get('html'))
    return clean_inline(html.escape(_text(item.get('text'), MAX_CELL), quote=False))


def _text(value: Any, limit: int = 300) -> str:
    return str(value if value is not None else '')[:limit]


def _number(value: Any, default: float) -> float:
    try:
        n = float(value)
        return n if n == n and abs(n) < 1e12 else default    # not NaN, not absurd
    except (TypeError, ValueError):
        return default


def _ticks(blocks: List[dict]) -> Dict[Tuple, dict]:
    """Every tick in some content, by where it is: (block, row or item, column)."""
    found: Dict[Tuple, dict] = {}
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'section':
            found.update(_ticks(block.get('blocks')))
        elif block.get('type') in ('steps', 'tasks'):
            for item in block.get('items') or []:
                if isinstance(item, dict) and item.get('by'):
                    found[(block.get('id'), item.get('id'), None)] = item
        elif block.get('type') == 'table':
            columns = block.get('columns') or []
            for row in block.get('rows') or []:
                for c, cell in enumerate((row or {}).get('cells') or []):
                    if c < len(columns) and (columns[c] or {}).get('kind') == 'check' \
                            and isinstance(cell, dict) and cell.get('by'):
                        found[(block.get('id'), row.get('id'), c)] = cell
    return found


def _task_marks(blocks: List[dict]) -> Dict[str, dict]:
    """
    What only the notebook sets on a task, by its id: the week it was moved on to (``moved``), the
    task and week it was carried over from (``from_item``, ``from_week``), and the meeting's page an
    action item put on a to-do list came from (``from_note``). An edit keeps them.
    """
    found: Dict[str, dict] = {}
    for block in blocks or []:
        if isinstance(block, dict) and block.get('type') == 'tasks':
            for item in block.get('items') or []:
                if isinstance(item, dict) and item.get('id'):
                    found[item['id']] = {k: item.get(k) for k in TASK_MARKS}
    return found


TASK_MARKS = ('moved', 'from_item', 'from_week', 'from_note')

# A task's priority ('normal' is none). A list is kept in this order, high first and none last; within a level, in the order its
# person put the tasks.
PRIORITIES = ('high', 'medium', 'low', 'normal')


def task_priority(value: Any) -> str:
    """A priority as stored: one of PRIORITIES, 'normal' for anything else (and for older tasks)."""
    return value if value in PRIORITIES else 'normal'


def sort_tasks(items: List[dict]) -> List[dict]:
    """The tasks grouped high, medium, low, none, each group in its own order (a stable sort), in place."""
    items.sort(key=lambda item: PRIORITIES.index(task_priority(item.get('priority'))))
    return items


class _Cleaner:
    def __init__(self, previous: Optional[List[dict]], username: str):
        self.before = _ticks(previous or [])
        self.marks = _task_marks(previous or [])
        self.username = username
        self.stamp = now()
        self.seen_ids = set()

    def _id(self, value: Any) -> str:
        bid = _text(value, 40) or new_id()
        while bid in self.seen_ids:
            bid = new_id()
        self.seen_ids.add(bid)
        return bid

    def _tick(self, key: Tuple, ticked: bool, given: Any = None) -> Optional[dict]:
        if not ticked:
            return None
        old = self.before.get(key)
        if old:
            return {'by': old['by'], 'at': old.get('at')}
        # A table's columns can be moved, and a tick is found by its column's place: one that comes
        # with a who and when this row already had keeps them, so moving a column does not stamp
        # every tick in it anew with whoever moved it. Only a stamp the row really had is kept.
        if len(key) == 3 and key[2] is not None and isinstance(given, dict) and given.get('by'):
            for (bid, rid, c), tick in self.before.items():
                if (bid, rid) == key[:2] and c is not None                         and tick.get('by') == given.get('by') and tick.get('at') == given.get('at'):
                    return {'by': tick['by'], 'at': tick.get('at')}
        return {'by': self.username, 'at': self.stamp}

    def block(self, block: Any, nested: bool = False) -> Optional[dict]:
        if not isinstance(block, dict):
            return None
        kind = block.get('type')
        bid = self._id(block.get('id'))
        if kind == 'text':
            out = {'id': bid, 'type': 'text', 'html': clean_html(block.get('html'))}
            # Someone's own minutes of a point on a meeting's page: whose they are (keep_minutes).
            if block.get('by'):
                out['by'] = _text(block.get('by'), 80)
            return out
        if kind == 'steps':
            items = []
            for item in (block.get('items') or [])[:MAX_ITEMS]:
                if not isinstance(item, dict):
                    continue
                iid = _text(item.get('id'), 40) or new_id()
                tick = self._tick((bid, iid, None), bool(item.get('done') or item.get('by')))
                items.append({'id': iid, 'html': step_html(item),
                              'by': tick['by'] if tick else None, 'at': tick['at'] if tick else None})
            return {'id': bid, 'type': 'steps', 'title': _text(block.get('title')), 'items': items}
        if kind == 'tasks':
            # A to-do list: each task a line of text that may link (@) a plasmid, stock, seed lot,
            # track or page; ticked by whom and when, as steps are; high, medium, low or no priority,
            # the list kept grouped by it.
            items = []
            for item in (block.get('items') or [])[:MAX_ITEMS]:
                if not isinstance(item, dict):
                    continue
                iid = _text(item.get('id'), 40) or new_id()
                marks = self.marks.get(iid, {})
                tick = self._tick((bid, iid, None), bool(item.get('done') or item.get('by')))
                items.append({'id': iid, 'html': clean_html(item.get('html'))[:MAX_CELL * 4],
                              'by': tick['by'] if tick else None, 'at': tick['at'] if tick else None,
                              'priority': task_priority(item.get('priority')),
                              **{k: marks.get(k) for k in TASK_MARKS}})
            return {'id': bid, 'type': 'tasks', 'title': _text(block.get('title')), 'items': sort_tasks(items)}
        if kind == 'table':
            return self.table(block, bid)
        if kind == 'gel':
            return self.gel(block, bid)
        if kind == 'section' and not nested:
            source = block.get('source') if isinstance(block.get('source'), dict) else {}
            inner = [b for b in (self.block(x, nested=True) for x in (block.get('blocks') or [])[:MAX_BLOCKS])
                     if b]
            return {'id': bid, 'type': 'section', 'title': _text(block.get('title')),
                    'source': {'kind': _text(source.get('kind'), 40), 'id': _text(source.get('id'), 80),
                               'version': source.get('version') if isinstance(source.get('version'), int) else None,
                               'name': _text(source.get('name'))},
                    'blocks': inner}
        return None

    def gel(self, block: dict, bid: str) -> dict:
        attachment = _text(block.get('attachment'), 48)
        lanes = []
        for lane in (block.get('lanes') or [])[:MAX_LANES]:
            if not isinstance(lane, dict):
                continue
            lanes.append({'id': _text(lane.get('id'), 40) or new_id(),
                          'x': min(max(_number(lane.get('x'), 0.0), 0.0), 1.0),
                          'y': min(max(_number(lane.get('y'), 0.0), 0.0), 1.0),
                          'label': _text(lane.get('label'), 200), 'note': _text(lane.get('note'), 500)})
        order = 'clicks' if block.get('order') == 'clicks' else 'rows'
        # A gel's lane 1 is the top row's leftmost well, whatever order they were clicked in;
        # other spots (plants) keep the order they were numbered in.
        if order == 'rows':
            lanes = order_lanes(lanes)
        return {'id': bid, 'type': 'gel', 'title': _text(block.get('title')),
                'attachment': attachment if _ATTACHMENT_ID.match(attachment) else '', 'order': order, 'lanes': lanes}

    def table(self, block: dict, bid: str) -> dict:
        columns = []
        for col in (block.get('columns') or [])[:MAX_COLUMNS]:
            col = col if isinstance(col, dict) else {}
            kind = col.get('kind') if col.get('kind') in COLUMN_KINDS else 'text'
            # A column's name takes the same formatting a cell does (bold, underlined, a marker), so a
            # heading can read UV-A with the A underlined.
            entry = {'name': clean_inline(col.get('name'), 480), 'kind': kind,
                     'unit': _text(col.get('unit'), 30), 'formula': _text(col.get('formula'), 500)}
            # How wide the column has been set to, in pixels; left out when it is worked out from the
            # contents, which is how a column starts.
            width = _number(col.get('width'), 0)
            if 40 <= width <= 2000:
                entry['width'] = int(width)
            columns.append(entry)
        rows = []
        for row in (block.get('rows') or [])[:MAX_ROWS]:
            row = row if isinstance(row, dict) else {}
            rid = _text(row.get('id'), 40) or new_id()
            given = row.get('cells') if isinstance(row.get('cells'), list) else []
            cells = []
            for c, col in enumerate(columns):
                value = given[c] if c < len(given) else None
                if col['kind'] == 'check':
                    cells.append(self._tick((bid, rid, c), bool(value), value))
                else:
                    cells.append(clean_inline(value) if value is not None else '')
            rows.append({'id': rid, 'cells': cells})
        scale = block.get('scale') if isinstance(block.get('scale'), dict) else None
        if scale is not None:
            scale = {'label': _text(scale.get('label'), 60) or 'Reactions',
                     'value': _number(scale.get('value'), 1.0), 'base': _number(scale.get('base'), 1.0) or 1.0}
        out = {'id': bid, 'type': 'table', 'title': _text(block.get('title')),
               'scale': scale, 'columns': columns, 'rows': rows}
        charts = clean_charts(block.get('charts'), len(columns))
        if charts:
            out['charts'] = charts
        return out


def _column_letter(value: Any, count: int) -> Optional[str]:
    """A column of a table named by its letter (A, B, ... AA), as formulas name it; None if it is not one of the table's."""
    letters = str(value or '').strip().upper()
    if not _COLUMN_LETTERS.fullmatch(letters):
        return None
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - 64)
    return letters if index - 1 < count else None


def clean_charts(charts: Any, count: int) -> List[dict]:
    """
    A table's charts as they are kept: each {id, kind, x, y, title, xLabel, yLabel, colors?, palette? or scheme?}, its columns
    named by letter (so moving a column rewrites them as it does formulas). A chart left with
    nothing to plot is dropped.
    """
    out = []
    for chart in (charts if isinstance(charts, list) else [])[:MAX_CHARTS * 4]:
        if len(out) == MAX_CHARTS:
            break
        if not isinstance(chart, dict):
            continue
        x = _column_letter(chart.get('x'), count)
        ys = []
        for y in (chart.get('y') if isinstance(chart.get('y'), list) else [])[:MAX_SERIES]:
            letter = _column_letter(y, count)
            if letter and letter != x and letter not in ys:
                ys.append(letter)
        if not x or not ys:
            continue
        cid = _text(chart.get('id'), 40)
        kept = {'id': cid if re.fullmatch(r'[A-Za-z0-9_-]{1,40}', cid) else new_id(),
                'kind': chart.get('kind') if chart.get('kind') in CHART_KINDS else 'line',
                'x': x, 'y': ys, 'title': _text(chart.get('title'), 120),
                'xLabel': _text(chart.get('xLabel'), 80), 'yLabel': _text(chart.get('yLabel'), 80)}
        # Colours chosen for plotted columns, by letter; a column without one takes the palette's.
        given = chart.get('colors') if isinstance(chart.get('colors'), dict) else {}
        colors = {}
        for letter in ys:
            colour = str(given.get(letter) or '').strip().lower()
            if _COLOUR.fullmatch(colour):
                colors[letter] = colour
        if colors:
            kept['colors'] = colors
        # Error bars, from another column for a plotted one ({plotted letter: its error's letter}).
        given = chart.get('err') if isinstance(chart.get('err'), dict) else {}
        err = {}
        for letter in ys:
            source = _column_letter(given.get(letter), count)
            if source and source != letter:
                err[letter] = source
        # The analysis: repeats (rows with the same x) as their mean with SD or SE, a straight line
        # fitted (not to bars), log axes (the bottom one only for numbers, so not for bars).
        if chart.get('combine') is True:
            kept['combine'] = True
            kept['spread'] = 'se' if chart.get('spread') == 'se' else 'sd'
            # The column that tells repeats apart (a genotype): rows the same in it, and along the bottom, are
            # one point, and each of its values a series of its own. Not the bottom's own column, nor a plotted one.
            by = _column_letter(chart.get('by'), count)
            if by and by != x and by not in ys:
                kept['by'] = by
        elif err:
            kept['err'] = err
        if chart.get('fit') == 'linear' and kept['kind'] != 'bar':
            kept['fit'] = 'linear'
        if chart.get('logX') is True and kept['kind'] != 'bar':
            kept['logX'] = True
        if chart.get('logY') is True:
            kept['logY'] = True
        # A colour set for the columns without a colour of their own: a person's own, kept as its colours
        # ('scheme'), or one of app/palettes.py's by name. The usual one is not kept.
        try:
            scheme = palettes.clean_colours(chart.get('scheme'), least=1) if chart.get('scheme') else None
        except ValueError:
            scheme = None
        palette = chart.get('palette')
        if scheme:
            kept['scheme'] = scheme
        elif isinstance(palette, str) and palette in palettes.SCHEMES and palette != palettes.DEFAULT:
            kept['palette'] = palette
        out.append(kept)
    return out


def clean_blocks(blocks: Any, previous: Optional[List[dict]] = None, username: str = '') -> List[dict]:
    """Content as it is stored: unknown blocks dropped, text cleaned, ticks stamped."""
    if not isinstance(blocks, list):
        raise ValueError('content must be a list of blocks')
    cleaner = _Cleaner(previous, username)
    return [b for b in (cleaner.block(x) for x in blocks[:MAX_BLOCKS]) if b]


_TAG = re.compile(r'<[^>]+>')


def _empty(block: dict) -> bool:
    text = block.get('html') or ''
    return not strip_tags(text).strip() and '<img' not in text


def keep_minutes(blocks: List[dict], previous: List[dict], username: str) -> List[dict]:
    """
    A meeting's page as someone saves it, with everyone else's minutes kept as they are stored. Under each
    point of the agenda (any section) each person writes in a text box of their own (marked 'by'): what this
    person sends for another's box - an older copy, or none - is not taken; the stored one is. So people
    writing at once never write over each other. A box is theirs who first wrote in it; one left empty goes, as
    does an empty shared box from before (Lab Notebook 0.36.0).
    """
    before = {b.get('id'): b for b in previous or [] if b.get('type') == 'section'}
    for section in blocks:
        if section.get('type') != 'section':
            continue
        old = (before.get(section.get('id')) or {}).get('blocks') or []
        sent = {b.get('id'): b for b in section.get('blocks') or []}
        out = []
        for b in old:
            if b.get('by') and b['by'] != username:
                out.append(b)                       # someone else's: as stored
            elif b.get('id') in sent:
                out.append(sent[b['id']])
        known = {b.get('id') for b in old}
        for b in section.get('blocks') or []:
            if b.get('id') in known:
                continue
            if b.get('by'):
                if b['by'] != username:
                    continue                        # another's box no longer stored: deleted by them
                b['by'] = username
            out.append(b)
        # An empty box goes: one of this person's, or one shared by everyone from before minutes were kept apart.
        section['blocks'] = [b for b in out if not (b.get('type') == 'text' and b.get('by') in (username, None, '')
                                                    and _empty(b))]
    return blocks


def plain_text(blocks: List[dict]) -> str:
    """The words in some content, without markup: what search looks through."""
    words: List[str] = []

    def walk(items):
        for block in items or []:
            kind = block.get('type')
            words.append(str(block.get('title') or ''))
            if kind == 'text':
                words.append(html.unescape(_TAG.sub(' ', block.get('html') or '')))
            elif kind == 'steps':
                words.extend(cell_text(step_html(i)) for i in block.get('items') or [])
            elif kind == 'tasks':
                words.extend(html.unescape(_TAG.sub(' ', i.get('html') or '')) for i in block.get('items') or [])
            elif kind == 'table':
                words.extend(cell_text(str(c.get('name') or '')) for c in block.get('columns') or [])
                for row in block.get('rows') or []:
                    words.extend(cell_text(c) for c in row.get('cells') or []
                                 if isinstance(c, str) and not strip_tags(c).lstrip().startswith('='))
            elif kind == 'section':
                walk(block.get('blocks'))
            elif kind == 'gel':
                for lane in block.get('lanes') or []:
                    words.extend((str(lane.get('label') or ''), str(lane.get('note') or '')))
    walk(blocks)
    return re.sub(r'\s+', ' ', ' '.join(words)).strip()


def links(blocks: List[dict]) -> List[Tuple[str, str]]:
    """The notes and plasmids some content links to: [(type, id)]."""
    found = set()

    def walk(items):
        for block in items or []:
            if block.get('type') == 'text':
                found.update(_LINK.findall(block.get('html') or ''))
            elif block.get('type') == 'tasks':
                for item in block.get('items') or []:
                    found.update(_LINK.findall(item.get('html') or ''))
            elif block.get('type') == 'table':
                for row in block.get('rows') or []:
                    for cell in row.get('cells') or []:
                        if isinstance(cell, str):
                            found.update(CELL_LINK.findall(cell))
            elif block.get('type') == 'section':
                walk(block.get('blocks'))
                if block.get('source', {}).get('kind') == 'protocol' and block['source'].get('id'):
                    found.add(('note', block['source']['id']))
                # A task or work package put on a page (a meeting's agenda item): app/projects.py.
                if block.get('source', {}).get('kind') in ('task', 'workpackage') and block['source'].get('id'):
                    found.add((block['source']['kind'], block['source']['id']))
    walk(blocks)
    return sorted(found)
