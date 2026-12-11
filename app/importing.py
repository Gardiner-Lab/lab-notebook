"""
Notes made elsewhere, brought into a notebook with their folders kept.

What is uploaded is whatever the person exported themselves - nothing here reaches
into another program:

- Markdown (.md, .markdown), HTML (.html, .htm) and plain text (.txt) files, each a page.
  This covers Apple Notes (exported to Markdown or HTML, by Notes itself or an app such
  as Exporter), Obsidian, Bear, Joplin and the like.
- Evernote exports (.enex): each a folder named after the file, with a page per note.
- Any of these in a .zip, or a whole folder chosen at once. Folders become folder pages
  with their notes under them, as deep as they go.

Pictures and files a note refers to (by a relative path, or embedded as data: URIs, or
an Evernote resource) are attached to its page and shown where they were. Files nothing
refers to are attached to the folder they were in. Tables become the notebook's tables.

Everything lands in one new folder, "Imported <date>" or named after the zip, under the
page chosen, so an import that went wrong is removed by deleting that one folder.
"""

import base64
import binascii
import hashlib
import io
import json
import mimetypes
import posixpath
import re
import zipfile
from datetime import date
from html import escape
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

import markdown as markdown_lib

from app import attachments, content as content_mod, notes
from app.db import connect

PAGE_TYPES = {'.md': 'markdown', '.markdown': 'markdown', '.mdown': 'markdown',
              '.html': 'html', '.htm': 'html', '.txt': 'text', '.enex': 'enex'}
MAX_FILES = 5000
MAX_TOTAL = 512 * 1024 * 1024           # what the upload may unpack to, all told
MAX_NOTES = 3000
IGNORED = re.compile(r'(^|/)(__MACOSX|\.DS_Store|\.git|\._[^/]*|Thumbs\.db|desktop\.ini)(/|$)', re.I)


class ImportError_(ValueError):
    """Something about the upload as a whole that stops the import."""


# --- the files uploaded, as one tree of paths -----------------------------------

def _clean_path(path: str) -> str:
    parts = [p for p in str(path or '').replace('\\', '/').split('/') if p not in ('', '.', '..')]
    return '/'.join(parts)


def expand(files: List[Tuple[str, bytes]]) -> Dict[str, bytes]:
    """Every file uploaded, a zip's contents in place of the zip, by its path (folders with /)."""
    tree: Dict[str, bytes] = {}
    total = 0

    def put(path: str, data: bytes):
        nonlocal total
        path = _clean_path(path)
        if not path or IGNORED.search(path):
            return
        total += len(data)
        if total > MAX_TOTAL:
            raise ImportError_(f'The upload unpacks to more than {MAX_TOTAL // (1024 * 1024)} MB')
        if len(tree) >= MAX_FILES:
            raise ImportError_(f'At most {MAX_FILES} files in one import')
        tree[path] = data

    for name, data in files:
        if name.lower().endswith('.zip'):
            try:
                archive = zipfile.ZipFile(io.BytesIO(data))
            except zipfile.BadZipFile:
                raise ImportError_(f'{posixpath.basename(name)} is not a zip file that can be read')
            # Several zips at once: each one's contents under its name, so they do not mix.
            prefix = posixpath.splitext(posixpath.basename(_clean_path(name)))[0] if len(files) > 1 else ''
            for m in archive.infolist():
                if m.is_dir():
                    continue
                if m.file_size > MAX_TOTAL:
                    raise ImportError_(f'{m.filename} in {name} is too large')
                put(posixpath.join(prefix, m.filename) if prefix else m.filename, archive.read(m))
        else:
            put(name, data)
    if not tree:
        raise ImportError_('Nothing to import: choose Markdown, HTML, text or Evernote (.enex) files, a folder, or a zip of them')
    return tree


# --- HTML, from any source, as notebook blocks -----------------------------------

_DROP = {'script', 'style', 'head', 'title', 'noscript', 'iframe', 'object', 'embed', 'template', 'svg', 'math'}
_VOID = {'br', 'hr', 'img', 'input', 'meta', 'link', 'col', 'wbr', 'source'}
_RENAME = {'h4': 'h3', 'h5': 'h3', 'h6': 'h3', 'strike': 's', 'del': 's', 'ins': 'u', 'tt': 'code',
           'kbd': 'code', 'samp': 'code', 'var': 'i', 'cite': 'i', 'dfn': 'i', 'q': 'span'}
_BLOCKISH = {'div', 'section', 'article', 'header', 'footer', 'main', 'aside', 'nav', 'figure',
             'figcaption', 'dl', 'dt', 'dd', 'address', 'center', 'en-note', 'body', 'html', 'details', 'summary'}


class _Html(HTMLParser):
    """
    Rewrites a note's HTML into what a notebook's text holds, and splits out its tables.

    ``resolve(src)`` gives an attachment id for a picture or file the note refers to, or None.
    ``media(hash)`` does the same for an Evernote <en-media>. Pictures from elsewhere on the
    web, which the notebook will not load, become links to them.
    """

    def __init__(self, resolve, media=None):
        super().__init__(convert_charrefs=True)
        self.resolve, self.media = resolve, media or (lambda h: None)
        self.blocks: List[dict] = []
        self.out: List[str] = []
        self.drop = 0
        self.table: Optional[dict] = None      # {'rows': [[cell html]], 'head': bool}
        self.cell: Optional[List[str]] = None

    # where text goes: a table cell while inside one, otherwise the running text
    def _emit(self, s: str):
        (self.cell if self.cell is not None else self.out).append(s)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v or '') for k, v in attrs}
        if tag in _DROP:
            if tag not in _VOID:
                self.drop += 1
            return
        if self.drop:
            return
        if tag == 'table':
            self.table = {'rows': [], 'head': False}
            return
        if self.table is not None:
            if tag == 'tr':
                self.table['rows'].append([])
                return
            if tag in ('td', 'th'):
                if not self.table['rows']:
                    self.table['rows'].append([])
                if tag == 'th' and len(self.table['rows']) == 1:
                    self.table['head'] = True
                self.cell = []
                return
            if tag in ('thead', 'tbody', 'tfoot', 'caption', 'colgroup', 'col'):
                return
        if tag == 'en-todo':
            self._emit('☑ ' if a.get('checked') == 'true' else '☐ ')
            return
        if tag == 'en-media':
            self._attachment(self.media(a.get('hash', '')), a.get('type', ''), '')
            return
        if tag == 'input' and a.get('type') == 'checkbox':
            self._emit('☑ ' if 'checked' in a else '☐ ')
            return
        if tag == 'img':
            self._picture(a.get('src', ''), a.get('alt', '') or a.get('title', ''))
            return
        if tag == 'a':
            href = a.get('href', '')
            local = self.resolve(href) if href and not urlparse(href).scheme else None
            if re.fullmatch(r'[0-9a-f]{1,80}', a.get('data-note', '')):
                self._emit(f'<a data-note="{a["data-note"]}">')
            elif local:
                self._emit(f'<a data-attachment="{local}">')
            elif href.startswith(('http://', 'https://', 'mailto:')):
                self._emit(f'<a href="{escape(href)}">')
            else:
                self._emit('<a>')
            return
        if tag in _BLOCKISH:
            if self.cell is None:
                self._emit('<p>')
            return
        tag = _RENAME.get(tag, tag)
        if tag in content_mod.TEXT_TAGS:
            self._emit(f'<{tag}>')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _DROP:
            self.drop = max(0, self.drop - 1)
            return
        if self.drop:
            return
        if self.table is not None:
            if tag in ('td', 'th') and self.cell is not None:
                if not self.table['rows']:
                    self.table['rows'].append([])
                self.table['rows'][-1].append(''.join(self.cell))
                self.cell = None
                return
            if tag == 'table':
                self._table()
                return
            if tag in ('tr', 'thead', 'tbody', 'tfoot', 'caption'):
                return
        if tag in _BLOCKISH:
            if self.cell is None:
                self._emit('</p>')
            return
        tag = _RENAME.get(tag, tag)
        if tag in content_mod.TEXT_TAGS and tag not in _VOID:
            self._emit(f'</{tag}>')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() in _DROP and tag.lower() not in _VOID:
            self.drop = max(0, self.drop - 1)

    def handle_data(self, data):
        if not self.drop:
            self._emit(escape(data, quote=False))

    def _picture(self, src: str, alt: str):
        if src.startswith('data:'):
            att = self.resolve(src)
            if att:
                self._emit(f'<img data-attachment="{att}" alt="{escape(alt)}">')
            return
        if urlparse(src).scheme in ('http', 'https'):
            self._emit(f'<a href="{escape(src)}">{escape(alt or "picture")}</a>')
            return
        att = self.resolve(src)
        if att:
            self._emit(f'<img data-attachment="{att}" alt="{escape(alt)}">')
        elif src:
            self._emit(f'[{escape(alt or posixpath.basename(unquote(src)))}]')

    def _attachment(self, found, mime: str, alt: str):
        if not found:
            return
        att, filename = found
        if mime.startswith('image/') or (mimetypes.guess_type(filename)[0] or '').startswith('image/'):
            self._emit(f'<img data-attachment="{att}" alt="{escape(filename)}">')
        else:
            self._emit(f'<a data-attachment="{att}">{escape(filename)}</a>')

    def _table(self):
        blank = lambda c: not re.sub(r'<[^>]+>|&nbsp;|\xa0|\s', '', c)
        rows = [[('' if blank(c) else c.replace('\xa0', ' ').strip()) for c in r] for r in self.table['rows']]
        rows = [r for r in rows if any(r)]
        head = self.table['head']
        self.table = None
        if not rows:
            return
        # Columns left empty in every row (tables used for layout) are dropped.
        keep = [i for i in range(max(len(r) for r in rows)) if any(i < len(r) and r[i] for r in rows)]
        rows = [[r[i] if i < len(r) else '' for i in keep] for r in rows]
        width = min(content_mod.MAX_COLUMNS, len(keep))
        if not width:
            return
        # A table without a header row and at most two columns is layout (a list of materials, a label
        # and its value): it reads better as lines of text than as a table with made-up column names.
        if not head and width <= 2:
            for r in rows:
                cells = [c for c in r[:2] if c]
                joiner = ' ' if len(cells) == 2 and re.sub(r'<[^>]+>', '', cells[0]).rstrip().endswith(':') else ' — '
                self.out.append(f'<p>{joiner.join(cells)}</p>')
            return
        names = [re.sub(r'<[^>]+>', '', c).strip() for c in rows[0]] if head else []
        body = rows[1:] if head else rows
        self._flush()          # the text before the table, in a box of its own
        columns = [{'name': (names[i] if i < len(names) and names[i] else f'Column {chr(65 + i) if i < 26 else i + 1}')[:200],
                    'kind': 'text', 'unit': '', 'formula': ''} for i in range(width)]
        for start in range(0, max(1, len(body)), content_mod.MAX_ROWS):
            chunk = body[start:start + content_mod.MAX_ROWS]
            self.blocks.append({'id': content_mod.new_id(), 'type': 'table', 'title': '', 'scale': None,
                                'columns': columns,
                                'rows': [{'id': content_mod.new_id(),
                                          'cells': [(r[i] if i < len(r) else '')[:content_mod.MAX_CELL] for i in range(width)]}
                                         for r in chunk]})

    def _flush(self):
        html = ''.join(self.out).strip()
        self.out = []
        # Empty paragraphs left by wrappers (<div><div>…) are dropped.
        html = re.sub(r'(<p>\s*(<br>\s*)*</p>\s*)+', lambda m: '<p><br></p>' if '<br>' in m.group(0) else '', html)
        if not re.sub(r'<(?!img)[^>]*>', '', html).strip():
            return
        # A long note is kept whole, in as many text boxes as it takes.
        while html:
            if len(html) <= content_mod.MAX_HTML:
                piece, html = html, ''
            else:
                cut = html.rfind('</p>', 0, content_mod.MAX_HTML - 10)
                cut = cut + 4 if cut > 0 else content_mod.MAX_HTML - 10
                piece, html = html[:cut], html[cut:]
            self.blocks.append({'id': content_mod.new_id(), 'type': 'text', 'html': piece})

    def result(self) -> List[dict]:
        self.close()
        if self.table is not None:
            self._table()
        self._flush()
        return self.blocks


def html_blocks(html: str, resolve, media=None) -> List[dict]:
    parser = _Html(resolve, media)
    parser.feed(html)
    return parser.result()


_TASK = re.compile(r'^(\s*[-*+]\s+)\[([ xX])\]\s+', re.M)


def markdown_html(text: str) -> str:
    # Task lists ("- [ ] thing") as ticked or empty boxes, which plain Markdown does not know.
    text = _TASK.sub(lambda m: f'{m.group(1)}{"☑" if m.group(2) in "xX" else "☐"} ', text)
    # Obsidian-style embeds and links: ![[picture.png]] and [[Other note]].
    text = re.sub(r'!\[\[([^\]|]+)(\|[^\]]*)?\]\]', lambda m: f'![]({m.group(1).strip().replace(" ", "%20")})', text)
    text = re.sub(r'\[\[([^\]|]+)(\|([^\]]*))?\]\]', lambda m: m.group(3) or m.group(1), text)
    return markdown_lib.markdown(text, extensions=['tables', 'fenced_code', 'sane_lists', 'nl2br'])


def text_html(text: str) -> str:
    paragraphs = re.split(r'\n\s*\n', text.strip())
    return ''.join(f'<p>{escape(p).replace(chr(10), "<br>")}</p>' for p in paragraphs if p.strip())


def _decode(data: bytes) -> str:
    for enc in ('utf-8-sig', 'utf-16') if data[:2] in (b'\xff\xfe', b'\xfe\xff') else ('utf-8-sig',):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode('latin-1')


# --- Evernote ----------------------------------------------------------------------

def enex_notes(data: bytes) -> List[dict]:
    """The notes in an Evernote export: [{title, html, resources: {md5: (filename, mime, bytes)}}]."""
    try:
        # ElementTree resolves no external entities, and the expat it uses refuses entity bombs.
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ImportError_(f'An Evernote export could not be read: {exc}')
    found = []
    for note in root.iter('note'):
        resources = {}
        for res in note.findall('resource'):
            raw = (res.findtext('data') or '').strip()
            try:
                blob = base64.b64decode(re.sub(r'\s+', '', raw))
            except (binascii.Error, ValueError):
                continue
            mime = res.findtext('mime') or 'application/octet-stream'
            name = res.findtext('resource-attributes/file-name') or ''
            if not name:
                ext = mimetypes.guess_extension(mime) or ''
                name = f'attachment{ext}'
            resources[hashlib.md5(blob).hexdigest()] = (name, mime, blob)
        body = note.findtext('content') or ''
        body = re.sub(r'^\s*<\?xml[^>]*\?>', '', body)
        body = re.sub(r'<!DOCTYPE[^>]*>', '', body, flags=re.I)
        found.append({'title': (note.findtext('title') or 'Untitled').strip(), 'html': body, 'resources': resources,
                      'tags': [t.text for t in note.findall('tag') if t.text]})
    return found


# --- putting it into the notebook -----------------------------------------------------

def _title_from(path: str) -> str:
    stem = posixpath.splitext(posixpath.basename(path))[0]
    return (stem.strip() or 'Untitled')[:200]


def run(person, parent_id: str, files: List[Tuple[str, bytes]], name: Optional[str] = None) -> dict:
    """Import the files under ``parent_id``; what was made, to report and to open."""
    parent = notes._visible(person, parent_id)
    if not notes.can_add_under(person, parent):
        raise notes.Forbidden('You cannot add notes here')
    tree = expand(files)
    # Everything in one folder (a zip of "Notes/", or a folder chosen): that folder is the import's own.
    tops = {p.split('/')[0] for p in tree}
    single = next(iter(tops)) if len(tops) == 1 and all('/' in p for p in tree) else None
    if single:
        tree = {p[len(single) + 1:]: d for p, d in tree.items()}
    pages = sorted(p for p in tree if posixpath.splitext(p)[1].lower() in PAGE_TYPES)
    if not pages:
        raise ImportError_('No notes found: choose Markdown, HTML, text or Evernote (.enex) files, a folder, or a zip of them')
    lower = {p.lower(): p for p in tree}
    used = set()
    report = {'pages': 0, 'folders': 0, 'attachments': 0, 'skipped': []}

    space, owner = parent['space'], parent['owner']
    lab = person.lab_id
    top_name = name or single or (posixpath.splitext(posixpath.basename(files[0][0]))[0]
                                  if len(files) == 1 and files[0][0].lower().endswith('.zip') else '')
    top_name = (top_name or f'Imported {date.today().isoformat()}')[:200]

    with connect() as conn:
        def new(title, type_, under, blocks=None):
            blocks = content_mod.clean_blocks(blocks or [{'type': 'text', 'html': ''}], username=person.username)
            return notes._create(conn, title=title, type=type_, space=space, owner=owner, by=person.username,
                                 parent_id=under, content=blocks, kind='imported', lab=lab)

        root = new(top_name, 'folder', parent_id)
        report['folders'] += 1
        folders = {'': root}

        def folder(path: str) -> str:
            if path in folders:
                return folders[path]
            up = folder(posixpath.dirname(path))
            folders[path] = new(posixpath.basename(path)[:200] or 'Folder', 'folder', up)
            report['folders'] += 1
            return folders[path]

        def attach(note_id: str, filename: str, data: bytes) -> Optional[str]:
            if not data or len(data) > attachments.MAX_BYTES:
                report['skipped'].append(f'{filename} (empty or larger than {attachments.MAX_BYTES // (1024 * 1024)} MB)')
                return None
            att = content_mod.new_id() + content_mod.new_id()
            clean = attachments._clean_name(filename)
            conn.execute('INSERT INTO attachments (id, note_id, filename, mime, size, sha256, data, created_by) '
                         'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                         (att, note_id, clean, attachments._sniff(data, clean), len(data),
                          hashlib.sha256(data).hexdigest(), data, person.username))
            report['attachments'] += 1
            return att

        def make_page(title: str, under: str, build) -> None:
            if report['pages'] >= MAX_NOTES:
                report['skipped'].append(f'{title} (more than {MAX_NOTES} notes in one import)')
                return
            page = new(title, 'page', under)
            blocks = build(page)
            if not blocks:
                blocks = [{'type': 'text', 'html': ''}]
            blocks = content_mod.clean_blocks(blocks[:content_mod.MAX_BLOCKS], username=person.username)
            body = json.dumps(blocks)
            conn.execute('UPDATE notes SET content = ?, search_text = ? WHERE id = ?',
                         (body, content_mod.plain_text(blocks), page))
            conn.execute('UPDATE revisions SET content = ? WHERE note_id = ? AND number = 1', (body, page))
            notes._index_links(conn, page, blocks)
            report['pages'] += 1

        for path in pages:
            ext = posixpath.splitext(path)[1].lower()
            kind = PAGE_TYPES[ext]
            here = posixpath.dirname(path)
            data = tree[path]

            if kind == 'enex':
                book = folder(posixpath.join(here, _title_from(path)) if here else _title_from(path))
                for n in enex_notes(data):
                    def build(page, n=n):
                        by_hash = {}

                        def media(h):
                            if h not in by_hash and h in n['resources']:
                                fname, _, blob = n['resources'][h]
                                att = attach(page, fname, blob)
                                by_hash[h] = (att, fname) if att else None
                            return by_hash.get(h)
                        blocks = html_blocks(n['html'], lambda src: None, media)
                        # Resources the note's text does not show are attached all the same, and listed.
                        rest = [h for h in n['resources'] if h not in by_hash]
                        links = [media(h) for h in rest]
                        extra = ''.join(f'<p><a data-attachment="{a}">{escape(f)}</a></p>' for a, f in filter(None, links))
                        if n['tags']:
                            extra += f'<p><i>Tags: {escape(", ".join(n["tags"]))}</i></p>'
                        if extra:
                            blocks.append({'type': 'text', 'html': extra})
                        return blocks
                    make_page(n['title'][:200] or 'Untitled', book, build)
                continue

            def build(page, path=path, kind=kind, here=here, data=data):
                attached: Dict[str, str] = {}

                def resolve(src: str) -> Optional[str]:
                    if src.startswith('data:'):
                        m = re.match(r'data:([\w/+.-]+)?(;base64)?,(.*)', src, re.S)
                        if not m or not m.group(2):
                            return None
                        try:
                            blob = base64.b64decode(m.group(3))
                        except (binascii.Error, ValueError):
                            return None
                        mime = m.group(1) or 'application/octet-stream'
                        return attach(page, f'picture{len(attached) + 1}{mimetypes.guess_extension(mime) or ""}', blob)
                    target = _clean_path(posixpath.normpath(posixpath.join(here, unquote(src.split('#')[0].split('?')[0]))))
                    real = tree.get(target) and target or lower.get(target.lower())
                    if not real or real in pages:
                        return None
                    if real not in attached:
                        att = attach(page, posixpath.basename(real), tree[real])
                        if not att:
                            return None
                        attached[real] = att
                        used.add(real)
                    return attached[real]

                text = _decode(data)
                if kind == 'markdown':
                    # A first heading that only repeats the file's name is the title, not part of the page.
                    first = re.match(r'\s*#\s+(.+?)\s*\n', text)
                    if first and first.group(1).strip().lower() == _title_from(path).lower():
                        text = text[first.end():]
                    html = markdown_html(text)
                elif kind == 'html':
                    html = text
                else:
                    html = text_html(text)
                return html_blocks(html, resolve)

            make_page(_title_from(path), folder(here), build)

        # Files no note refers to go with the folder they were in, so nothing uploaded is lost.
        for path in sorted(tree):
            if path in pages or path in used:
                continue
            here = posixpath.dirname(path)
            # The folder of pictures beside a note ("Note.md" + "Note/" or "attachments/") is not made a page.
            attach(folder(here) if here in folders or not here else folders[''], path.replace('/', ' › '), tree[path])
    notes._forget_shares()
    return {'root': root, **report}
