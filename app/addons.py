"""
What add-ons send into the notebook: programs on people's own computers (the
Trellis Cam desktop app, Zotero), connected to their account on the suite's
dashboard. The suite's sign-in service checks an add-on's token and names
both the person (X-Suite-User) and the add-on (X-Suite-Addon); a token is only
ever let through to the routes under /api/addons/, and main.py refuses an
add-on anywhere else too. An add-on can add to a notebook; it cannot read one.

An entry is one thing made elsewhere - a graph, a timelapse preview, a
statistics run - with its files and where it came from:

    {"title": "Leaf area, plants 1-12, nights 3-9",
     "target": {"day": "2026-12-19"} or {"note": "<page id>"},  (today when left out)
     "summary": "What it shows, in a sentence or two",
     "data": {"computer": "Lab-Mac", "path": "/Users/ana/Documents/Trellis Cam/cam-03",
              "dataset": "cam-03, 10-12-2026"},
     "made_with": {"program": "Trellis Cam", "version": "0.3.0",
                   "command": "python -m trellis_render ...", "parameters": {...},
                   "made_at": "2026-12-19T14:02:00Z"},
     "files": [{"name": "figure.png", "role": "figure", "caption": "..."},
               {"name": "preview.mp4", "role": "video"},
               {"name": "chart_data.csv", "role": "data"},
               {"name": "chart.R", "role": "code"}, {"name": "log.txt", "role": "log"}]}

sent as the form field `entry`, with each file as a `file` part named as in
"files". It becomes a section at the end of the page, headed with where it
came from, showing its figures and video, where the full data is kept (the
path, and the computer it is on: the data itself stays there), and its files;
and a "How this was made" page under it with the program, the command, the
settings and the code, so the figure can be made again.
"""

import json
import os
import re
from datetime import date, datetime
from html import escape
from typing import Dict, List, Optional

from app import attachments, notes, people
from app import content as content_mod
from app.people import Person

ROLES = ('figure', 'video', 'data', 'code', 'log', 'other')
MAX_FILES = 12
# The notebook keeps what people look at, not the data: a timelapse comes as a preview.
MAX_VIDEO_BYTES = int(os.environ.get('ADDON_MAX_VIDEO_MB', '25')) * 1024 * 1024
MAX_CODE_CHARS = 60_000
MAX_PARAMETERS_CHARS = 20_000
# Pages an add-on may put something on: a day or a page of the person's (or one shared with them to work on).
TARGET_TYPES = ('day', 'page')


def addon_name(addon_id: str) -> str:
    """The add-on's name, as the suite lists it (suite.db: addons), else its id."""
    rows = people._read(people.suite_path(), 'SELECT name FROM addons WHERE id = ?', (addon_id,))
    return rows[0]['name'] if rows else addon_id


def _text(value, limit: int = 200) -> str:
    return ' '.join(str(value or '').split())[:limit]


def hello(person: Person, addon_id: str) -> dict:
    """Who the add-on is connected as: to show in the program, and to test the connection."""
    return {'username': person.username, 'display_name': people.display_names().get(person.username),
            'addon': {'id': addon_id, 'name': addon_name(addon_id)}}


HOW_MADE = 'How this was made: '


def targets(person: Person, query: str = '') -> dict:
    """
    Where an entry can go: today, or one of the pages this person may change, most recently
    changed first. Only titles: words are matched against titles alone, so an add-on learns
    nothing of what the pages say.
    """
    words = [w.lower() for w in (query or '').split()][:8]
    found = notes.search(person, '', list(TARGET_TYPES), limit=200, editable=True)
    pages = [{'id': n['id'], 'title': n['title'], 'type': n['type'], 'where': n['where'],
              'updated_at': n['updated_at']}
             for n in found if all(w in n['title'].lower() for w in words)
             and not n['title'].startswith(HOW_MADE)][:25]       # an entry's own "How this was made" page is no place for another
    return {'today': {'date': date.today().isoformat()}, 'pages': pages}


def _target(person: Person, target) -> str:
    """The page the entry goes on: a day (started if need be), or a page they may change."""
    target = target if isinstance(target, dict) else {}
    if target.get('note'):
        with notes.connect() as conn:
            row = notes._row(conn, str(target['note']))
        if not notes.can_view(person, row) or not notes.can_edit(person, row) or row['type'] not in TARGET_TYPES:
            raise notes.Forbidden('You cannot add to this page')
        return row['id']
    raw = str(target.get('day') or '').strip()
    try:
        when = date.fromisoformat(raw) if raw else None
    except ValueError:
        raise ValueError('target.day must be YYYY-MM-DD')
    return notes.day(person, when)


def _files(entry: dict, uploads: List[tuple]) -> List[dict]:
    """The files sent, each with its role and caption from the entry (unlisted ones are 'other')."""
    if len(uploads) > MAX_FILES:
        raise ValueError(f'At most {MAX_FILES} files in one entry')
    listed: Dict[str, dict] = {}
    for f in entry.get('files') or []:
        if isinstance(f, dict) and f.get('name'):
            listed[str(f['name'])] = f
    out = []
    for name, data in uploads:
        spec = listed.get(name, {})
        role = spec.get('role') if spec.get('role') in ROLES else 'other'
        if role == 'video' and len(data) > MAX_VIDEO_BYTES:
            raise ValueError(f'{name} is larger than {MAX_VIDEO_BYTES // (1024 * 1024)} MB: send a smaller preview. '
                             'The full video stays with the data, where the entry says it is.')
        out.append({'name': name, 'data': data, 'role': role, 'caption': _text(spec.get('caption'), 300)})
    return out


def _data_line(data: dict) -> str:
    """Where the full data is: its path, on which computer. Text, not a link: it is on that computer, not here."""
    if not isinstance(data, dict):
        return ''
    path, computer, dataset = _text(data.get('path'), 1000), _text(data.get('computer'), 120), _text(data.get('dataset'), 200)
    if not path and not computer:
        return ''
    parts = ['<b>Full data:</b> ']
    if path:
        parts.append(f'<code>{escape(path)}</code>')
    if computer:
        parts.append(f' on <b>{escape(computer)}</b>' if path else f'on <b>{escape(computer)}</b>')
    if dataset:
        parts.append(f' ({escape(dataset)})')
    return '<p>' + ''.join(parts) + '</p>'


def _how_made_page(title: str, made_with: dict, data_line: str, code: List[dict], logs: List[dict],
                   addon: str) -> List[dict]:
    """The "How this was made" page: the program, the command, the settings and the code."""
    made_with = made_with if isinstance(made_with, dict) else {}
    html = [f'<p>Sent from <b>{escape(addon)}</b> (add-on).</p>']
    program = _text(made_with.get('program'), 120)
    if program:
        version = _text(made_with.get('version'), 40)
        html.append(f'<p><b>Made with:</b> {escape(program)}{" " + escape(version) if version else ""}</p>')
    if made_with.get('made_at'):
        html.append(f'<p><b>Made on:</b> {escape(_text(made_with["made_at"], 40))}</p>')
    if data_line:
        html.append(data_line)
    if made_with.get('command'):
        html.append('<h3>Command</h3>')
        html.append(f'<pre><code>{escape(str(made_with["command"])[:MAX_CODE_CHARS // 10])}</code></pre>')
    if made_with.get('parameters'):
        settings = json.dumps(made_with['parameters'], indent=2, ensure_ascii=False, default=str)[:MAX_PARAMETERS_CHARS]
        html.append('<h3>Settings</h3>')
        html.append(f'<pre><code>{escape(settings)}</code></pre>')
    budget = MAX_CODE_CHARS
    if code:
        html.append('<h3>Code</h3>')
    for f in code:
        # The file's name as it is: headings are shown in capitals, which would change it.
        html.append(f'<p><b><code>{escape(f["name"])}</code></b></p>')
        if f.get('caption'):
            html.append(f'<p>{escape(f["caption"])}</p>')
        text = f['data'].decode('utf-8', errors='replace')
        shown = text[:budget]
        budget -= len(shown)
        html.append(f'<pre><code>{escape(shown)}</code></pre>')
        if len(shown) < len(text):
            html.append('<p>The rest is in the file:</p>')
        html.append(f'<p><a data-attachment="{f["id"]}">{escape(f["name"])}</a></p>')
    if logs:
        html.append('<h3>Log</h3>')
        html.append('<p>' + ' · '.join(f'<a data-attachment="{f["id"]}">{escape(f["name"])}</a>' for f in logs) + '</p>')
    return [{'type': 'text', 'html': ''.join(html)}]


def add_entry(person: Person, addon_id: str, entry, uploads: List[tuple]) -> dict:
    """An entry from an add-on, put at the end of its page (see the top of this file)."""
    if not isinstance(entry, dict):
        raise ValueError('Send the entry as JSON')
    title = _text(entry.get('title')) or 'Untitled'
    files = _files(entry, uploads)
    page_id = _target(person, entry.get('target'))
    addon = addon_name(addon_id)
    if files:
        added = attachments.add(person, page_id, [(f['name'], f['data']) for f in files])
        for f, a in zip(files, added):
            f['id'], f['mime'], f['image'], f['video'] = a['id'], a['mime'], a['image'], a['video']

    data_line = _data_line(entry.get('data'))
    code = [f for f in files if f['role'] == 'code']
    logs = [f for f in files if f['role'] == 'log']
    made_with = entry.get('made_with')
    how_id = None
    if code or logs or (isinstance(made_with, dict) and made_with):
        # With the time it came, so two entries of the same title on one day can be told apart.
        how_id = notes.create(person, page_id, f'{HOW_MADE}{title}, {datetime.now().strftime("%H:%M")}', 'page',
                              _how_made_page(title, made_with, data_line, code, logs, addon))

    html = []
    summary = _text(entry.get('summary'), 2000)
    if summary:
        html.append(f'<p>{escape(summary)}</p>')
    for f in files:
        if f['role'] not in ('figure', 'video'):
            continue
        if f['image']:
            html.append(f'<p><img data-attachment="{f["id"]}" alt="{escape(f["name"])}"></p>')
        elif f['video']:
            html.append(f'<p><video data-attachment="{f["id"]}" title="{escape(f["name"])}"></video></p>')
        else:
            html.append(f'<p><a data-attachment="{f["id"]}">{escape(f["name"])}</a></p>')
        if f['caption']:
            html.append(f'<p><i>{escape(f["caption"])}</i></p>')
    if data_line:
        html.append(data_line)
    others = [f for f in files if f['role'] in ('data', 'other')]
    if others:
        html.append('<p><b>Files:</b> ' + ' · '.join(
            f'<a data-attachment="{f["id"]}">{escape(f["name"])}</a>' for f in others) + '</p>')
    if how_id:
        html.append(f'<p><b>How this was made:</b> <a data-note="{how_id}">the program, settings and code</a></p>')
    section = {'type': 'section', 'title': title,
               'source': {'kind': 'addon', 'id': addon_id, 'name': addon},
               'blocks': [{'type': 'text', 'html': ''.join(html) or '<p></p>'}]}
    notes.append_section(person, page_id, section, f'{title} from {addon} (add-on)')
    return {'page': page_id, 'how_made': how_id, 'files': [{'name': f['name'], 'id': f['id']} for f in files]}


ADDON_HEADER = 'X-Suite-Addon'
_ADDON_ID = re.compile(r'^[a-z][a-z0-9-]{1,39}$')


def calling_addon() -> Optional[str]:
    """The add-on that sent this request, as the suite's sign-in service said; None for a person's browser."""
    from flask import request
    return request.headers.get(ADDON_HEADER, '').strip() or None


def valid_id(addon_id: Optional[str]) -> bool:
    return bool(addon_id and _ADDON_ID.match(addon_id))
