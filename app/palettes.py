"""
The colour sets a chart can take (app/chart.py), offered in the page's chart editor.

'trellis' is the suite's own, in an order people with the common colour-blindnesses can tell
apart. The others are Cynthia A. Brewer's ColorBrewer schemes (colorbrewer2.org, Apache
License 2.0), each at its largest number of classes:

- qualitative: distinct colours for things of different kinds (wild type, mutants), taken in turn;
- sequential: light to dark, for things in an order (doses, time points);
- diverging: two hues either side of a pale middle, for things either side of a control.

A sequential or diverging set gives n columns n shades spread evenly across it, leaving out the
palest, which hardly show on white.

Each person can also keep sets of their own (`mine`, `save`, `remove`), taken in turn like the
qualitative ones, and share one with their lab: everyone in a lab with them is then offered it
too (`lab`), though only they can change it. A chart given one keeps a copy of its colours (content.clean_charts, 'scheme'),
so it looks the same to everyone who sees the page and in its exports, whoever's set it was.
"""

import json
import re
import secrets
from typing import Any, Dict, List, Optional

TRELLIS = ['#3d6a96', '#d17a00', '#2b8040', '#7a4a8f', '#2a7480', '#b42318', '#8b5a2b', '#6f665c']

SCHEMES: Dict[str, dict] = {
    'trellis': {'label': 'Usual', 'kind': 'qualitative', 'colors': TRELLIS},
    # Qualitative
    'Dark2': {'label': 'Dark2', 'kind': 'qualitative', 'colors': [
        '#1b9e77', '#d95f02', '#7570b3', '#e7298a', '#66a61e', '#e6ab02', '#a6761d', '#666666']},
    'Set1': {'label': 'Set1', 'kind': 'qualitative', 'colors': [
        '#e41a1c', '#377eb8', '#4daf4a', '#984ea3', '#ff7f00', '#ffff33', '#a65628', '#f781bf', '#999999']},
    'Set2': {'label': 'Set2', 'kind': 'qualitative', 'colors': [
        '#66c2a5', '#fc8d62', '#8da0cb', '#e78ac3', '#a6d854', '#ffd92f', '#e5c494', '#b3b3b3']},
    'Paired': {'label': 'Paired', 'kind': 'qualitative', 'colors': [
        '#a6cee3', '#1f78b4', '#b2df8a', '#33a02c', '#fb9a99', '#e31a1c', '#fdbf6f', '#ff7f00',
        '#cab2d6', '#6a3d9a', '#ffff99', '#b15928']},
    # Sequential (9 classes, light to dark)
    'Blues': {'label': 'Blues', 'kind': 'sequential', 'colors': [
        '#f7fbff', '#deebf7', '#c6dbef', '#9ecae1', '#6baed6', '#4292c6', '#2171b5', '#08519c', '#08306b']},
    'Greens': {'label': 'Greens', 'kind': 'sequential', 'colors': [
        '#f7fcf5', '#e5f5e0', '#c7e9c0', '#a1d99b', '#74c476', '#41ab5d', '#238b45', '#006d2c', '#00441b']},
    'Reds': {'label': 'Reds', 'kind': 'sequential', 'colors': [
        '#fff5f0', '#fee0d2', '#fcbba1', '#fc9272', '#fb6a4a', '#ef3b2c', '#cb181d', '#a50f15', '#67000d']},
    'Purples': {'label': 'Purples', 'kind': 'sequential', 'colors': [
        '#fcfbfd', '#efedf5', '#dadaeb', '#bcbddc', '#9e9ac8', '#807dba', '#6a51a3', '#54278f', '#3f007d']},
    'YlGnBu': {'label': 'YlGnBu', 'kind': 'sequential', 'colors': [
        '#ffffd9', '#edf8b1', '#c7e9b4', '#7fcdbb', '#41b6c4', '#1d91c0', '#225ea8', '#253494', '#081d58']},
    'YlOrRd': {'label': 'YlOrRd', 'kind': 'sequential', 'colors': [
        '#ffffcc', '#ffeda0', '#fed976', '#feb24c', '#fd8d3c', '#fc4e2a', '#e31a1c', '#bd0026', '#800026']},
    # Diverging (11 classes)
    'RdBu': {'label': 'RdBu', 'kind': 'diverging', 'colors': [
        '#67001f', '#b2182b', '#d6604d', '#f4a582', '#fddbc7', '#f7f7f7', '#d1e5f0', '#92c5de', '#4393c3', '#2166ac', '#053061']},
    'PuOr': {'label': 'PuOr', 'kind': 'diverging', 'colors': [
        '#7f3b08', '#b35806', '#e08214', '#fdb863', '#fee0b6', '#f7f7f7', '#d8daeb', '#b2abd2', '#8073ac', '#542788', '#2d004b']},
    'BrBG': {'label': 'BrBG', 'kind': 'diverging', 'colors': [
        '#543005', '#8c510a', '#bf812d', '#dfc27d', '#f6e8c3', '#f5f5f5', '#c7eae5', '#80cdc1', '#35978f', '#01665e', '#003c30']},
}
DEFAULT = 'trellis'


def _spread(candidates: List[str], n: int) -> List[str]:
    """n colours spread evenly over `candidates`, first to last."""
    if n <= 1:
        return [candidates[len(candidates) * 2 // 3]]
    return [candidates[round(i * (len(candidates) - 1) / (n - 1))] for i in range(n)]


def colours(name: str, n: int) -> List[str]:
    """The colours of set `name` for a chart of n plotted columns, in their order."""
    scheme = SCHEMES.get(name) or SCHEMES[DEFAULT]
    cs = scheme['colors']
    n = max(n, 1)
    if scheme['kind'] == 'sequential':
        # The three palest leave too little against white, unless there are more columns than shades.
        return _spread(cs[3:] if n <= len(cs) - 3 else cs[1:], n)
    if scheme['kind'] == 'diverging':
        middle = len(cs) // 2
        # The pale middle and the two beside it are left out: the two hues either side remain.
        return _spread(cs[:middle - 1] + cs[middle + 2:], n)
    return [cs[k % len(cs)] for k in range(n)]


def table(most: int) -> List[dict]:
    """
    Every set, in order, as the page's chart editor shows it: [{name, label, kind, colours: {n: [...]}}]
    for n up to `most`. A list, as JSON would put a mapping's names in alphabetical order.
    """
    return [{'name': name, 'label': s['label'], 'kind': s['kind'],
             'colours': {n: colours(name, n) for n in range(1, most + 1)}} for name, s in SCHEMES.items()]


# --- each person's own sets -------------------------------------------------------------------------

MAX_OWN = 24          # sets a person keeps
MIN_COLOURS, MAX_COLOURS = 2, 8
_COLOUR = re.compile(r'#[0-9a-f]{6}')


def clean_colours(value: Any, least: int = MIN_COLOURS) -> List[str]:
    """A list of colours as #rrggbb, in lower case; a ValueError when there are too few or any is not one."""
    colours_ = [str(c or '').strip().lower() for c in (value if isinstance(value, list) else [])]
    if len(colours_) > MAX_COLOURS:
        raise ValueError(f'A colour set has at most {MAX_COLOURS} colours')
    if len(colours_) < least:
        raise ValueError(f'A colour set needs at least {least} colours')
    bad = next((c for c in colours_ if not _COLOUR.fullmatch(c)), None)
    if bad is not None:
        raise ValueError(f'Not a colour: {bad or "(empty)"}')
    return colours_


def _row(row) -> dict:
    return {'id': row['id'], 'name': row['name'], 'colors': json.loads(row['colors']), 'shared': bool(row['shared'])}


def mine(person) -> List[dict]:
    """A person's own sets, by name: [{id, name, colors, shared}]."""
    from app.db import connect
    with connect() as conn:
        rows = conn.execute('SELECT id, name, colors, shared FROM chart_palettes WHERE username = ? ORDER BY name COLLATE NOCASE',
                            (person.username,)).fetchall()
    return [_row(r) for r in rows]


def lab(person) -> List[dict]:
    """
    The sets others in a lab with this person have shared, by name then whose:
    [{id, name, colors, owner, by}], `by` as the owner is shown. Someone who has left keeps theirs to themself.
    """
    from app import people
    from app.db import connect
    with connect() as conn:
        rows = conn.execute('SELECT id, name, colors, shared, username FROM chart_palettes WHERE shared = 1 AND username != ? '
                            'ORDER BY name COLLATE NOCASE, username', (person.username,)).fetchall()
    gone = people.archived()
    names = people.display_names()
    out = []
    for r in rows:
        if r['username'] in gone or not person.shares_lab(r['username']):
            continue
        out.append({**_row(r), 'owner': r['username'], 'by': people.shown(r['username'], names)})
    return out


def save(person, name: Any, colors: Any, set_id: Optional[str] = None, shared: Any = None) -> dict:
    """
    Keep a set of a person's own: a new one, or `set_id` changed. Saving under the name of another of
    theirs replaces that one, as saving a file over another does. `shared` true or false shares it with
    their lab or stops; None leaves it as it was (a new one unshared).
    """
    from app.db import connect
    if shared and not person.lab_ids:
        raise ValueError('You are not in a lab to share a colour set with')
    name = re.sub(r'\s+', ' ', str(name or '')).strip()[:40]
    if not name:
        raise ValueError('Give the colour set a name')
    colours_ = json.dumps(clean_colours(colors))
    with connect() as conn:
        if set_id:
            if not conn.execute('SELECT 1 FROM chart_palettes WHERE id = ? AND username = ?', (set_id, person.username)).fetchone():
                raise LookupError('No such colour set of yours')
            conn.execute('DELETE FROM chart_palettes WHERE username = ? AND name = ? AND id != ?', (person.username, name, set_id))
            conn.execute('UPDATE chart_palettes SET name = ?, colors = ? WHERE id = ?', (name, colours_, set_id))
        else:
            same = conn.execute('SELECT id FROM chart_palettes WHERE username = ? AND name = ?', (person.username, name)).fetchone()
            if same:
                set_id = same['id']
                conn.execute('UPDATE chart_palettes SET colors = ? WHERE id = ?', (colours_, set_id))
            else:
                count = conn.execute('SELECT COUNT(*) FROM chart_palettes WHERE username = ?', (person.username,)).fetchone()[0]
                if count >= MAX_OWN:
                    raise ValueError(f'You can keep {MAX_OWN} colour sets: remove one first')
                set_id = secrets.token_hex(8)
                conn.execute('INSERT INTO chart_palettes (id, username, name, colors) VALUES (?, ?, ?, ?)',
                             (set_id, person.username, name, colours_))
        if shared is not None:
            conn.execute('UPDATE chart_palettes SET shared = ? WHERE id = ?', (1 if shared else 0, set_id))
        row = conn.execute('SELECT id, name, colors, shared FROM chart_palettes WHERE id = ?', (set_id,)).fetchone()
    return _row(row)


def remove(person, set_id: str) -> None:
    """Forget a set of a person's own, for their lab too if shared. Charts given its colours keep them."""
    from app.db import connect
    with connect() as conn:
        gone = conn.execute('DELETE FROM chart_palettes WHERE id = ? AND username = ?', (set_id, person.username)).rowcount
    if not gone:
        raise LookupError('No such colour set of yours')
