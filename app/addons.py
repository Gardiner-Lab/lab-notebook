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
"files".

An entry can also carry citations (Zotero sends these), each as its reference
manager formats it, with the item's data as CSL-JSON, a link and the person's
notes on it:

     "citations": [{"html": "Smith, J. (2024). <i>Leaf growth at night</i>. ...",
                    "csl": {"type": "article-journal", "title": "...", "DOI": "10.1/x", ...},
                    "url": "https://doi.org/10.1/x", "note": "<p>Notes on it</p>"}]

They are listed in the section, in that order, and their CSL-JSON is kept as
references.json beside them, which any reference manager imports. It becomes a section at the end of the page, headed with where it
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

from app import attachments, dates, notes, people
from app import content as content_mod
from app.people import Person

ROLES = ('figure', 'video', 'data', 'code', 'log', 'other')
MAX_FILES = 12
# The notebook keeps what people look at, not the data: a timelapse comes as a preview.
MAX_VIDEO_BYTES = int(os.environ.get('ADDON_MAX_VIDEO_MB', '25')) * 1024 * 1024
MAX_CODE_CHARS = 60_000
MAX_PARAMETERS_CHARS = 20_000
MAX_CITATIONS = 50
MAX_CSL_CHARS = 20_000
MAX_NOTE_CHARS = 20_000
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
    today = dates.day_title(date.today())          # offered first already, as today's page
    pages = [{'id': n['id'], 'title': n['title'], 'type': n['type'], 'where': n['where'],
              'updated_at': n['updated_at']}
             for n in found if all(w in n['title'].lower() for w in words)
             and not n['title'].startswith(HOW_MADE) and not (n['type'] == 'day' and n['title'] == today)][:25]       # an entry's own "How this was made" page is no place for another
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


def _local_time(value) -> str:
    """An ISO time as the lab reads it (19-12-2026 19:57, its own time zone); as sent when it is not one."""
    text = _text(value, 40)
    try:
        when = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text
    if when.tzinfo is not None:
        when = when.astimezone()
    return when.strftime('%d-%m-%Y %H:%M')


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
        html.append(f'<p><b>Made on:</b> {escape(_local_time(made_with["made_at"]))}</p>')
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


def _url(value) -> str:
    url = _text(value, 1000)
    return url if re.match(r'^https?://[^\s<>"]+$', url) else ''


def _fallback_reference(csl: dict) -> str:
    """A reference from CSL-JSON alone, when none came formatted: Authors (year). Title. Journal."""
    names = []
    for a in (csl.get('author') or [])[:6]:
        if isinstance(a, dict):
            names.append(_text(a.get('literal') or ', '.join(filter(None, [a.get('family'), a.get('given')])), 100))
    if len(csl.get('author') or []) > 6:
        names.append('et al.')
    issued = csl.get('issued') if isinstance(csl.get('issued'), dict) else {}
    parts = issued.get('date-parts') or [[]]
    year = parts[0][0] if parts and isinstance(parts[0], list) and parts[0] else ''
    out = ', '.join(n for n in names if n)
    if year:
        out += f' ({escape(str(year))})'
    title = _text(csl.get('title'), 500)
    container = _text(csl.get('container-title'), 300)
    pieces = [escape(out)] if out else []
    if title:
        pieces.append(escape(title))
    if container:
        pieces.append(f'<i>{escape(container)}</i>')
    # A journal's abbreviation ends in its own full stop: no second one, inside or after the italics.
    pieces = [re.sub(r'\.(</i>)?$', r'\1', p) for p in pieces]
    return '. '.join(pieces) + ('.' if pieces else '')


def _citations(raw) -> List[dict]:
    """The citations of an entry, cleaned: each a formatted reference, its CSL-JSON, a link and notes."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ValueError('citations must be a list')
    if len(raw) > MAX_CITATIONS:
        raise ValueError(f'At most {MAX_CITATIONS} citations in one entry')
    out = []
    for c in raw:
        if not isinstance(c, dict):
            raise ValueError('Each citation must be an object')
        csl = c.get('csl') if isinstance(c.get('csl'), dict) else {}
        if len(json.dumps(csl)) > MAX_CSL_CHARS:
            raise ValueError('A citation\'s CSL-JSON is too long')
        html = content_mod.clean_inline(c.get('html'), 4000) or _fallback_reference(csl)
        if not html:
            raise ValueError('A citation needs its reference (html) or its data (csl)')
        doi = _text(csl.get('DOI'), 200)
        url = _url(c.get('url')) or (f'https://doi.org/{doi}' if re.match(r'^10\.\S+$', doi) else '') or _url(csl.get('URL'))
        note = content_mod.clean_html(str(c.get('note') or '')[:MAX_NOTE_CHARS]).strip()
        # A picture in a Zotero note stays in Zotero: an empty one would show as a broken image here.
        note = re.sub(r'<img(?![^>]*\bdata-attachment=)[^>]*>', '<i>[picture in Zotero]</i>', note)
        note = re.sub(r'<a(?![^>]*\bhref=)[^>]*>(.*?)</a>', r'\1', note, flags=re.S)       # a link that went nowhere
        out.append({'html': html, 'csl': csl, 'url': url, 'note': note})
    return out


def _citation_html(citations: List[dict]) -> List[str]:
    html = []
    for c in citations:
        ref, url = c['html'], c['url']
        anchor = f'<a href="{escape(url)}">{escape(url)}</a>' if url else ''
        if url and '<a ' not in ref and escape(url) in ref:
            ref = ref.replace(escape(url), anchor, 1)          # the style printed the link: make it one
        elif url and '<a ' not in ref:
            ref = f'{ref} {anchor}'
        html.append(f'<p>{ref}</p>')
        if c['note']:
            html.append(f'<blockquote>{c["note"]}</blockquote>')
    return html


def add_entry(person: Person, addon_id: str, entry, uploads: List[tuple]) -> dict:
    """An entry from an add-on, put at the end of its page (see the top of this file)."""
    if not isinstance(entry, dict):
        raise ValueError('Send the entry as JSON')
    title = _text(entry.get('title')) or 'Untitled'
    files = _files(entry, uploads)
    citations = _citations(entry.get('citations'))
    if citations and any(c['csl'] for c in citations):
        if len(files) >= MAX_FILES:
            raise ValueError(f'At most {MAX_FILES - 1} files in an entry with citations')
        # Their data, for a reference manager: CSL-JSON imports into Zotero, Mendeley, EndNote...
        csl = [dict(c['csl'], id=c['csl'].get('id') or f'ref{i + 1}') for i, c in enumerate(citations) if c['csl']]
        # Named for what it holds, so several on one page can be told apart.
        first = csl[0]
        who = (first.get('author') or [{}])[0] if isinstance(first.get('author'), list) else {}
        year = ((first.get('issued') or {}).get('date-parts') or [[None]])[0][0] if isinstance(first.get('issued'), dict) else None
        stem = re.sub(r'[^a-z0-9]+', '-', ' '.join(str(x) for x in [who.get('family') or who.get('literal') or '', year or ''] if x).lower()).strip('-')
        name = f'references-{stem}.json' if stem else 'references.json'
        files.append({'name': name, 'data': json.dumps(csl, indent=2, ensure_ascii=False).encode('utf-8'),
                      'role': 'data', 'caption': ''})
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
    html.extend(_citation_html(citations))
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
