"""
Protocols brought over from eLabJournal into the lab's protocol library.

The connection is the one the lab already made in Lab Stocks (Connect to eLabJournal):
its address and API token, read from Lab Stocks' database (mounted read-only), a
person's own connection there first, then their labs'. Nothing is ever sent to eLab;
protocols are only read:

    GET /api/v1/protocols                                  the protocols the token sees
    GET /api/v1/protocols/version/{protVersionID}?$expand=steps,vars

Each protocol becomes a library protocol under "eLabJournal" › its eLab category,
in the lab of whoever imports it. Its steps become the notebook's: a short one-line
step an item of a numbered list to tick off, a longer one (lists, tables) a heading
with its text and tables. eLab's variables ({{var:id(N)}}: a choice, or a formula
of others) are shown at their first choice, with a table of them all at the end.
A link to another eLab protocol becomes a link to it here, once imported. Pictures
cannot be fetched with an API token, so they link to the protocol in eLab.

A protocol imported again is updated in place (its history keeps the earlier
version), found by its eLab address and id.
"""

import ast
import hashlib
import json
import operator
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html import escape
from typing import Any, Dict, List, Optional, Tuple

from app import content as content_mod, importing, notes
from app.db import connect

LABEL = 'elabProtocol'           # on an imported protocol: "<host>:<protID>"
PRINT_LABEL = 'elabFingerprint'  # what it was made from in eLab, to leave it be when that has not changed
ROOT_LABEL = 'elabFolder'         # on the library's eLabJournal folder of a lab: the lab's id
FOLDER_TITLE = 'eLabJournal'
MAX_AT_ONCE = 150
# Raised when the way protocols are turned into the notebook's changes, so importing again redoes them.
CONVERTER = 2
TIMEOUT = 30


class ElabError(ValueError):
    pass


def _stocks_db() -> str:
    return os.environ.get('STOCKS_DATABASE_PATH', '/stocks/stocks.db')


def connection(person) -> Optional[Tuple[str, str]]:
    """(address, token) of the eLabJournal this person reaches through Lab Stocks, or None."""
    keys = [f'user:{person.username}'] + [m.get('lab') for m in person.labs or [] if m.get('lab')]
    if person.lab and person.lab not in keys:
        keys.append(person.lab)
    path = _stocks_db()
    if os.path.exists(path):
        try:
            conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
            try:
                for key in keys:
                    row = conn.execute('SELECT url, token FROM elab_settings WHERE lab = ? COLLATE NOCASE',
                                       (key,)).fetchone()
                    if row and row[0] and row[1]:
                        return row[0].rstrip('/'), row[1]
            finally:
                conn.close()
        except sqlite3.Error:
            pass
    url, token = os.environ.get('ELAB_URL', '').strip(), os.environ.get('ELAB_TOKEN', '').strip()
    return (url.rstrip('/'), token) if url and token else None


def _fetch(url: str, token: str, path: str) -> Any:
    req = urllib.request.Request(f'{url}/api/v1/{path}',
                                 headers={'Authorization': token, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ElabError('eLabJournal refused the lab\'s connection: ask your lab admin to connect it again in Lab Stocks')
        raise ElabError(f'eLabJournal answered {exc.code} for {path.split("?")[0]}')
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ElabError(f'eLabJournal could not be reached: {getattr(exc, "reason", exc)}')
    except ValueError:
        raise ElabError('eLabJournal sent something that is not JSON')


def _need(person) -> Tuple[str, str]:
    found = connection(person)
    if not found:
        raise ElabError('Your lab is not connected to eLabJournal. A lab admin connects it in Lab Stocks '
                        '(Connect to eLabJournal).')
    return found


def _host(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower()


def _imported(conn, host: str) -> Dict[int, str]:
    """The protocols of this eLab already here: eLab protID -> note id."""
    rows = conn.execute('SELECT a.value, n.id FROM attributes a JOIN notes n ON n.id = a.note_id '
                        "WHERE a.type = 'label' AND a.name = ? AND a.value LIKE ? AND n.deleted_at IS NULL",
                        (LABEL, f'{host}:%')).fetchall()
    found = {}
    for value, note_id in rows:
        try:
            found[int(value.rsplit(':', 1)[1])] = note_id
        except ValueError:
            pass
    return found


def protocols(person) -> dict:
    """What can be imported: the protocols the lab's eLab token sees, and which are here already."""
    found = connection(person)
    if not found:
        return {'connected': False, 'protocols': []}
    url, token = found
    listed = _fetch(url, token, 'protocols')
    listed = listed.get('data', []) if isinstance(listed, dict) else listed
    with connect() as conn:
        here = _imported(conn, _host(url))
    out = [{'id': p.get('protID'), 'version': p.get('version'), 'name': (p.get('name') or '').strip() or 'Untitled',
            'description': (p.get('description') or '').strip(), 'category': (p.get('category') or '').strip(),
            'steps': p.get('numSteps') or 0, 'note': here.get(p.get('protID'))}
           for p in listed if isinstance(p, dict) and p.get('protID') and not p.get('deleted')]
    out.sort(key=lambda p: (p['category'].lower() or '~', p['name'].lower()))
    return {'connected': True, 'url': url, 'protocols': out}


# --- eLab's variables ------------------------------------------------------------

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _number(text: str) -> Optional[float]:
    try:
        return float(str(text).strip().replace(',', '.'))
    except ValueError:
        return None


def variable_values(variables: List[dict]) -> Dict[int, Tuple[Optional[float], str]]:
    """Each variable's value at the first choice of every choice: varID -> (number or None, shown text)."""
    by_id = {v.get('varID'): v for v in variables if isinstance(v, dict) and v.get('varID') is not None}
    done: Dict[int, Tuple[Optional[float], str]] = {}

    def value(var_id: int, seen=()) -> Tuple[Optional[float], str]:
        if var_id in done:
            return done[var_id]
        v = by_id.get(var_id)
        if v is None or var_id in seen:
            return None, ''
        kind, raw = v.get('varType'), str(v.get('contents') or '')
        if kind == 'formula':
            def ev(node):
                if isinstance(node, ast.Expression):
                    return ev(node.body)
                if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                    return float(node.value)
                if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
                    return _OPS[type(node.op)](ev(node.left), ev(node.right))
                if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
                    return _OPS[type(node.op)](ev(node.operand))
                if isinstance(node, ast.Name) and re.fullmatch(r'var\d+', node.id):
                    got = value(int(node.id[3:]), seen + (var_id,))[0]
                    if got is None:
                        raise ValueError(node.id)
                    return got
                raise ValueError('not arithmetic')
            try:
                number = ev(ast.parse(raw.replace('^', '**'), mode='eval'))
                result = (number, f'{number:.4g}')
            except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, RecursionError):
                result = (None, '')
        else:
            first = next((line.strip() for line in raw.splitlines() if line.strip()), '')
            result = (_number(first), first)
        done[var_id] = result
        return result

    for var_id in by_id:
        value(var_id)
    return done


def _choices(v: dict) -> List[str]:
    return [line.strip() for line in str(v.get('contents') or '').splitlines() if line.strip()]


# --- a protocol as notebook blocks ---------------------------------------------------

_JS_LINK = re.compile(r'<a\s[^>]*href\s*=\s*"javascript:Protocol\.openProtocol\(\s*\'[^\']*\'\s*,\s*(\d+)\s*\)"[^>]*>', re.I)
_GENERIC = re.compile(r'(step|stap)\s*\d+\.?', re.I)
_RICH = re.compile(r'<(table|ul|ol|li|img|h\d|pre|blockquote|hr)\b', re.I)


def _inline(html: str) -> str:
    """A simple step's text, on one line."""
    text = re.sub(r'(<br\s*/?>|\s|&nbsp;)+$', '', html.strip(), flags=re.I)
    text = re.sub(r'</?(p|div|span|font)\b[^>]*>', ' ', text, flags=re.I)
    return re.sub(r'\s+', ' ', text).strip()


def protocol_blocks(entry: dict, notes_by_prot: Dict[int, str], url: str) -> List[dict]:
    variables = [v for v in entry.get('vars') or [] if isinstance(v, dict)]
    values = variable_values(variables)
    by_id = {v.get('varID'): v for v in variables}
    view = entry.get('appViewURL') or f'{url}/members/protocol/appView/?protID={entry.get("protID")}'

    def shown(var_id: int) -> str:
        v = by_id.get(var_id)
        if not v:
            return ''
        text = values.get(var_id, (None, ''))[1] or f'[{v.get("name") or "value"}]'
        unit = f' {escape(v.get("unit") or "")}' if v.get('unit') else ''
        extra = ''
        if v.get('varType') == 'combobox' and len(_choices(v)) > 1:
            extra = f' <i>(or {escape(", ".join(_choices(v)[1:]))}{unit})</i>'
        return f'<strong>{escape(text)}{unit}</strong>{extra}'

    def prepare(html: str) -> str:
        html = re.sub(r'\{\{\s*var:id\((\d+)\)\s*\}\}', lambda m: shown(int(m.group(1))), html or '')
        html = re.sub(r'\{var(\d+)\}', lambda m: shown(int(m.group(1))) or m.group(0), html)
        html = _JS_LINK.sub(lambda m: f'<a data-note="{notes_by_prot[int(m.group(1))]}">'
                            if int(m.group(1)) in notes_by_prot else '<a>', html)
        html = re.sub(r'<img\b[^>]*>', f'<a href="{escape(view)}">[a picture, in eLabJournal]</a>', html, flags=re.I)
        return html

    blocks: List[dict] = []
    intro = f'<p>{escape(entry["description"])}</p>' if (entry.get('description') or '').strip() else ''
    intro += (f'<p><i>From eLabJournal: <a href="{escape(view)}">{escape(entry.get("name") or "the protocol")}</a>, '
              f'version {escape(str(entry.get("version") or 1))}, imported {date.today().strftime("%d-%m-%Y")}.</i></p>')
    blocks.append({'type': 'text', 'html': intro})

    pending: List[dict] = []

    def flush():
        if pending:
            blocks.append({'type': 'steps', 'title': '', 'items': list(pending)})
            pending.clear()

    for step in sorted((s for s in entry.get('steps') or [] if isinstance(s, dict)), key=lambda s: s.get('order') or 0):
        name = (step.get('name') or '').strip()
        html = prepare(step.get('contents') or '')
        if step.get('duration'):
            html += f' <i>({escape(str(step["duration"]))})</i>'
        line = _inline(html)
        simple = not _RICH.search(html) and not re.search(r'<br', line, re.I) and len(line) <= 600
        if simple:
            if name and not _GENERIC.fullmatch(name):
                line = f'<b>{escape(name)}:</b> {line}' if line else f'<b>{escape(name)}</b>'
            if line:
                pending.append({'id': content_mod.new_id(), 'html': line})
            continue
        flush()
        blocks.extend(importing.html_blocks(f'<h3>{escape(name)}</h3>{html}' if name else html, lambda src: None))
    flush()

    if variables:
        columns = [('Variable', 'text'), ('What it is', 'text'), ('Value', 'text'), ('Unit', 'text'), ('Formula or choices', 'text')]
        rows = []
        for v in variables:
            # A formula written with the variables' names (a cell starting with "=" would be worked out as the table's own).
            how = (re.sub(r'var(\d+)', lambda m: str(by_id.get(int(m.group(1)), {}).get('name') or m.group(0)),
                          str(v.get('contents') or '')).replace('*', ' × ').replace('/', ' ÷ ')
                   if v.get('varType') == 'formula' else ', '.join(_choices(v)))
            rows.append({'id': content_mod.new_id(), 'cells': [
                escape(v.get('name') or ''), escape(v.get('description') or ''),
                escape(values.get(v.get('varID'), (None, ''))[1]), escape(v.get('unit') or ''), escape(how)]})
        blocks.append({'type': 'text', 'html': '<p><i>Amounts above are for the first choice of each setting; '
                                               'in eLab they follow the one chosen.</i></p>'})
        blocks.append({'type': 'table', 'title': 'eLab variables', 'scale': None,
                       'columns': [{'name': n, 'kind': k, 'unit': '', 'formula': ''} for n, k in columns],
                       'rows': rows[:content_mod.MAX_ROWS]})
    return blocks


# --- importing -------------------------------------------------------------------------

def _library_folder(conn, person, root: str, title: str, label: Optional[Tuple[str, str]]) -> str:
    if label:
        row = conn.execute('SELECT n.id FROM attributes a JOIN notes n ON n.id = a.note_id JOIN branches b ON b.note_id = n.id '
                           "WHERE a.type = 'label' AND a.name = ? AND a.value = ? AND b.parent_id = ? AND n.deleted_at IS NULL",
                           (label[0], label[1], root)).fetchone()
    else:
        row = conn.execute("SELECT n.id FROM notes n JOIN branches b ON b.note_id = n.id WHERE b.parent_id = ? "
                           "AND n.type = 'folder' AND n.title = ? AND n.deleted_at IS NULL", (root, title)).fetchone()
    if row:
        return row[0]
    folder = notes._create(conn, title=title, type='folder', space='library', owner=None, by=person.username,
                           parent_id=root, content=[{'id': content_mod.new_id(), 'type': 'text', 'html': ''}],
                           kind='imported', lab=person.lab_id)
    if label:
        notes._label(conn, folder, *label)
    return folder


def run(person, ids: List[Any]) -> dict:
    """Import (or bring up to date) these eLab protocols into the person's lab's library."""
    url, token = _need(person)
    try:
        wanted = list(dict.fromkeys(int(i) for i in ids))
    except (TypeError, ValueError):
        raise ValueError('Choose protocols by their eLab ids')
    if not wanted:
        raise ValueError('Choose at least one protocol')
    if len(wanted) > MAX_AT_ONCE:
        raise ValueError(f'At most {MAX_AT_ONCE} protocols at a time')
    host = _host(url)
    root = notes.library_root()

    # Everything is read from eLab first, so a failure there changes nothing here.
    listed = {p.get('protID'): p for p in (_fetch(url, token, 'protocols') or []) if isinstance(p, dict)}
    entries = []
    for prot in wanted:
        summary = listed.get(prot)
        if not summary:
            raise ValueError(f'eLab protocol {prot} is not among those the lab\'s connection sees')
        entry = _fetch(url, token, f'protocols/version/{summary["protVersionID"]}?$expand=steps,vars')
        entries.append({**summary, **(entry if isinstance(entry, dict) else {})})

    report = {'added': 0, 'updated': 0, 'skipped': [], 'folder': None, 'notes': {}}
    with connect() as conn:
        here = _imported(conn, host)
        top = _library_folder(conn, person, root, FOLDER_TITLE, (ROOT_LABEL, str(person.lab_id or '')))
        report['folder'] = top
        folders: Dict[str, str] = {}
        fresh, blocked = set(), set()
        for e in entries:
            prot = e['protID']
            if prot in here:
                if not notes.can_edit(person, notes._row(conn, here[prot])):
                    report['skipped'].append(f'{e.get("name")} (already in the library, imported by another lab)')
                    blocked.add(prot)
                continue
            category = (e.get('category') or '').strip() or 'Uncategorised'
            if category not in folders:
                folders[category] = _library_folder(conn, person, top, category[:200], None)
            note_id = notes._create(conn, title=(e.get('name') or 'Untitled').strip()[:200], type='protocol',
                                    space='library', owner=None, by=person.username, parent_id=folders[category],
                                    content=[], kind='imported', lab=person.lab_id)
            notes._label(conn, note_id, LABEL, f'{host}:{prot}')
            here[prot] = note_id
            fresh.add(prot)

        for e in entries:
            prot, name = e['protID'], (e.get('name') or 'Untitled').strip()[:200]
            if prot in blocked:
                continue
            note_id = here[prot]
            print_ = hashlib.sha256(json.dumps([CONVERTER] + [e.get(k) for k in ('name', 'description', 'version', 'steps', 'vars')]
                                               + [sorted(here.items())], sort_keys=True, default=str).encode()).hexdigest()
            kept = conn.execute("SELECT id, value FROM attributes WHERE note_id = ? AND type = 'label' AND name = ?",
                                (note_id, PRINT_LABEL)).fetchone()
            if prot not in fresh and kept and kept[1] == print_:
                report['notes'][prot] = note_id          # as it is in eLab already
                continue
            if kept:
                conn.execute('UPDATE attributes SET value = ? WHERE id = ?', (print_, kept[0]))
            else:
                notes._label(conn, note_id, PRINT_LABEL, print_)
            blocks = content_mod.clean_blocks(protocol_blocks(e, here, url), username=person.username)
            body = json.dumps(blocks)
            if prot in fresh:
                conn.execute('UPDATE revisions SET content = ? WHERE note_id = ? AND number = 1', (body, note_id))
                conn.execute('UPDATE notes SET content = ?, search_text = ? WHERE id = ?',
                             (body, content_mod.plain_text(blocks), note_id))
                report['added'] += 1
            else:
                number = notes._keep_revision(conn, note_id, name, body, person.username, 'imported',
                                              f'updated from eLabJournal, version {e.get("version") or 1}')
                conn.execute('UPDATE notes SET title = ?, content = ?, search_text = ?, revision = ?, '
                             'version = version + 1, updated_by = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                             (name, body, content_mod.plain_text(blocks), number, person.username, note_id))
                report['updated'] += 1
            notes._index_links(conn, note_id, blocks)
            report['notes'][prot] = note_id
    notes._forget_shares()
    return report
