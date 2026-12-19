"""
A person's notebook kept in step with their RSpace (ResearchSpace) account, both ways.

The connection is the person's own, made in Lab Stocks (its database is mounted read-only):
the row ``user:<username>`` of its ``rspace_settings``, with ``notebook`` among its kinds. A
notebook is one person's and an RSpace API key is one person's, so a lab's connection, or one
from the environment, is never used here. Only https, and only hosts in ``RSPACE_HOSTS`` (plain
http only to this machine itself, and only when ``RSPACE_HOSTS`` names it: for testing).

What is used of RSpace's ELN API (/api/v1, header ``apiKey``), as its OpenAPI file gives it
(rspace-os/rspace-web, src/main/webapp/resources/rspace_api_specs_*.yaml) and as a real RSpace
2.29.1 answered (tests/test_rspace_live.py):

    GET  /userDetails/whoami                 whose key this is, and their home folder
    GET  /documents?orderBy=lastModified desc    what changed there since the last round
    GET/PUT/DELETE /documents/{id}, POST /documents   a document, a new version of it, a new one
    GET  /folders/{id}, POST /folders        where a document is, and folders made for pages
    GET  /folders/tree[/{id}]                the folders to choose from
    POST /files, GET /files/{id}/file        photos and files, to and from the Gallery
    GET  /activity?actions=DELETE,RESTORE    what was deleted there

RSpace allows each key 15 requests in 15 seconds, 1,000 an hour and 5,000 a day unless its
administrator set otherwise (DevDocs/public/ApiNotes.md there). Every request goes through one
throttle (Client), which keeps three seconds between requests and stops well short of the hourly and
daily allowance, since the person's key is also Lab Stocks' and the Seed Bank's. A round that
runs out stops where it is; the next one carries on, as nothing is done twice. So the first
sync of a whole notebook takes hours, and says how far it has got. What a person is waiting for
(their folders, the two sides of a conflict) does not queue behind a round: it goes at once, as
long as no more than five requests are made in any fifteen seconds, which is what three seconds
apart comes to; the round then waits that much longer. It counts toward the same hour and day.

A page and a document are tied by a row of ``rspace_links``. Each round compares a fingerprint
of the page here and of the document there with what they were when last in step:

    only the page changed       a new version of the document is written
    only the document changed   the page gets a new version (its history says: from RSpace)
    both changed                a conflict: neither is touched until the person chooses
    a page without a document   a document is made, in folders like the notebook's, under "Trellis"
    a document without a page   is it a page already here? (below); if not, a page is made, in
                                folders like RSpace's, under "RSpace"
    the page was deleted        the document stays, no longer kept in step, unless the person says to
                                delete it there too (the API cannot bring a deleted document back)
    the document was deleted    the page is held: nothing is deleted here on RSpace's say-so

What a real server taught: a list of documents carries no fields; RSpace writes a text out again
in its own way on every save, so only normalised content is compared, and what a document is
after a write is taken from RSpace's answer, never from what was sent; times are compared to the
second, beside the document's version; a deleted document is gone from every list and answers
404, so deletions (and restorations) are read from /activity; and a write that names two or more
new files (<fileId=N>) can fail on a server just started, a failed create leaving an empty
document behind, so a document is made without files and each new file is added by a write of
its own (see _Round._write).

Nothing is here twice. A lab moving from eLabJournal to RSpace has much in RSpace that is in
Trellis already (a page written here, a protocol imported from eLab), so a document without a
page is first looked for here, among the person's own pages that have no document yet:

    it names its page (the line "Trellis page: ..." with the page's address), or its title and
    its words are the same as one page's       tied to that page: no copy is made, nothing changes
    its title is that of a page (or of a library protocol the person can edit), its words differ,
    or several pages or documents fit          held (rspace_held): neither brought in nor tied
                                               until the person says, in RSpace sync...
    its title is that of a page written here that has its document already (sent there earlier;
    the same note then came into RSpace another way, from eLab say): the same words, it is left in
    RSpace only; other words, held, to say "the same" (left in RSpace only) or "different"
    the person says it is that page            tied; where the two read differently that is a
                                               conflict, decided as any other, nothing written over
    the person says it is something else       a page is made, as for any other document

Titles are compared folded (capitals and spacing aside), words as _lines gives them (formatting
aside). Tying comes before bringing in within a round, and a page a held document may be is not
sent to RSpace as a new document meanwhile. A deleted page, or a deleted document, is never one
of the two. The protocol library is not kept in step, so a document that is a protocol there is
only ever left out, never tied (see decide_held).

A page holds things RSpace cannot (active tables, steps ticked by someone, protocols, links to
plasmids and stocks, numbered photos), and a document things a page cannot (forms of several
fields, sketches, chemistry, equations). Such a page or document is written out to the other
side, but a change made to it on the other side is never taken over on its own: it is a
conflict for the person to decide (see trellis_only and _from_rspace).
"""

import bisect
import difflib
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import escape
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from app import attachments, content as content_mod, export_pdf, exporting, importing, notes, people, richtext, sheet
from app.db import connect
from app.people import Person

log = logging.getLogger(__name__)

KIND = 'notebook'                 # this tool's kind in rspace_settings.kinds, and its key in options
TIMEOUT = 60
# Raised when the way a page is written out for RSpace changes, so every page is sent again.
RENDER = 1
ROOT_OUT = 'Trellis'              # the folder in RSpace that holds the notebook's pages
ROOT_IN = 'RSpace'                # the page of the notebook that holds RSpace's documents
PAGE_SIZE = 100                   # the most RSpace gives at a time
MAX_PAGES = 200
MAX_OUT = 40                      # new documents made in one round; the rest wait for the next
MAX_IN = 40                       # new pages made in one round
NUDGE_DELAY = 20                  # seconds after a save before its page is sent, so typing is not sent letter by letter
MIN_GAP = 3.0                     # seconds between requests: RSpace allows a key 15 in 15 seconds, and Lab Stocks
                                  # and the Seed Bank may be using the same person's key (4 and 5 of them)
WINDOW = (5, 15.0)                # which comes to five requests in fifteen seconds: no more than that, even
                                  # when what a person is waiting for goes ahead of a round
ACTIVE = ('ok', 'waiting', 'failed', 'conflict')
LOOPBACK = ('localhost', '127.0.0.1', '::1')
# Pages that are written on. Years and months only hold days; they become folders.
PAGE_TYPES = ('day', 'page', 'todo', 'meeting', 'folder')
FIXED_TITLES = ('year', 'month', 'day', 'todo', 'meeting', 'task')


class RSpaceError(ValueError):
    """Something RSpace answered, or did not."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class AuthError(RSpaceError):
    """The key is refused: the person has to connect again."""


class Gone(RSpaceError):
    """Not there (any more), or not this account's to see."""


class Busy(RSpaceError):
    """RSpace asked for fewer requests: the round stops and is taken up later."""

    def __init__(self, message: str, wait: float = 60):
        super().__init__(message, 429)
        self.wait = wait


# --- the connection --------------------------------------------------------------------

def _stocks_db() -> str:
    return os.environ.get('STOCKS_DATABASE_PATH', '/stocks/stocks.db')


def interval() -> int:
    try:
        return max(30, int(os.environ.get('RSPACE_INTERVAL', '120')))
    except ValueError:
        return 120


def _allowance(name: str, default: int) -> int:
    try:
        return max(10, int(os.environ.get(name, default)))
    except ValueError:
        return default


def hourly() -> int:
    """The requests an hour the notebook makes with one person's key (RSPACE_HOURLY), of the 1,000 RSpace allows it."""
    return _allowance('RSPACE_HOURLY', 350)


def daily() -> int:
    """And a day (RSPACE_DAILY), of the 5,000 RSpace allows."""
    return _allowance('RSPACE_DAILY', 1600)


def _hosts() -> List[str]:
    return [h.strip().lower().lstrip('.').strip('[]') for h in os.environ.get('RSPACE_HOSTS', 'researchspace.com').split(',')
            if h.strip()]


def allowed(url: str) -> bool:
    """
    An address a key may be sent to: https, on a host (or a subdomain of one) in RSPACE_HOSTS. Plain
    http only to this machine itself (localhost, 127.0.0.1, ::1), and only when RSPACE_HOSTS names
    that very host: off unless an administrator turns it on, to test against an RSpace of their own.
    """
    try:
        parts = urllib.parse.urlparse(url or '')
        host = (parts.hostname or '').lower()
        parts.port                          # a port that is not a number is no address
    except ValueError:
        return False
    if not host or parts.username or parts.password:
        return False
    if parts.scheme == 'http':
        return host in LOOPBACK and host in _hosts()
    if parts.scheme != 'https':
        return False
    return any(host == h or host.endswith('.' + h) for h in _hosts())


def options(raw: Any) -> dict:
    """What a person chose to sync, as kept under ``options.notebook``, with anything else left out."""
    raw = raw if isinstance(raw, dict) else {}
    out = raw.get('out') if raw.get('out') in ('all', 'pages', 'none') else 'all'
    into = raw.get('in') if raw.get('in') in ('all', 'folders', 'none') else 'all'
    pages = [p for p in (raw.get('out_pages') or []) if isinstance(p, str) and re.fullmatch(r'[0-9a-f]{1,80}', p)]
    folders = []
    for f in raw.get('in_folders') or []:
        try:
            folders.append(int(f))
        except (TypeError, ValueError):
            pass
    return {'out': out, 'out_pages': pages[:500], 'in': into, 'in_folders': folders[:500],
            'paused': bool(raw.get('paused'))}


def _rows(sql: str, args=()) -> List[tuple]:
    """Lab Stocks' connections, read only. No file, or no table yet: nobody is connected."""
    path = _stocks_db()
    if not os.path.exists(path):
        return []
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def _loads(text: Any, default):
    try:
        found = json.loads(text or '')
    except (TypeError, ValueError):
        return default
    return found if isinstance(found, type(default)) else default


def connection(username: str) -> dict:
    """
    This person's own RSpace connection, for their notebook: {connected, reason, url, api_key,
    options}. reason: 'none' (they have not connected), 'off' (connected, but not for the
    notebook), 'host' (the address is not one this suite may send a key to).
    """
    rows = _rows('SELECT url, api_key, kinds, options FROM rspace_settings WHERE lab = ? COLLATE NOCASE',
                 (f'user:{username}',))
    if not rows or not rows[0][0] or not rows[0][1]:
        return {'connected': False, 'reason': 'none'}
    url, key, kinds, opts = rows[0]
    url = str(url).rstrip('/')
    if KIND not in _loads(kinds, []):
        return {'connected': False, 'reason': 'off', 'url': url}
    if not allowed(url):
        return {'connected': False, 'reason': 'host', 'url': url}
    return {'connected': True, 'reason': '', 'url': url, 'api_key': str(key),
            'options': options(_loads(opts, {}).get(KIND))}


def connected_users() -> List[str]:
    """Everyone whose own connection syncs their notebook."""
    found = []
    for lab, kinds in _rows("SELECT lab, kinds FROM rspace_settings WHERE lab LIKE 'user:%'"):
        if KIND in _loads(kinds, []):
            found.append(str(lab)[5:])
    return found


# --- talking to RSpace -----------------------------------------------------------------

class _SameHost(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to the same host, as safely as before: the key goes nowhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlparse(req.full_url), urllib.parse.urlparse(newurl)
        if (not allowed(newurl) or new.scheme != old.scheme
                or (new.hostname or '').lower() != (old.hostname or '').lower()):
            raise urllib.error.HTTPError(req.full_url, code, 'RSpace redirected to another address', headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _send(method: str, url: str, headers: Dict[str, str], body: Optional[bytes] = None,
          timeout: int = TIMEOUT) -> Tuple[int, Dict[str, str], bytes]:
    """One request: (status, headers, body). The tests put a pretend RSpace here."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(_SameHost)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as exc:
        try:
            data = exc.read()
        except Exception:           # noqa: BLE001 - an error without a body is still that error
            data = b''
        return exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}, data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        why = re.sub(r'^\[Errno -?\d+\]\s*', '', str(getattr(exc, 'reason', exc))).strip() or 'no answer'
        raise RSpaceError(f'RSpace could not be reached ({why[:200]}). It is tried again on the next round.')


def _told(said: dict) -> str:
    """What RSpace's JSON of an error says, as words: each of its ``errors``, else its ``message``."""
    errors = said.get('errors') if isinstance(said.get('errors'), list) else []
    texts = [' '.join(str(e).split()) for e in errors if isinstance(e, (str, int, float)) and str(e).strip()]
    return '; '.join(texts) or ' '.join(str(said.get('message') or '').split())


def _refusal(status: int, data: bytes) -> str:
    """
    What RSpace answered to a request it did not carry out, as a plain sentence. Its answer is JSON
    ({"status": "BAD_REQUEST", "httpCode": 400, ..., "message": "...", "errors": ["..."]}), which is
    never shown as it is; an answer that is not JSON is not shown at all.
    """
    detail = _told(_loads(data.decode('utf-8', 'replace'), {}))[:400].rstrip('.')
    if status == 404:
        return 'RSpace no longer has this' + (f': {detail}.' if detail else '.')
    if status >= 500:
        return f'RSpace ran into a problem of its own ({status})' + (f': {detail}.' if detail else '.')
    return (f'RSpace did not accept this: {detail}.' if detail else f'RSpace did not accept this (it answered {status}).')


_JSON = re.compile(r'\{.*\}', re.S)


def plain(text: Any) -> Optional[str]:
    """An error as a page shows it: any JSON of RSpace's left in it (by an older version, say) put into words."""
    if not text:
        return None
    text = str(text)
    found = _JSON.search(text)
    said = _loads(found.group(0), {}) if found else {}
    if not said or not {'errors', 'message', 'httpCode', 'status'} & set(said):
        return text
    return (text[:found.start()] + (_told(said) or 'it gave no reason') + text[found.end():]).strip()


# When each key's requests of the last day were made, to stay inside what RSpace allows a key.
_spent: Dict[str, List[float]] = {}
_spent_guard = threading.Lock()


class Client:
    """RSpace's API for one key. Every request passes its throttle, whoever makes it."""

    def __init__(self, url: str, key: str, quick: bool = False):
        if not allowed(url):
            raise RSpaceError('This RSpace address is not one this suite may connect to')
        self.url, self.key = url.rstrip('/'), key
        self.quick = quick          # someone is waiting for the answer: it does not queue behind a round
        self.who = hashlib.sha256(f'{self.url} {key}'.encode()).hexdigest()
        self.pause = 0.0            # what RSpace last asked to wait between requests, in seconds

    def _throttle(self) -> None:
        """
        Wait out the gap between requests; stop (Busy) when the hour's or the day's allowance is used.
        A quick request (someone is waiting) goes at once while fewer than five were made, or are due,
        in the last fifteen seconds; the round's next one then waits until that is so again. Past
        that it waits its turn like any other.
        """
        with _spent_guard:
            now = time.time()
            used = _spent[self.who] = sorted(t for t in _spent.get(self.who, []) if t > now - 86400)
            hour = [t for t in used if t > now - 3600]
            if len(hour) >= hourly():
                raise Busy('RSpace allows a limited number of requests an hour, and this hour\'s are used: '
                           'the sync goes on from where it is when the hour is over.', hour[0] + 3600 - now + 1)
            if len(used) >= daily():
                raise Busy('RSpace allows a limited number of requests a day, and today\'s are used: '
                           'the sync goes on from where it is tomorrow.', used[0] + 86400 - now + 1)
            recent = [t for t in used if t > now - WINDOW[1]]
            if self.quick and len(recent) < WINDOW[0]:
                bisect.insort(used, now)
                return
            gap = (used[-1] + max(MIN_GAP, self.pause) - now) if used else 0
            if len(recent) >= WINDOW[0]:
                gap = max(gap, recent[-WINDOW[0]] + WINDOW[1] - now)
            used.append(now + max(0.0, gap))
        if gap > 0:
            time.sleep(gap)

    def _call(self, method: str, path: str, params: Optional[dict] = None, body: Optional[bytes] = None,
              kind: Optional[str] = None, accept: str = 'application/json') -> bytes:
        url = f'{self.url}/api/v1{path}'
        if params:
            url += '?' + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        headers = {'apiKey': self.key, 'Accept': accept, 'User-Agent': 'TrellisTools-LabNotebook'}
        if kind:
            headers['Content-Type'] = kind
        for attempt in (1, 2):
            self._throttle()
            status, answered, data = _send(method, url, headers, body)
            try:
                self.pause = min(5.0, max(0.0, float(answered.get('x-rate-limit-minwaitintervalmillis') or 0) / 1000))
            except ValueError:
                self.pause = 0.0
            if status != 429:
                break
            try:        # RSpace sends no Retry-After: how long to wait is in X-Rate-Limit-WaitTimeMillis
                wait = (float(answered.get('x-rate-limit-waittimemillis') or 0) / 1000
                        or float(answered.get('retry-after') or 0) or self.pause or 1.0)
            except ValueError:
                wait = 1.0
            if attempt == 2 or wait > 5:
                raise Busy('RSpace asked for fewer requests; the sync goes on later', max(wait, 60))
            time.sleep(wait)
        if 300 <= status < 400:
            raise RSpaceError('RSpace sent the request on to another address, where your key is not sent')
        if status in (401, 403):
            raise AuthError('RSpace refused your API key. Connect to RSpace again (RSpace sync…) with a new key.', status)
        if status >= 400:
            message = _refusal(status, data)
            if status == 404:
                raise Gone(message, status)
            if status == 409:
                raise RSpaceError('The document is open for editing in RSpace; it is tried again later', status)
            raise RSpaceError(message[:500], status)
        return data

    def _json(self, data: bytes) -> Any:
        if not data.strip():
            return {}
        try:
            return json.loads(data)
        except ValueError:
            raise RSpaceError('RSpace sent something that is not JSON')

    def get(self, path: str, params: Optional[dict] = None) -> Any:
        return self._json(self._call('GET', path, params))

    def post(self, path: str, body: dict) -> Any:
        return self._json(self._call('POST', path, body=json.dumps(body).encode(), kind='application/json'))

    def put(self, path: str, body: dict) -> Any:
        return self._json(self._call('PUT', path, body=json.dumps(body).encode(), kind='application/json'))

    def delete(self, path: str) -> None:
        self._call('DELETE', path)

    def upload(self, filename: str, mime: str, data: bytes) -> dict:
        """A file into the Gallery (its Api Inbox folder): POST /files, as a form with a `file` part."""
        edge = secrets.token_hex(16)
        name = re.sub(r'["\r\n\\]', '_', filename) or 'file'
        body = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                f'Content-Type: {mime or "application/octet-stream"}\r\n\r\n').encode() + data + f'\r\n--{edge}--\r\n'.encode()
        return self._json(self._call('POST', '/files', body=body, kind=f'multipart/form-data; boundary={edge}'))

    def file(self, file_id: int) -> bytes:
        return self._call('GET', f'/files/{int(file_id)}/file', accept='application/octet-stream')


# --- what is kept about each pair ------------------------------------------------------

def _now() -> str:
    return content_mod.now()


def _link(conn, note_id: str, username: str, kind: str = 'document'):
    return conn.execute('SELECT * FROM rspace_links WHERE note_id = ? AND username = ? AND kind = ?',
                        (note_id, username, kind)).fetchone()


def _set(conn, link, **fields) -> None:
    if not fields:
        return
    names = ', '.join(f'{k} = ?' for k in fields)
    conn.execute(f'UPDATE rspace_links SET {names} WHERE note_id = ? AND username = ? AND kind = ?',
                 (*fields.values(), link['note_id'], link['username'], link['kind']))


def _put_link(conn, note_id: str, username: str, kind: str, **fields) -> None:
    """Make, or change, the tie between a note and its document (or folder) in RSpace."""
    if _link(conn, note_id, username, kind) is None:
        conn.execute('INSERT INTO rspace_links (note_id, username, kind, rspace_url, origin) VALUES (?, ?, ?, ?, ?)',
                     (note_id, username, kind, fields.get('rspace_url', ''), fields.get('origin', 'trellis')))
    _set(conn, {'note_id': note_id, 'username': username, 'kind': kind}, **fields)


def _attachment_ids(conn, note_id: str) -> List[str]:
    return [r[0] for r in conn.execute('SELECT id FROM attachments WHERE note_id = ? AND deleted_at IS NULL ORDER BY id',
                                       (note_id,))]


def here_print(title: str, body: str, files: List[str]) -> str:
    """What a page is, to tell whether it changed: its title, its content as stored, and its files."""
    return hashlib.sha256(json.dumps([RENDER, title, body, sorted(files)]).encode()).hexdigest()


# --- a page, written out for RSpace ---------------------------------------------------------

_AT_LINK = re.compile(r'data-(note|plasmid|seed|stock|track|task)="')
NOTICE = 'Trellis page:'


def trellis_only(blocks: List[dict]) -> List[str]:
    """
    What a page holds that RSpace cannot: the reasons a change made to its document in RSpace is not
    taken over on its own. None: the page is plain (text, headings, lists, plain tables, pictures,
    files) and goes both ways.
    """
    found: List[str] = []

    def add(reason: str):
        if reason not in found:
            found.append(reason)
    for block in blocks or []:
        kind = block.get('type')
        if kind == 'text':
            if block.get('by'):
                add('minutes kept per person')
            if _AT_LINK.search(block.get('html') or ''):
                add('links to pages, plasmids, stocks or seeds')
        elif kind == 'table':
            columns = block.get('columns') or []
            cells = [c for row in block.get('rows') or [] for c in row.get('cells') or []]
            if (block.get('scale') or block.get('charts') or any(c.get('kind') != 'text' or c.get('unit') for c in columns)
                    or any(not isinstance(c, str) or content_mod.strip_tags(c).lstrip().startswith('=') for c in cells
                           if c is not None)):
                add('active tables (formulas, scaling, ticks or charts)')
            elif any(content_mod.CELL_LINK.search(c) for c in cells if isinstance(c, str)):
                add('links to pages, plasmids, stocks or seeds')
        elif kind == 'steps':
            add('steps to tick off')
        elif kind == 'tasks':
            add('a to-do list')
        elif kind == 'section':
            add('protocols or other boxes put on the page')
        elif kind == 'gel':
            add('photos with numbered wells or spots')
        else:
            add('boxes RSpace does not have')
    return found


class _Page(export_pdf._Builder):
    """
    A page's blocks as the plain HTML RSpace keeps, written the way the PDF export writes them: tables
    with their worked-out numbers, ticks with who made them and when, links to the records they name.
    A photo or file is named as RSpace wants it, <fileId=N>, once ``upload`` has put it in the Gallery.
    """

    def __init__(self, ctx, upload: Callable[[str, str, str, bytes], Optional[int]]):
        super().__init__(ctx)
        self.upload = upload

    def _gallery(self, att_id: str) -> str:
        f = self._file(att_id) if att_id else None
        if not f:
            return '[a file that is no longer available]'
        self.mentioned.add(att_id)
        file_id = self.upload(att_id, f['filename'], f['mime'], f['data'])
        return f'<fileId={int(file_id)}>' if file_id else f'[{escape(f["filename"])}: could not be sent to RSpace]'

    def image(self, att_id: str, alt: str = '') -> str:
        return self._gallery(att_id)

    def shown(self, att_id: str) -> str:
        return self._gallery(att_id)

    def _href(self, attrs: dict) -> Optional[str]:
        ctx = self.ctx
        href = (ctx.note_link(attrs['data-note']) if attrs.get('data-note') else
                ctx.plasmid_link(attrs['data-plasmid']) if attrs.get('data-plasmid') else
                ctx.seed_link(attrs['data-seed']) if attrs.get('data-seed') else
                ctx.stock_link(attrs['data-stock']) if attrs.get('data-stock') else
                ctx.track_link(attrs['data-track']) if attrs.get('data-track') else
                attrs.get('href'))
        # Without the notebook's own address (not known until its owner has opened it), a link back
        # would point into RSpace: the words stay, without a link.
        return href if (href or '').startswith(('http://', 'https://', 'mailto:')) else None

    def text(self, block: dict) -> str:
        tree = richtext.parse(block.get('html') or '')
        for node in list(tree.walk()):
            if node.tag == 'video':
                # A video playing in the page (an add-on's preview, say): RSpace is sent it as a file in
                # its Gallery, shown in the document as RSpace shows such a file.
                node.tag, node.attrs = 'a', {'data-attachment': node.attrs.get('data-attachment') or ''}
            if node.tag == 'img':
                att = node.attrs.get('data-attachment')
                node.tag, node.attrs = 'span', {}
                node.children = [export_pdf._Raw(self._gallery(att) if att else '')]
            elif node.tag == 'a':
                if node.attrs.get('data-attachment'):
                    node.tag, node.children = 'span', [export_pdf._Raw(self._gallery(node.attrs['data-attachment']))]
                    node.attrs = {}
                    continue
                href = self._href(node.attrs)
                node.attrs = {'href': href} if href else {}
            else:
                node.attrs = {}
        out = export_pdf._html(tree)
        if block.get('by'):          # someone's minutes of a point of a meeting
            out = f'<p><strong>{escape(self.ctx.who(block["by"]))}</strong></p>' + out
        return out

    def table(self, block: dict) -> str:
        columns, rows = block.get('columns') or [], block.get('rows') or []
        computed = sheet.compute(block)
        head = ''.join(
            f'<th>{content_mod.cell_markup(col.get("name"))}'
            + (f' ({escape(col["unit"])})' if col.get('unit') else '')
            + (f'<br><em>{escape(col["formula"])}</em>' if col.get('kind') == 'formula' and col.get('formula') else '')
            + '</th>' for col in columns)
        body = []
        for r, row in enumerate(rows):
            given = row.get('cells') or []
            cells = []
            for c, col in enumerate(columns):
                raw = given[c] if c < len(given) else None
                if col.get('kind') == 'check':
                    tick = (f' {escape(self.ctx.who(raw["by"]))} · {escape(self.ctx.when(raw.get("at")))}'
                            if isinstance(raw, dict) and raw.get('by') else '')
                    cells.append(f'<td>{"☑" + tick if raw else "☐"}</td>')
                elif col.get('kind') == 'text' and not content_mod.strip_tags(raw).lstrip().startswith('='):
                    cells.append(f'<td>{content_mod.cell_markup(raw)}</td>')
                else:
                    cells.append(f'<td>{escape(str(content_mod.cell_text(computed[r][c]["display"]) or ""))}</td>')
            body.append('<tr>' + ''.join(cells) + '</tr>')
        title = f'<p><strong>{escape(block["title"])}</strong></p>' if block.get('title') else ''
        scale = block.get('scale')
        scale_line = (f'<p>{escape(scale.get("label") or "Reactions")}: '
                      f'{escape(sheet.show(sheet._number(scale.get("value"), 0)))}</p>' if scale else '')
        charts = ('<p><em>This table has a chart on its Trellis page, which RSpace does not show.</em></p>'
                  if block.get('charts') else '')
        return (f'{title}{scale_line}<table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'
                f'{charts}')

    def gel(self, block: dict) -> str:
        lanes = content_mod.numbered(block)
        image = self._numbered(block, lanes)
        gel = block.get('order') != 'clicks'
        rows = ''.join(f'<tr><td>{n}</td><td>{escape(lane.get("label") or "")}</td><td>{escape(lane.get("note") or "")}</td></tr>'
                       for n, lane in enumerate(lanes, 1))
        table = (f'<table><thead><tr><th>{"Lane" if gel else "No."}</th><th>{"Sample" if gel else "Label"}</th>'
                 f'<th>Notes</th></tr></thead><tbody>{rows}</tbody></table>' if lanes else '')
        title = f'<p><strong>{escape(block["title"])}</strong></p>' if block.get('title') else ''
        return f'{title}<p>{image}</p>{table}'

    def _numbered(self, block: dict, lanes: list) -> str:
        """The photo with its numbers drawn on, a picture of its own in the Gallery, sent again only when the photo or its numbers change."""
        att = block.get('attachment') or ''
        f = self._file(att) if att else None
        picture = (exporting.gel_picture(f['data'], lanes, ordered=True)
                   if f and f['mime'] in exporting.IMAGE_TYPES else None)
        if not picture:
            return '[photo not available]'
        self.mentioned.add(att)
        key = f'gel:{block.get("id")}:{hashlib.sha256(picture).hexdigest()[:16]}'
        file_id = self.upload(key, f'{(block.get("title") or "photo").strip()[:80]} (numbered).png', 'image/png', picture)
        return f'<fileId={int(file_id)}>' if file_id else '[photo not available]'

    def section(self, block: dict) -> str:
        src = block.get('source') or {}
        origin = (f'Protocol{f", version {src["version"]}" if src.get("version") else ""}'
                  if src.get('kind') == 'protocol' else 'From the MoClo Library Tool' if src.get('kind') == 'moclo-reaction'
                  else content_mod.section_origin(src))
        link = self._href({'data-note': src['id']}) if src.get('kind') == 'protocol' and src.get('id') else None
        origin = f'<a href="{escape(link)}">{escape(origin)}</a>' if link else escape(origin)
        inner = ''.join(self.block(b) for b in block.get('blocks') or [])
        return (f'<h2>{escape(block.get("title") or "")}</h2>' + (f'<p><em>{origin}</em></p>' if origin else '')
                + f'{inner}<hr>')


class _Read(_Page):
    """A page written out only to be read here, beside a document: nothing is drawn, and nothing sent to the Gallery."""

    def __init__(self, ctx):
        super().__init__(ctx, lambda *given: None)

    def _gallery(self, att_id: str) -> str:
        f = self._file(att_id) if att_id else None
        if not f:
            return ''
        self.mentioned.add(att_id)
        return '<img>' if f['mime'] in exporting.IMAGE_TYPES else escape(f['filename'])

    def _numbered(self, block: dict, lanes: list) -> str:
        if block.get('attachment'):
            self.mentioned.add(block['attachment'])
        return '<img>'


# --- a document, read for the notebook -----------------------------------------------------

def _classes(node) -> Set[str]:
    return set((node.attrs.get('class') or '').split())


def _file_id(node) -> Optional[int]:
    """The Gallery file a picture or a link in a document's text stands for, as RSpace writes them."""
    a = node.attrs
    if node.tag == 'img':
        m = re.fullmatch(r'\d+-(\d+)', a.get('id') or '')
        if m and 'imageDropped' in _classes(node) and a.get('data-type') != 'annotation':
            return int(m.group(1))
        m = re.search(r'/thumbnail/data\?(?:.*&)?sourceType=IMAGE&(?:.*&)?sourceId=(\d+)', (a.get('src') or '').replace('&amp;', '&'))
        return int(m.group(1)) if m else None
    m = re.fullmatch(r'attachOnText_(\d+)', a.get('id') or '') or re.search(r'/Streamfile/(\d+)', a.get('href') or '')
    return int(m.group(1)) if m else None


def _is_notice(node) -> bool:
    """The line a page's document carries about where it comes from: never part of the page."""
    return not isinstance(node, str) and node.tag == 'p' and node.text().strip().startswith(NOTICE)


def _from_rspace(html: str, url: str, global_id: str) -> Tuple[str, List[str], Set[int]]:
    """
    A text field of a document as HTML the importer can read: its Gallery pictures and files named
    ``rspacefile/<id>``, to be fetched and attached. Also what in it only RSpace can hold (a sketch,
    a chemical structure, an equation...), each left as a line that links to the document there, and
    the ids of the Gallery files it shows.
    """
    only: List[str] = []
    files: Set[int] = set()
    there = f'{url}/globalId/{global_id}'

    def mark(what: str, plural: str):
        if plural not in only:
            only.append(plural)
        node = richtext.Node('a', {'href': there})
        node.children = [f'[{what}, in RSpace]']
        return [node]

    def conv(node):
        if isinstance(node, str):
            return [node]
        if _is_notice(node):
            return []
        cls, a = _classes(node), node.attrs
        src = a.get('src') or ''
        if node.tag == 'img':
            if cls & {'attachmentIcon', 'attachmentInfoIcon'}:
                return []
            if 'commentIcon' in cls:
                return mark('a comment', 'comments')
            if cls & {'videoDropped', 'audioDropped'}:
                if 'audio or video' not in only:
                    only.append('audio or video')
                return []
            if 'sketch' in cls or '/image/getImageSketch/' in src:
                return mark('a sketch', 'sketches')
            if 'chem' in cls or 'sourceType=CHEM' in src:
                return mark('a chemical structure', 'chemical structures')
            if a.get('data-type') == 'annotation' or '/image/getAnnotation/' in src:
                return mark('an annotated image', 'annotated images')
            file_id = _file_id(node)
            if file_id:
                files.add(file_id)
                return [richtext.Node('img', {'src': f'rspacefile/{file_id}', 'alt': ''})]
            return [node]
        if node.tag == 'a':
            file_id = _file_id(node)
            if file_id and 'data-externalfilestore' not in a:
                files.add(file_id)
                link = richtext.Node('a', {'href': f'rspacefile/{file_id}'})
                link.children = [node.text().strip() or f'file {file_id}']
                return [link]
            if 'linkedRecord' in cls or 'data-externalfilestore' in a or 'nfs_file' in cls:
                if 'links to other RSpace documents and files' not in only:
                    only.append('links to other RSpace documents and files')
                target = f'{url}/globalId/{a["data-globalid"]}' if a.get('data-globalid') else there
                link = richtext.Node('a', {'href': target})
                link.children = [node.text().strip() or 'a document in RSpace']
                return [link]
            if (a.get('href') or '').startswith('/'):
                a['href'] = url + a['href']
        if node.tag == 'div' and 'rsEquation' in cls:
            mark('an equation', 'equations')
            return [f'[equation: {a.get("data-equation") or "in RSpace"}]']
        if node.tag == 'div' and 'rsCalcTableDiv' in cls and 'calculation tables' not in only:
            only.append('calculation tables')
        if node.tag in ('iframe', 'object', 'video', 'audio', 'embed'):
            return mark('embedded content', 'embedded content')
        node.children = [x for c in node.children for x in conv(c)]
        return [node]

    tree = richtext.parse(html or '')
    tree.children = [x for c in tree.children for x in conv(c)]
    return richtext.to_html(tree), only, files


def doc_html(doc: dict, url: str) -> Tuple[str, List[str], Set[int], Dict[int, dict]]:
    """
    A whole document as HTML for the importer: (html, what only RSpace holds, Gallery file ids,
    what RSpace says of each file). A form of several fields becomes a heading for each field with
    what is in it; that, too, is something a page cannot be written back into.
    """
    fields = [f for f in doc.get('fields') or [] if isinstance(f, dict)]
    form = len(fields) != 1 or (fields[0].get('type') or 'text').lower() != 'text'
    only: List[str] = ['a form with several fields'] if form else []
    files: Set[int] = set()
    meta: Dict[int, dict] = {}
    parts = []
    for f in fields:
        if form:
            parts.append(f'<h2>{escape(str(f.get("name") or "Field"))}</h2>')
        if (f.get('type') or 'text').lower() == 'text':
            html, more, used = _from_rspace(str(f.get('content') or ''), url, str(doc.get('globalId') or ''))
            parts.append(html)
            only.extend(m for m in more if m not in only)
            files |= used
        elif str(f.get('content') or '').strip():
            parts.append(f'<p>{escape(str(f.get("content")))}</p>')
        for item in f.get('files') or []:
            if isinstance(item, dict) and item.get('id') is not None:
                meta[int(item['id'])] = item
    return ''.join(parts), only, files, meta


_MARKS = {'strong': 'b', 'em': 'i', 'th': 'td', 'h4': 'h3', 'h5': 'h3', 'h6': 'h3', 'strike': 's', 'del': 's'}
_KEPT = {'h1', 'h2', 'h3', 'ul', 'ol', 'li', 'table', 'tr', 'td', 'b', 'i', 'u', 's', 'sub', 'sup', 'pre', 'code',
         'blockquote', 'hr'}


def _tokens(html: str) -> List[str]:
    """
    A text as what it says and how it is built, without how it happens to be written: its words, its
    headings, lists, tables and letter formatting, its pictures, files and links. Classes, styles,
    empty paragraphs and spacing are left out, so RSpace writing a text out again in its own way,
    or the notebook doing so, is not a change.
    """
    out: List[str] = []

    def walk(node):
        if isinstance(node, str):
            words = ' '.join(node.replace('\xa0', ' ').split())
            if words:
                if out and not out[-1].startswith('<'):
                    out[-1] += ' ' + words
                else:
                    out.append(words)
            return
        if _is_notice(node):
            return
        tag, cls = _MARKS.get(node.tag, node.tag), _classes(node)
        if node.tag == 'img':
            if cls & {'attachmentIcon', 'attachmentInfoIcon'}:
                return
            file_id = _file_id(node)
            out.append(f'<img {file_id or node.attrs.get("id") or node.attrs.get("src") or ""}>')
            return
        if node.tag == 'a':
            file_id = _file_id(node)
            href = node.attrs.get('href') or ''
            out.append(f'<file {file_id}>' if file_id else f'<a {node.attrs.get("data-globalid") or href}>')
            if file_id:
                return
        elif tag in _KEPT:
            out.append(f'<{tag}>')
        for c in node.children:
            walk(c)
        if node.tag == 'a' or (tag in _KEPT and tag != 'hr'):
            out.append('</>')

    walk(richtext.parse(html or ''))
    return out


def fold(title: Any) -> str:
    """A title as it is compared: capitals and spacing aside."""
    return ' '.join(str(title or '').split()).casefold()


_BREAKS = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'ul', 'ol', 'tr', 'table', 'thead', 'tbody', 'blockquote',
           'pre', 'hr', 'br', 'figure', 'figcaption', 'section'}


def _lines(html: str) -> List[str]:
    """
    A text as it reads, line by line: each paragraph, heading, list item and row of a table (its cells
    with a bar between them) one line of plain words, a picture the word [picture]. How it is
    formatted, and the line about where a page comes from, are left out: two texts that read the same
    give the same lines, whichever side wrote them out.
    """
    lines: List[str] = []
    current: List[str] = []

    def end():
        text = ' '.join(''.join(current).replace('\xa0', ' ').split())
        current.clear()
        if text:
            lines.append(text)

    def walk(node):
        if isinstance(node, str):
            current.append(node)
            return
        if _is_notice(node):
            return
        if node.tag == 'img':
            if not _classes(node) & {'attachmentIcon', 'attachmentInfoIcon'}:
                current.append(' [picture] ')
            return
        if node.tag in ('script', 'style'):
            return
        if node.tag in _BREAKS:
            end()
        elif node.tag in ('td', 'th') and current:
            current.append(' | ')
        for c in node.children:
            walk(c)
        if node.tag in _BREAKS:
            end()

    walk(richtext.parse(html or ''))
    end()
    return lines


def _reads(html: str) -> str:
    """What a text says, to tell whether two say the same."""
    return ' '.join(_lines(html))


_NOTE_ADDRESS = re.compile(r'#note=([0-9a-f]{8,80})\b')


def _named_page(doc: dict) -> Optional[str]:
    """The page a document says it is of: the id in the address of its line "Trellis page: ...", if it carries one."""
    for f in doc.get('fields') or []:
        if not isinstance(f, dict) or NOTICE not in str(f.get('content') or ''):
            continue
        for node in richtext.parse(str(f.get('content') or '')).walk():
            if _is_notice(node):
                for a in node.walk():
                    found = _NOTE_ADDRESS.search(a.attrs.get('href') or '') if a.tag == 'a' else None
                    if found:
                        return found.group(1)
    return None


def _stamp(doc: dict) -> str:
    """
    When a document last changed, as far as that can be compared between two answers: to the second
    (RSpace gives some times back without their fraction later on), and its version, which every
    write raises.
    """
    return f'{str(doc.get("lastModified") or "")[:19]} v{doc.get("version") or ""}'


_MARKER = re.compile(r'<fileId=(\d+)>')
_ATTACHED = re.compile(r'<div class="attachmentDiv.*?attachOnText_(\d+).*?</div>\s*</div>', re.S)
_PICTURE = re.compile(r'<img\b[^>]*>', re.I)


def _embedded(html: str) -> Dict[int, str]:
    """RSpace's own markup of each Gallery file a text shows, by file id: sent back as it is, the file stays shown."""
    found: Dict[int, str] = {}
    for m in _ATTACHED.finditer(html or ''):
        found.setdefault(int(m.group(1)), m.group(0))
    for m in _PICTURE.finditer(html or ''):
        named = re.search(r'\bid="\d+-(\d+)"', m.group(0))
        if named and re.search(r'\bclass="[^"]*\bimageDropped\b', m.group(0)):
            found.setdefault(int(named.group(1)), m.group(0))
    return found


def _text_of(doc: Optional[dict]) -> str:
    fields = (doc or {}).get('fields') or []
    return str(fields[0].get('content') or '') if fields and isinstance(fields[0], dict) else ''


def there_print(doc: dict) -> str:
    """What a document is, to tell whether it changed: its name and each field's normalised content."""
    fields = [[str(f.get('name') or ''), str(f.get('type') or ''),
               _tokens(str(f.get('content') or '')) if (f.get('type') or 'text').lower() == 'text' else str(f.get('content') or '')]
              for f in doc.get('fields') or [] if isinstance(f, dict)]
    return hashlib.sha256(json.dumps([str(doc.get('name') or ''), fields]).encode()).hexdigest()


# --- a round ----------------------------------------------------------------------------------

_locks: Dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()
# Documents looked at and left out (someone else's, or outside the folders chosen), by person:
# {document id: its lastModified then}, so the newest one is not looked up again every round.
_left_out: Dict[str, Dict[int, str]] = {}
# How far the round running now has got, by person, for the dialog to say while they wait.
_progress: Dict[str, dict] = {}


def _person(username: str) -> Person:
    entry = people.account(username)
    member = people.membership(username) or {}
    return Person(username=username, is_admin=bool(entry and entry['is_admin']), lab=member.get('lab'),
                  lab_role=member.get('role') or 'member', lab_id=member.get('lab_id'), labs=member.get('labs') or [])


def _state(conn, username: str) -> dict:
    row = conn.execute('SELECT * FROM rspace_state WHERE username = ?', (username,)).fetchone()
    return dict(row) if row else {'username': username}


def _save_state(conn, username: str, **fields) -> None:
    conn.execute('INSERT OR IGNORE INTO rspace_state (username) VALUES (?)', (username,))
    if fields:
        conn.execute(f'UPDATE rspace_state SET {", ".join(f"{k} = ?" for k in fields)} WHERE username = ?',
                     (*fields.values(), username))


class _Round:
    """One person's notebook and their RSpace, brought in step once."""

    def __init__(self, username: str, found: dict):
        self.username = username
        self.url = found['url']
        self.options = found['options']
        self.client = Client(found['url'], found['api_key'])
        self.person = _person(username)
        self.names = people.display_names()
        # linked: documents tied to pages that were here already; asked: documents held for the person to say.
        # same: documents that read as a page here that has its document already, left in RSpace only.
        self.report = {'sent': 0, 'made_there': 0, 'taken': 0, 'made_here': 0, 'linked': 0, 'asked': 0, 'same': 0,
                       'conflicts': 0, 'held': 0, 'failed': 0, 'deleted_there': 0}
        self.folders: Dict[int, dict] = {}        # RSpace folders asked about this round
        self.unseen: Set[str] = set()             # titles of documents not looked at yet: a page of that title waits
        self._library: Optional[Dict[str, List[str]]] = None
        self._read: Dict[str, str] = {}

    def _step(self, step: Optional[str] = None, **numbers) -> None:
        """Where the round is, for whoever is watching it (status)."""
        now = _progress.setdefault(self.username, {})
        if step:
            now['step'] = step
        now.update(numbers)
        now['report'] = self.report

    # --- the notebook, as it is now -----------------------------------------------------

    def _load(self) -> None:
        with connect() as conn:
            self.state = _state(conn, self.username)
            rows = conn.execute("SELECT id, title, type, content, deleted_at FROM notes WHERE owner = ? AND space = 'notebook'",
                                (self.username,)).fetchall()
            self.notes = {r['id']: r for r in rows if not r['deleted_at']}
            self.kids: Dict[str, List[str]] = {}
            self.parent: Dict[str, str] = {}
            for b in conn.execute(
                    "SELECT b.note_id, b.parent_id FROM branches b JOIN notes n ON n.id = b.note_id "
                    "WHERE n.owner = ? AND n.space = 'notebook' AND n.deleted_at IS NULL ORDER BY b.position, b.rowid",
                    (self.username,)):
                if b['parent_id'] in self.notes:
                    self.kids.setdefault(b['parent_id'], []).append(b['note_id'])
                    self.parent.setdefault(b['note_id'], b['parent_id'])     # its first place is where its document goes
            self.files: Dict[str, List[str]] = {}
            for a in conn.execute('SELECT a.note_id, a.id FROM attachments a JOIN notes n ON n.id = a.note_id '
                                  "WHERE n.owner = ? AND n.space = 'notebook' AND a.deleted_at IS NULL", (self.username,)):
                self.files.setdefault(a['note_id'], []).append(a['id'])
            self.generated = {r[0] for r in conn.execute(
                "SELECT a.note_id FROM attributes a WHERE a.type = 'label' AND a.name = ?", (notes.CHART_CODE,))}
            links = conn.execute('SELECT * FROM rspace_links WHERE username = ? AND rspace_url = ?',
                                 (self.username, self.url)).fetchall()
        self.root = next((i for i, r in self.notes.items() if r['type'] == 'notebook'), None)
        self.root_id = self.root
        self.docs = {l['note_id']: l for l in links if l['kind'] == 'document'}
        self.folder_links = {l['note_id']: l for l in links if l['kind'] == 'folder'}
        self.origin = self.state.get('origin') or ''
        self.tz = exporting._zone(self.state.get('tz') or '')
        prefix = os.environ.get('URL_PREFIX', '').strip('/')
        self.base = f'/{prefix}' if prefix else ''
        # The pages chosen to go out, in the order of the tree.
        starts = [self.root] if self.options['out'] == 'all' else (
            [p for p in self.options['out_pages'] if p in self.notes] if self.options['out'] == 'pages' else [])
        self.chosen: List[str] = []
        seen: Set[str] = set()
        todo = [s for s in starts if s]
        while todo:
            current = todo.pop(0)
            if current in seen:
                continue
            seen.add(current)
            self.chosen.append(current)
            todo.extend(self.kids.get(current, []))
        self.chosen_set = seen
        self._index()

    def _index(self) -> None:
        """
        The pages a document found in RSpace could be: the person's own, written on or not, that have
        no document (free), by their folded titles. Deleted pages are not among the notes at all.
        """
        self.free = {i for i, r in self.notes.items() if r['type'] in PAGE_TYPES and i not in self.folder_links
                     and i not in self.generated and not (i in self.docs and self.docs[i]['rspace_id'])}
        self.by_title: Dict[str, List[str]] = {}
        # And the pages written here that have a document already (sent there, or tied to one): a second
        # document of such a page's title may be the same note, come into RSpace another way (from eLab,
        # say). A page that itself came in from RSpace is not among them: two documents of one title
        # that are both RSpace's are two documents there, and so two pages here.
        self.sent_title: Dict[str, List[str]] = {}
        for i, r in self.notes.items():
            link = self.docs.get(i)
            if i in self.free:
                self.by_title.setdefault(fold(r['title']), []).append(i)
            elif (link is not None and link['rspace_id'] and (link['origin'] == 'trellis' or link['matched'])
                  and r['type'] in PAGE_TYPES and i not in self.folder_links and i not in self.generated):
                self.sent_title.setdefault(fold(r['title']), []).append(i)

    def _print(self, note_id: str) -> str:
        row = self.notes[note_id]
        return here_print(row['title'], row['content'], self.files.get(note_id, []))

    def _is_page(self, note_id: str) -> bool:
        """A note that gets a document: one that is written on, and has something on it."""
        row = self.notes[note_id]
        if row['type'] not in PAGE_TYPES or note_id in self.folder_links or note_id in self.generated:
            return False
        if self.files.get(note_id):
            return True
        blocks = _loads(row['content'], [])
        return any(b.get('type') != 'text' or '<img' in (b.get('html') or '')
                   or content_mod.strip_tags(b.get('html')).strip() for b in blocks)

    # --- running --------------------------------------------------------------------------

    def run(self) -> dict:
        self._load()
        me = self.client.get('/userDetails/whoami')
        theirs = str(me.get('username') or '')
        self.home = me.get('homeFolderId')
        self.theirs = theirs
        if self.state.get('rspace_url') and self.state.get('rspace_url') != self.url:
            self.state.update(seen_until=None, rspace_user=None, deletes_since=None)
        if self.state.get('rspace_user') and theirs and self.state['rspace_user'] != theirs:
            raise RSpaceError(f'This API key is of another RSpace account ({theirs}) than the one this notebook is kept in '
                              f'step with ({self.state["rspace_user"]}). Connect again with a key of {self.state["rspace_user"]}.')
        with connect() as conn:
            _save_state(conn, self.username, rspace_url=self.url, rspace_user=theirs or None)
        self._step('Looking for what was deleted')
        self._deleted_here()
        self._deleted_there()
        self._step('Asking RSpace what changed')
        changed = self._changed_there()
        by_id = {int(d['id']): d for d in changed if d.get('id') is not None}
        self._step('Comparing your pages with their documents')
        self._pairs(by_id)
        # What is in RSpace is looked at before anything new is sent there: a page that is a document
        # already is tied to it, not sent as a second one.
        reached = self._new_there(changed)
        with connect() as conn:
            _save_state(conn, self.username, seen_until=reached, deletes_since=date.today().isoformat())
        self._reload_links()
        self._new_here()
        return self.report

    def _fail(self, note_id: str, exc: Exception, origin: str = 'trellis') -> None:
        """What went wrong with one page, kept on its link: shown there, and tried again next round."""
        if isinstance(exc, (AuthError, Busy)):
            raise exc
        if not isinstance(exc, (RSpaceError, ValueError, sqlite3.Error, notes.NotFound, notes.Forbidden)):
            log.exception('RSpace sync of %s failed', note_id)
        self.report['failed'] += 1
        with connect() as conn:
            _put_link(conn, note_id, self.username, 'document', rspace_url=self.url, state='failed',
                      error=str(exc)[:500] or exc.__class__.__name__, tried_at=_now(),
                      **({'origin': origin} if _link(conn, note_id, self.username) is None else {}))

    # --- deleted, here or there --------------------------------------------------------------

    def _deleted_here(self) -> None:
        """
        A page deleted here: its document stays in RSpace, no longer kept in step. RSpace's API can
        delete a document but not bring it back (only its web pages can), so that is done only when
        the person says so, knowing it.
        """
        gone = [l for l in self.docs.values() if l['note_id'] not in self.notes and l['rspace_id']]
        with connect() as conn:
            for l in gone:
                if l['state'] in ACTIVE:
                    _set(conn, l, state='held', hold='deleted-here', force=None, tried_at=_now(),
                         error='Deleted in Trellis. Its document stays in RSpace: choose in RSpace sync… whether it is '
                               'deleted there too.')
                    self.report['held'] += 1
        for l in gone:
            if not (l['state'] == 'held' and l['hold'] == 'deleted-here' and l['force'] == 'delete'):
                continue
            try:
                try:
                    self.client.delete(f'/documents/{int(l["rspace_id"])}')
                except Gone:
                    pass                    # gone there already
                with connect() as conn:
                    _set(conn, l, state='removed', hold=None, force=None, error=None, synced_at=_now(), tried_at=_now())
                self.report['deleted_there'] += 1
            except (AuthError, Busy):
                raise
            except Exception as exc:        # noqa: BLE001 - said on the link, and tried again
                with connect() as conn:
                    _set(conn, l, error=f'Could not be deleted in RSpace yet: {str(exc)[:300]}', tried_at=_now())
                self.report['failed'] += 1
        with connect() as conn:
            for l in self.docs.values():
                if l['note_id'] not in self.notes:
                    continue
                if l['state'] == 'removed':
                    # Brought back from Deleted here after its document was deleted there: sent as a new one.
                    conn.execute("DELETE FROM rspace_links WHERE note_id = ? AND username = ? AND kind = 'document'",
                                 (l['note_id'], self.username))
                elif l['state'] == 'held' and l['hold'] == 'deleted-here':
                    _set(conn, l, state='waiting', hold=None, force=None, error=None)     # brought back: in step again
        self._reload_links()

    def _reload_links(self) -> None:
        with connect() as conn:
            links = conn.execute('SELECT * FROM rspace_links WHERE username = ? AND rspace_url = ?',
                                 (self.username, self.url)).fetchall()
        self.docs = {l['note_id']: l for l in links if l['kind'] == 'document'}
        self.folder_links = {l['note_id']: l for l in links if l['kind'] == 'folder'}
        self._index()

    def _deleted_there(self) -> None:
        """What RSpace's audit trail says was deleted (or brought back) since the last round."""
        since = self.state.get('deletes_since') or date.today().isoformat()
        try:
            start = (date.fromisoformat(since) - timedelta(days=1)).isoformat()
        except ValueError:
            start = (date.today() - timedelta(days=1)).isoformat()
        latest: Dict[str, Any] = {}
        try:
            for page in range(20):
                found = self.client.get('/activity', {'actions': 'DELETE,RESTORE', 'dateFrom': start, 'pageSize': PAGE_SIZE,
                                                      'pageNumber': page})
                acts = found.get('activities') or []
                for act in acts:
                    payload = act.get('payload') if isinstance(act.get('payload'), dict) else {}
                    data = payload.get('data') if isinstance(payload.get('data'), dict) else payload
                    action = act.get('action')
                    action = action[0] if isinstance(action, list) and action else action
                    when = str(act.get('timestamp') or '')
                    if data.get('id') and when >= latest.get(str(data['id']), ('', ''))[0]:
                        latest[str(data['id'])] = (when, str(action or '').upper())        # the newest is how it stands
                if len(acts) < PAGE_SIZE:
                    break
        except (AuthError, Busy):
            raise
        except RSpaceError as exc:
            log.info('RSpace activity of %s could not be read: %s', self.username, exc)
            return
        latest = {gid: action for gid, (_, action) in latest.items()}
        if not latest:
            return
        by_gid = {l['global_id']: l for l in list(self.docs.values()) + list(self.folder_links.values()) if l['global_id']}
        deleted_folders = {int(by_gid[g]['rspace_id']) for g, a in latest.items()
                           if a == 'DELETE' and g in by_gid and by_gid[g]['kind'] == 'folder'}
        # Everything in a deleted folder went with it.
        grew = True
        while grew and deleted_folders:
            grew = False
            for l in self.folder_links.values():
                if l['rspace_parent'] in deleted_folders and l['rspace_id'] not in deleted_folders:
                    deleted_folders.add(int(l['rspace_id']))
                    grew = True
        with connect() as conn:
            for l in self.docs.values():
                action = latest.get(l['global_id'] or '')
                if (action == 'DELETE' or l['rspace_parent'] in deleted_folders) and l['state'] in ACTIVE:
                    self._hold_deleted(conn, l)
                elif action == 'RESTORE' and l['state'] == 'held' and l['hold'] == 'deleted-there':
                    _set(conn, l, state='waiting', hold=None, error=None)
            for l in self.folder_links.values():
                if l['rspace_id'] in deleted_folders and l['origin'] == 'trellis':
                    # Its folder is made again when a page next needs it.
                    conn.execute("DELETE FROM rspace_links WHERE note_id = ? AND username = ? AND kind = 'folder'",
                                 (l['note_id'], self.username))
        self._reload_links()

    def _hold_deleted(self, conn, link) -> None:
        _set(conn, link, state='held', hold='deleted-there', force=None, tried_at=_now(),
             error='Its document was deleted in RSpace. The page stays here and is no longer sent: '
                   'send it to RSpace again as a new document, or delete the page here too.')
        self.report['held'] += 1

    # --- what changed there --------------------------------------------------------------------

    def _changed_there(self) -> List[dict]:
        """The documents changed in RSpace since the last round, oldest change first."""
        since = self.state.get('seen_until')
        found: List[dict] = []
        for page in range(MAX_PAGES):
            got = self.client.get('/documents', {'pageSize': PAGE_SIZE, 'pageNumber': page, 'orderBy': 'lastModified desc'})
            docs = [d for d in got.get('documents') or [] if isinstance(d, dict)]
            older = False
            for d in docs:
                if since and str(d.get('lastModified') or '')[:19] < since[:19]:
                    older = True
                    break
                found.append(d)
            if older or len(docs) < PAGE_SIZE:
                break
        found.sort(key=lambda d: str(d.get('lastModified') or ''))
        return found

    # --- pages that have a document ------------------------------------------------------------

    def _pairs(self, changed: Dict[int, dict]) -> None:
        for note_id, link in list(self.docs.items()):
            if note_id not in self.notes or not link['rspace_id']:
                continue
            if link['state'] not in ACTIVE and not link['force'] and link['hold'] != 'signed':
                continue
            if link['state'] == 'conflict' and not link['force']:
                continue                    # waits for the person
            # Outside what the person now chose to sync: left as it is, on both sides.
            if link['origin'] == 'trellis' and note_id not in self.chosen_set:
                continue
            if link['origin'] == 'rspace' and self.options['in'] == 'none':
                continue
            try:
                self._pair(note_id, link, changed.get(int(link['rspace_id'])))
            except Gone:
                with connect() as conn:
                    self._hold_deleted(conn, link)
            except Exception as exc:        # noqa: BLE001 - kept on the link, and tried again
                self._fail(note_id, exc)

    def _pair(self, note_id: str, link, listed: Optional[dict]) -> None:
        row = self.notes[note_id]
        force = link['force']
        here_changed = self._print(note_id) != link['here_print']
        doc = None
        if not force and not link['there_print']:
            force = 'push'                  # its document was made, but the page never got all the way there
        if force or link['state'] == 'failed' or (listed and _stamp(listed) != (link['there_modified'] or '')):
            doc = self.client.get(f'/documents/{int(link["rspace_id"])}')
        there_changed = doc is not None and there_print(doc) != link['there_print']
        blocks = _loads(row['content'], [])
        # Signed in RSpace: locked there for good. What RSpace last said of it is kept on the link.
        signed = link['signed'] or 0
        for said in (listed, doc):
            if said is not None and 'signed' in said:
                signed = 1 if said['signed'] else 0
        if signed != (link['signed'] or 0):
            with connect() as conn:
                _set(conn, link, signed=signed)
        if signed and not there_changed and (here_changed or force == 'push'):
            return self._hold_signed(link)
        if force == 'push' or (not force and here_changed and not there_changed):
            if not force and link['there_only']:
                return self._conflict(link, f'Changed here, but its document in RSpace holds {link["there_only"]}, which a page '
                                            'cannot hold: sending the page would write over that.')
            if doc is not None and len(doc.get('fields') or []) != 1:
                raise RSpaceError('This document is a form with several fields in RSpace; a page cannot be written into it')
            try:
                return self._push(note_id, link, doc)
            except (AuthError, Busy, Gone):
                raise
            except RSpaceError:
                # Refused: because it was signed since we last heard of it? Then it is held, not tried for ever.
                now = self.client.get(f'/documents/{int(link["rspace_id"])}')
                if not now.get('signed'):
                    raise
                with connect() as conn:
                    _set(conn, link, signed=1)
                return self._hold_signed(link)
        if force == 'pull' or (not force and there_changed and not here_changed):
            reasons = trellis_only(blocks)
            if not force and reasons:
                return self._conflict(link, f'Changed in RSpace, but this page holds {_listed(reasons)}, which RSpace cannot '
                                            'hold: taking the change would flatten that.')
            return self._pull(doc, note_id, link)
        if here_changed and there_changed:
            return self._conflict(link, 'Changed both here and in RSpace since they were last in step.')
        with connect() as conn:
            _set(conn, link, state='ok', hold=None, error=None, force=None, tried_at=_now(),
                 **({'there_modified': _stamp(doc)} if doc is not None else {}))

    def _hold_signed(self, link) -> None:
        with connect() as conn:
            _set(conn, link, state='held', hold='signed', force=None, tried_at=_now(),
                 error='Its document is signed in RSpace, which locks it there. What you change here stays here '
                       'and is not sent.')
        self.report['held'] += 1

    def _conflict(self, link, why: str) -> None:
        with connect() as conn:
            _set(conn, link, state='conflict', error=why, force=None, tried_at=_now())
        self.report['conflicts'] += 1

    # --- to RSpace ---------------------------------------------------------------------------

    def _upload(self, key: str, filename: str, mime: str, data: bytes) -> Optional[int]:
        """The Gallery file standing for one of the notebook's files: sent once, then known by its id."""
        with connect() as conn:
            known = conn.execute('SELECT file_id FROM rspace_files WHERE username = ? AND rspace_url = ? AND attachment_id = ?',
                                 (self.username, self.url, key)).fetchone()
        if known:
            return known[0]
        made = self.client.upload(filename, mime, data)
        if made.get('id') is None:
            raise RSpaceError(f'RSpace did not say where it put {filename}')
        with connect() as conn:
            conn.execute('INSERT OR REPLACE INTO rspace_files (username, rspace_url, attachment_id, file_id, global_id) '
                         'VALUES (?, ?, ?, ?, ?)',
                         (self.username, self.url, key, int(made['id']), made.get('globalId') or f'GL{made["id"]}'))
        return int(made['id'])

    def _context(self, row):
        return exporting.Context(person=self.person, tz=self.tz, origin=self.origin, base=self.base, title=row['title'],
                                 subtitle='', entries=[], names=self.names)

    def _reads(self, note_id: str) -> str:
        """What a page says, as _reads gives a document's: written out as for RSpace, but nothing sent there."""
        if note_id not in self._read:
            self._read[note_id] = _reads(self._plain(note_id))
        return self._read[note_id]

    def _plain(self, note_id: str) -> str:
        row = self.notes[note_id]
        page = _Read(self._context(row))
        body = ''.join(page.block(b) for b in _loads(row['content'], []))
        return body + ''.join(f'<p>{page.shown(a)}</p>' for a in sorted(self.files.get(note_id, [])) if a not in page.mentioned)

    def _render(self, note_id: str, origin: str) -> str:
        row = self.notes[note_id]
        blocks = _loads(row['content'], [])
        reasons = trellis_only(blocks)
        ctx = self._context(row)
        page = _Page(ctx, self._upload)
        body = ''.join(page.block(b) for b in blocks)
        # Files attached to the page that its text does not show.
        body += ''.join(f'<p>{page.shown(a)}</p>' for a in sorted(self.files.get(note_id, [])) if a not in page.mentioned)
        if origin == 'rspace' and not reasons:
            return body                     # RSpace's own document, kept as plain as it came
        link = ctx.note_link(note_id)
        title = escape(row['title'])
        where = f'<a href="{escape(link)}">{title}</a>' if link.startswith('http') else title
        if reasons:
            notice = (f'<p><em>{NOTICE} {where}, kept in the Lab Notebook of Trellis Tools. It holds {escape(_listed(reasons))}, '
                      'which RSpace cannot hold: change it in Trellis. A change made here is not taken over on its own.</em></p>')
            return notice + body
        return body + f'<p><em>{NOTICE} {where}, in the Lab Notebook of Trellis Tools.</em></p>'

    def _out_folder(self, note_id: Optional[str]) -> Optional[int]:
        """The RSpace folder that stands for a note, where the documents of the pages under it go; made if need be."""
        if note_id is None or note_id not in self.notes:
            note_id = self.root
        if note_id is None:
            return None
        link = self.folder_links.get(note_id)
        if link and link['rspace_id']:
            return int(link['rspace_id'])
        if note_id == self.root:
            parent, name = None, ROOT_OUT
        else:
            parent, name = self._out_folder(self.parent.get(note_id)), notes.title_of(self.notes[note_id], self.names)
        body = {'name': (name or 'Untitled')[:255]}
        if parent:
            body['parentFolderId'] = parent
        made = self.client.post('/folders', body)
        if made.get('id') is None:
            raise RSpaceError(f'RSpace did not make the folder {name}')
        with connect() as conn:
            _put_link(conn, note_id, self.username, 'folder', rspace_url=self.url, origin='trellis',
                      rspace_id=int(made['id']), global_id=made.get('globalId'), rspace_parent=made.get('parentFolderId') or parent,
                      state='ok', synced_at=_now())
        self._reload_links()
        return int(made['id'])

    def _filled(self, html: str, known: Dict[int, str], new: Optional[int]) -> str:
        """A page's HTML with each file as RSpace already shows it; one new file named for RSpace to add; the rest to come."""
        def put(m):
            file_id = int(m.group(1))
            if file_id in known:
                return known[file_id]
            return m.group(0) if file_id == new else '[a file still being sent to RSpace]'
        return _MARKER.sub(put, html)

    def _write(self, doc_id: int, name: str, html: str, current: Optional[dict]) -> dict:
        """
        A new version of a document. A write that names two or more new files can fail outright (on a
        server just started), so each new file is added by a write of its own; a file the document
        shows already is sent back in RSpace's own markup, which keeps it. Returns the document as
        RSpace then has it.
        """
        wanted = list(dict.fromkeys(int(i) for i in _MARKER.findall(html)))
        if wanted and current is None:
            current = self.client.get(f'/documents/{doc_id}')
        known = _embedded(_text_of(current)) if wanted else {}
        pending = [i for i in wanted if i not in known]
        while True:
            new = pending.pop(0) if pending else None
            doc = self.client.put(f'/documents/{doc_id}', {'name': name, 'fields': [{'content': self._filled(html, known, new)}]})
            if 'fields' not in doc:
                doc = self.client.get(f'/documents/{doc_id}')
            if new is not None:
                known = {**known, **_embedded(_text_of(doc))}
                # Shown in a way not known here (audio, video...): a link to it in the Gallery from now on.
                known.setdefault(new, f'<a href="{escape(self.url)}/globalId/GL{new}">[a file in the RSpace Gallery, GL{new}]</a>')
            if not pending:
                return doc

    def _stray(self, name: str, folder: Optional[int]) -> Optional[dict]:
        """
        The empty document a failed create leaves behind in RSpace, if it did: that one is filled,
        rather than a second one made beside it.
        """
        with connect() as conn:
            linked = {r[0] for r in conn.execute("SELECT rspace_id FROM rspace_links WHERE username = ? AND rspace_url = ? "
                                                 "AND kind = 'document' AND rspace_id IS NOT NULL", (self.username, self.url))}
        got = self.client.get('/documents', {'pageSize': 20, 'pageNumber': 0, 'orderBy': 'created desc'})
        for d in got.get('documents') or []:
            owner = d.get('owner') if isinstance(d.get('owner'), dict) else {}
            if (d.get('id') is None or int(d['id']) in linked or d.get('name') != name or not folder
                    or d.get('parentFolderId') != folder or (self.theirs and owner.get('username') not in (None, self.theirs))):
                continue
            full = self.client.get(f'/documents/{int(d["id"])}')
            if not any(str(f.get('content') or '').strip() for f in full.get('fields') or []):
                return full
        return None

    def _push(self, note_id: str, link=None, current: Optional[dict] = None) -> None:
        row = self.notes[note_id]
        origin = link['origin'] if link else 'trellis'
        html = self._render(note_id, origin)
        name = (notes.title_of(row, self.names) or 'Untitled')[:255]
        new = not (link and link['rspace_id'])
        if new:
            folder = self._out_folder(self.parent.get(note_id))
            unfinished = bool(_MARKER.search(html))
            try:
                doc = self.client.post('/documents', {'name': name, **({'parentFolderId': folder} if folder else {}),
                                                      'fields': [{'content': self._filled(html, {}, None)}]})
            except Gone:
                # The folder it was to go in is gone in RSpace: forgotten, and made again next round.
                with connect() as conn:
                    conn.execute("DELETE FROM rspace_links WHERE username = ? AND kind = 'folder' AND rspace_id = ?",
                                 (self.username, folder))
                raise RSpaceError('Its folder in RSpace is gone; it is made again on the next round')
            except (AuthError, Busy):
                raise
            except RSpaceError:
                doc = self._stray(name, folder)
                if doc is None:
                    raise
                unfinished = True
            if doc.get('id') is None:
                raise RSpaceError('RSpace did not say which document it made')
            # Known from here on, whatever happens next: it is never made twice.
            with connect() as conn:
                _put_link(conn, note_id, self.username, 'document', rspace_url=self.url, origin=origin,
                          rspace_id=int(doc['id']), global_id=doc.get('globalId') or f'SD{doc["id"]}',
                          rspace_parent=doc.get('parentFolderId'), here_print=None, there_print=None,
                          state='waiting', hold=None, force=None, error=None, tried_at=_now())
            if unfinished:
                doc = self._write(int(doc['id']), name, html, doc)
        else:
            doc = self._write(int(link['rspace_id']), name, html, current)
        if 'fields' not in doc:
            doc = self.client.get(f'/documents/{int(doc["id"])}')
        with connect() as conn:
            _put_link(conn, note_id, self.username, 'document', rspace_url=self.url, origin=origin,
                      rspace_id=int(doc['id']), global_id=doc.get('globalId') or f'SD{doc["id"]}',
                      rspace_parent=doc.get('parentFolderId'), here_print=self._print(note_id), there_print=there_print(doc),
                      there_modified=_stamp(doc), there_only='', signed=1 if doc.get('signed') else 0,
                      state='ok', hold=None, force=None, error=None, tried_at=_now(), synced_at=_now())
        self.report['made_there' if new else 'sent'] += 1

    def _kept_back(self) -> Set[str]:
        """
        Pages not sent to RSpace as new documents for now: one a held document may be (until its owner
        says), and one with the title of a document not looked at yet (until it has been).
        """
        with connect() as conn:
            back = _spoken_for(conn, self.username, self.url)
        if self.unseen:
            back |= {i for i in self.free if fold(notes.title_of(self.notes[i], self.names)) in self.unseen}
        return back

    def _new_here(self) -> None:
        made = 0
        back = self._kept_back()
        todo = [i for i in self.chosen if i not in back and self._is_page(i) and not (
            self.docs.get(i) and (self.docs[i]['rspace_id'] or self.docs[i]['state'] not in ('failed', 'waiting')))]
        self._step('Sending your pages to RSpace', pages=len(todo), pages_done=0)
        for note_id in todo:
            link = self.docs.get(note_id)
            # One that has a document already is kept in step above; one that could not be made is tried again.
            if made >= MAX_OUT:
                break                       # the rest on the next rounds
            made += 1
            self._step(pages_done=made)
            try:
                self._push(note_id, link)
            except Exception as exc:        # noqa: BLE001 - kept on the link, and tried again
                self._fail(note_id, exc)

    # --- from RSpace ----------------------------------------------------------------------------

    def _folder(self, folder_id: int) -> dict:
        if folder_id not in self.folders:
            self.folders[folder_id] = self.client.get(f'/folders/{int(folder_id)}')
        return self.folders[folder_id]

    def _chain(self, folder_id) -> List[dict]:
        """The folders a document is in, from the top of the Workspace down, without the home folder."""
        chain: List[dict] = []
        while folder_id and folder_id != self.home and len(chain) < 30:
            info = self._folder(int(folder_id))
            chain.insert(0, info)
            folder_id = info.get('parentFolderId')
        return chain

    def _in_page(self, conn, chain: List[dict]) -> str:
        """The page that stands for a folder of RSpace, with the pages for the folders above it; made if need be."""
        def alive(note_id: Optional[str]) -> bool:
            return bool(note_id) and conn.execute('SELECT 1 FROM notes WHERE id = ? AND deleted_at IS NULL',
                                                  (note_id,)).fetchone() is not None

        def find(rspace_id) -> Optional[str]:
            row = conn.execute("SELECT note_id FROM rspace_links WHERE username = ? AND rspace_url = ? AND kind = 'folder' "
                               'AND rspace_id = ?', (self.username, self.url, rspace_id)).fetchone()
            return row[0] if row and alive(row[0]) else None

        def make(title: str, under: str, rspace_id, info: dict) -> str:
            page = notes._create(conn, title=(title or 'Untitled')[:200], type='folder', space='notebook', owner=self.username,
                                 by=self.username, parent_id=under, content=content_mod.clean_blocks([{'type': 'text', 'html': ''}]),
                                 kind='rspace')
            conn.execute("DELETE FROM rspace_links WHERE username = ? AND rspace_url = ? AND kind = 'folder' AND rspace_id = ?",
                         (self.username, self.url, rspace_id))
            _put_link(conn, page, self.username, 'folder', rspace_url=self.url, origin='rspace', rspace_id=rspace_id,
                      global_id=info.get('globalId'), rspace_parent=info.get('parentFolderId'), state='ok', synced_at=_now())
            return page

        top = find(self.home) if self.home else None
        if not top:
            row = conn.execute("SELECT l.note_id FROM rspace_links l WHERE l.username = ? AND l.rspace_url = ? AND l.kind = 'folder' "
                               "AND l.origin = 'rspace' AND l.rspace_id IS ?", (self.username, self.url, self.home)).fetchone()
            top = row[0] if row and alive(row[0]) else make(ROOT_IN, self.root_id, self.home, {})
        page = top
        for info in chain:
            page = find(info.get('id')) or make(str(info.get('name') or 'Folder'), page, info.get('id'), info)
        return page

    def _pull(self, doc: dict, note_id: Optional[str] = None, link=None, chain: Optional[List[dict]] = None) -> str:
        """A document's content into its page (a new version of it), or into a new page."""
        html, only, wanted, meta = doc_html(doc, self.url)
        gid = str(doc.get('globalId') or f'SD{doc.get("id")}')
        have: Dict[int, str] = {}
        if note_id:
            with connect() as conn:
                have = {r[0]: r[1] for r in conn.execute(
                    'SELECT f.file_id, f.attachment_id FROM rspace_files f JOIN attachments a ON a.id = f.attachment_id '
                    'WHERE f.username = ? AND f.rspace_url = ? AND a.note_id = ? AND a.deleted_at IS NULL',
                    (self.username, self.url, note_id))}
        fetched: Dict[int, Tuple[str, bytes]] = {}
        for file_id in sorted(wanted - set(have)):
            try:
                if file_id not in meta:     # a field's own list of its files leaves some out: asked for by id
                    meta[file_id] = self.client.get(f'/files/{file_id}')
                info = meta[file_id]
                if (info.get('size') or 0) > attachments.MAX_BYTES:
                    continue
                data = self.client.file(file_id)
            except (AuthError, Busy):
                raise
            except RSpaceError:
                continue                    # shown as a line in the page, where the file would be
            if data and len(data) <= attachments.MAX_BYTES:
                fetched[file_id] = (str(info.get('name') or f'file-{file_id}'), data)
        if not note_id:
            self.root_id = notes.notebook_root(self.username)
        with connect() as conn:
            new = note_id is None
            if new:
                parent = self._in_page(conn, chain or [])
                note_id = notes._create(conn, title=(str(doc.get('name') or '') or 'Untitled')[:200], type='page',
                                        space='notebook', owner=self.username, by=self.username, parent_id=parent,
                                        content=[], kind='rspace')
                conn.execute('UPDATE revisions SET note = ? WHERE note_id = ? AND number = 1', (f'from RSpace ({gid})', note_id))
            row = notes._row(conn, note_id)

            def resolve(src: str) -> Optional[str]:
                m = re.fullmatch(r'rspacefile/(\d+)', src or '')
                if not m:
                    return None
                file_id = int(m.group(1))
                if file_id not in have and file_id in fetched:
                    filename, data = fetched[file_id]
                    att = content_mod.new_id() + content_mod.new_id()
                    clean = attachments._clean_name(filename)
                    conn.execute('INSERT INTO attachments (id, note_id, filename, mime, size, sha256, data, created_by) '
                                 'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                                 (att, note_id, clean, attachments._sniff(data, clean), len(data),
                                  hashlib.sha256(data).hexdigest(), data, self.username))
                    conn.execute('INSERT OR REPLACE INTO rspace_files (username, rspace_url, attachment_id, file_id, global_id) '
                                 'VALUES (?, ?, ?, ?, ?)', (self.username, self.url, att, file_id,
                                                            meta.get(file_id, {}).get('globalId') or f'GL{file_id}'))
                    have[file_id] = att
                return have.get(file_id)

            # RSpace's HTML goes through the importer and the cleaning every save goes through: no
            # scripts, no handlers, no pictures or frames from elsewhere.
            blocks = importing.html_blocks(html, resolve) or [{'type': 'text', 'html': ''}]
            previous = _loads(row['content'], [])
            blocks = content_mod.clean_blocks(blocks[:content_mod.MAX_BLOCKS], previous, self.username)
            body = json.dumps(blocks)
            title = row['title'] if row['type'] in FIXED_TITLES or new else (str(doc.get('name') or '').strip()[:200] or row['title'])
            if fold(title) == fold(row['title']):
                title = row['title']        # the same name but for capitals or spacing: the page keeps its own
            if new:
                conn.execute('UPDATE notes SET content = ?, search_text = ? WHERE id = ?',
                             (body, content_mod.plain_text(blocks), note_id))
                conn.execute('UPDATE revisions SET content = ? WHERE note_id = ? AND number = 1', (body, note_id))
            elif body != row['content'] or title != row['title']:
                number = notes._keep_revision(conn, note_id, title, body, self.username, 'rspace', f'from RSpace ({gid})')
                conn.execute('UPDATE notes SET title = ?, content = ?, search_text = ?, revision = ?, version = version + 1, '
                             'updated_by = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                             (title, body, content_mod.plain_text(blocks), number, self.username, note_id))
            notes._index_links(conn, note_id, blocks)
            _put_link(conn, note_id, self.username, 'document', rspace_url=self.url,
                      origin=link['origin'] if link else 'rspace', rspace_id=int(doc['id']), global_id=gid,
                      rspace_parent=doc.get('parentFolderId'),
                      here_print=here_print(title, body, _attachment_ids(conn, note_id)), there_print=there_print(doc),
                      there_modified=_stamp(doc), there_only=_listed(only),
                      signed=1 if doc.get('signed') else 0, state='ok', hold=None, force=None, error=None,
                      tried_at=_now(), synced_at=_now())
        notes._forget_shares()
        self.report['made_here' if new else 'taken'] += 1
        return note_id

    def _new_there(self, changed: List[dict]) -> Optional[str]:
        """
        Documents without a page. One that is a page already here is tied to it; one that may be is held
        for the person to say; the rest get a page: in that order, so nothing is brought in that a
        document looked at in the same round shows to be here. Returns how far RSpace's changes have
        been followed.
        """
        newest = max((str(d.get('lastModified') or '')[:19] for d in changed), default=self.state.get('seen_until'))
        self._review()
        self._decided()
        if self.options['in'] == 'none':
            return newest
        with connect() as conn:
            linked = {r[0] for r in conn.execute("SELECT rspace_id FROM rspace_links WHERE username = ? AND rspace_url = ? "
                                                 "AND kind = 'document' AND rspace_id IS NOT NULL", (self.username, self.url))}
            held = {r['rspace_id']: r for r in _held_rows(conn, self.username, self.url)}
        left = _left_out.setdefault(self.username, {})
        todo = []
        for d in changed:
            if d.get('id') is None:
                continue
            doc_id, stamp, row = int(d['id']), _stamp(d), held.get(int(d['id']))
            # Held already, and not changed since: it waits for the person. Decided: done above, or never.
            if doc_id in linked or left.get(doc_id) == stamp or (row and (row['state'] != 'held' or row['there_modified'] == stamp)):
                continue
            todo.append(d)
        self._step('Looking at your documents in RSpace', documents=len(todo), checked=0)
        waits: Set[int] = set()             # not done this round: RSpace's changes are followed no further than these
        looked: List[Tuple[dict, List[dict], dict]] = []

        def later(d: dict) -> None:
            waits.add(int(d['id']))
            self.unseen.add(fold(d.get('name')))

        # 1. Each is read (a list of documents carries no text).
        for count, d in enumerate(todo, 1):
            if len(looked) >= MAX_IN:
                later(d)                    # the rest on the next rounds
                continue
            try:
                found = self._look(d)
                if found is None:
                    left[int(d['id'])] = _stamp(d)
                else:
                    looked.append((d, *found))
            except (AuthError, Busy):
                raise
            except Exception as exc:        # noqa: BLE001 - there is no page yet to say it on: tried again next round
                log.warning('RSpace document %s of %s could not be read: %s', d.get('id'), self.username, exc)
                self.report['failed'] += 1
                later(d)
            self._step(checked=count)

        # 2. Those that are a page here for sure are tied to it. A page two documents claim is nobody's yet.
        fits = {int(doc['id']): self._fits(doc) for _, _, doc in looked}
        claims: Dict[str, int] = {}
        for how, pages in fits.values():
            for page in pages[:1] if len(pages) == 1 else []:
                claims[page] = claims.get(page, 0) + 1
        rest = []
        for d, chain, doc in looked:
            how, pages = fits[int(doc['id'])]
            if len(pages) == 1 and claims[pages[0]] == 1:
                try:
                    self._tie(pages[0], doc, how)
                except Exception as exc:    # noqa: BLE001 - tried again next round
                    log.warning('RSpace document %s of %s could not be tied to its page: %s', doc.get('id'), self.username, exc)
                    self.report['failed'] += 1
                    later(d)
            else:
                rest.append((d, chain, doc))

        # 3. Those that may be a page (or a library protocol) here are held; the others are brought in.
        for d, chain, doc in rest:
            key = fold(doc.get('name'))
            pages = [p for p in dict.fromkeys(fits[int(doc['id'])][1] + self.by_title.get(key, [])) if p in self.free]
            sent = list(self.sent_title.get(key, []))
            candidates = pages + sent + self._protocols(key)
            try:
                said = self._doc_reads(doc) if sent else ''
                twin = next((p for p in sent if said and self._reads(p) == said), None)
                if twin:
                    # Word for word a page here that has its document already: the same note, in RSpace twice.
                    self._hold(doc, [twin], state='same', choice=twin)
                elif candidates:
                    self._hold(doc, candidates)
                else:
                    self._pull(doc, chain=chain)
                    with connect() as conn:     # held before, and its page since gone: no longer
                        _forget_held(conn, self.username, self.url, int(doc['id']))
            except (AuthError, Busy):
                raise
            except Exception as exc:        # noqa: BLE001 - there is no page yet to say it on: tried again next round
                log.warning('RSpace document %s of %s could not be brought in: %s', doc.get('id'), self.username, exc)
                self.report['failed'] += 1
                later(d)
            self._step()

        reached = self.state.get('seen_until')
        for d in changed:
            if d.get('id') is not None and int(d['id']) in waits:
                return reached
            reached = str(d.get('lastModified') or '')[:19] or reached
        return newest

    def _look(self, listed: dict) -> Optional[Tuple[List[dict], dict]]:
        """A document found in RSpace, read, with the folders it is in; None if it is not this person's or outside what they chose."""
        owner = listed.get('owner') if isinstance(listed.get('owner'), dict) else {}
        if self.theirs and owner.get('username') and owner['username'] != self.theirs:
            return None                     # shared with them in RSpace, not theirs
        try:
            chain = self._chain(listed.get('parentFolderId'))
        except Gone:
            return None                     # in a folder this account cannot see
        if any(f.get('sharedFolder') for f in chain):
            return None
        if self.options['in'] == 'folders' and not any(f.get('id') in self.options['in_folders'] for f in chain):
            return None
        return chain, self.client.get(f'/documents/{int(listed["id"])}')

    # --- is it here already? --------------------------------------------------------------------

    def _protocols(self, key: str) -> List[str]:
        """The protocols of the library with this (folded) title that the person can change: theirs to say they are the same."""
        if self._library is None:
            self._library = {}
            with connect() as conn:
                rows = conn.execute("SELECT * FROM notes WHERE space = 'library' AND type = 'protocol' "
                                    'AND deleted_at IS NULL').fetchall()
            for r in rows:
                if notes.can_view(self.person, r) and notes.can_edit(self.person, r):
                    self._library.setdefault(fold(r['title']), []).append(r['id'])
        return list(self._library.get(key, [])) if key else []

    def _doc_reads(self, doc: dict) -> str:
        return _reads(doc_html(doc, self.url)[0])

    def _fits(self, doc: dict) -> Tuple[str, List[str]]:
        """
        The pages a document surely is: (how, pages). 'mark': the page it names in its line "Trellis
        page: ..."; 'same': those of its title that read the same, word for word. One page: it is
        that page. Several: one of them, for the person to say which. A page that has a document
        already is never one of them.
        """
        named = _named_page(doc)
        if named and named in self.free:
            return 'mark', [named]
        said = self._doc_reads(doc)
        if not said:
            return 'same', []               # an empty document says nothing to go by
        pages = []
        for page in self.by_title.get(fold(doc.get('name')), []):
            try:
                if page in self.free and self._reads(page) == said:
                    pages.append(page)
            except Exception:               # noqa: BLE001 - a page that cannot be written out is not taken for the same
                log.exception('Page %s could not be read to compare it', page)
        return 'same', pages

    def _tie(self, note_id: str, doc: dict, how: str) -> None:
        """
        A page that was here and a document that was there, tied: neither is changed. Reading the same,
        they are in step from now. Reading differently, that is a conflict for the person to decide,
        as any other: nothing is written over on its own.
        """
        row = self.notes[note_id]
        only = doc_html(doc, self.url)[1]
        same = (fold(doc.get('name')) == fold(notes.title_of(row, self.names))
                and self._doc_reads(doc) == self._reads(note_id))
        with connect() as conn:
            _put_link(conn, note_id, self.username, 'document', rspace_url=self.url, origin='rspace', matched=how,
                      rspace_id=int(doc['id']), global_id=str(doc.get('globalId') or f'SD{doc["id"]}'),
                      rspace_parent=doc.get('parentFolderId'), here_print=self._print(note_id), there_print=there_print(doc),
                      there_modified=_stamp(doc), there_only=_listed(only), signed=1 if doc.get('signed') else 0,
                      state='ok' if same else 'conflict', hold=None, force=None, tried_at=_now(),
                      synced_at=_now() if same else None,
                      error=None if same else 'This page and its document in RSpace are the same thing, but read differently. '
                                              'Neither was changed: choose whose text is kept.')
            _forget_held(conn, self.username, self.url, int(doc['id']))
        self.free.discard(note_id)
        self.report['linked'] += 1
        if not same:
            self.report['conflicts'] += 1

    def _hold(self, doc: dict, candidates: List[str], state: str = 'held', choice: Optional[str] = None) -> None:
        """
        A document that may be something here already: kept out, and its owner asked (RSpace sync…). Or
        (state 'same') one that surely is a page here that has its document already: kept out for good.
        """
        with connect() as conn:
            conn.execute(
                'INSERT INTO rspace_held (username, rspace_url, rspace_id, global_id, name, there_modified, candidates, state, '
                'choice, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (username, rspace_url, rspace_id) DO UPDATE SET '
                'global_id = excluded.global_id, name = excluded.name, there_modified = excluded.there_modified, '
                'candidates = excluded.candidates, state = excluded.state, choice = excluded.choice, '
                'decided_at = excluded.decided_at, error = NULL',
                (self.username, self.url, int(doc['id']), str(doc.get('globalId') or f'SD{doc["id"]}'),
                 str(doc.get('name') or '')[:255], _stamp(doc), json.dumps(candidates[:50]), state, choice,
                 _now() if state != 'held' else None))
        self.report['same' if state == 'same' else 'asked'] += 1

    def _review(self) -> None:
        """
        The documents held, looked at again without asking RSpace anything: a page one may be that is
        gone since (deleted, or given another document) is no longer one; with none left there is
        nothing it could be twice, and it is brought in.
        """
        with connect() as conn:
            for row in _held_rows(conn, self.username, self.url):
                if row['state'] != 'held':
                    continue
                key = fold(row['name'])
                protocols = self._protocols(key)
                was = _loads(row['candidates'], [])
                sent = self.sent_title.get(key, [])
                now = [p for p in dict.fromkeys(was + self.by_title.get(key, []) + sent + protocols)
                       if p in self.free or p in sent or p in protocols]
                if not now:
                    conn.execute("UPDATE rspace_held SET state = 'import', candidates = '[]', decided_at = ? "
                                 'WHERE username = ? AND rspace_url = ? AND rspace_id = ?',
                                 (_now(), self.username, self.url, row['rspace_id']))
                elif now != was:
                    conn.execute('UPDATE rspace_held SET candidates = ? WHERE username = ? AND rspace_url = ? AND rspace_id = ?',
                                 (json.dumps(now[:50]), self.username, self.url, row['rspace_id']))

    def _decided(self) -> None:
        """What the person said of the documents held: tied to the page they chose, or brought in."""
        with connect() as conn:
            rows = [r for r in _held_rows(conn, self.username, self.url) if r['state'] in ('link', 'import')]
            linked = {r[0] for r in conn.execute("SELECT rspace_id FROM rspace_links WHERE username = ? AND rspace_url = ? "
                                                 "AND kind = 'document' AND rspace_id IS NOT NULL", (self.username, self.url))}
        if rows:
            self._step('Doing what you chose for the documents held', documents=len(rows), checked=0)
        for count, row in enumerate(rows, 1):
            doc_id = int(row['rspace_id'])
            try:
                if doc_id in linked:
                    with connect() as conn:
                        _forget_held(conn, self.username, self.url, doc_id)
                    continue
                try:
                    doc = self.client.get(f'/documents/{doc_id}')
                except Gone:                # deleted in RSpace meanwhile: there is nothing left to bring in or tie
                    with connect() as conn:
                        _forget_held(conn, self.username, self.url, doc_id)
                    continue
                if row['state'] == 'link':
                    if row['choice'] not in self.free:
                        with connect() as conn:
                            conn.execute("UPDATE rspace_held SET state = 'held', choice = NULL, error = ? "
                                         'WHERE username = ? AND rspace_url = ? AND rspace_id = ?',
                                         ('The page you chose is gone, or has a document of its own by now. Choose again.',
                                          self.username, self.url, doc_id))
                        continue
                    self._tie(row['choice'], doc, 'chosen')
                else:
                    try:
                        chain = self._chain(doc.get('parentFolderId'))
                    except Gone:
                        chain = []
                    self._pull(doc, chain=chain)
                    with connect() as conn:
                        _forget_held(conn, self.username, self.url, doc_id)
                linked.add(doc_id)
            except (AuthError, Busy):
                raise
            except Exception as exc:        # noqa: BLE001 - said on its line in the dialog, and tried again next round
                log.warning('RSpace document %s of %s could not be dealt with: %s', doc_id, self.username, exc)
                self.report['failed'] += 1
                with connect() as conn:
                    conn.execute('UPDATE rspace_held SET error = ? WHERE username = ? AND rspace_url = ? AND rspace_id = ?',
                                 (str(exc)[:300] or exc.__class__.__name__, self.username, self.url, doc_id))
            self._step(checked=count)


def _held_rows(conn, username: str, url: str) -> list:
    return conn.execute('SELECT * FROM rspace_held WHERE username = ? AND rspace_url = ? ORDER BY held_at, rspace_id',
                        (username, url)).fetchall()


def _forget_held(conn, username: str, url: str, doc_id: int) -> None:
    conn.execute('DELETE FROM rspace_held WHERE username = ? AND rspace_url = ? AND rspace_id = ?', (username, url, doc_id))


def _spoken_for(conn, username: str, url: str) -> Set[str]:
    """The pages a held document may be, or was said to be: not sent to RSpace as new documents meanwhile."""
    back: Set[str] = set()
    for row in _held_rows(conn, username, url):
        if row['state'] == 'held':
            back.update(_loads(row['candidates'], []))
        elif row['state'] == 'link' and row['choice']:
            back.add(row['choice'])
    return back


def _listed(items: List[str]) -> str:
    return ', '.join(items[:-1]) + (' and ' if len(items) > 1 else '') + items[-1] if items else ''


def sync_user(username: str) -> dict:
    """One round for one person. Never raises: what stopped it is kept, shown, and the next round tries again."""
    with _locks_guard:
        lock = _locks.setdefault(username, threading.Lock())
    if not lock.acquire(blocking=False):
        return {'running': True}
    try:
        found = connection(username)
        if not found['connected']:
            return {'connected': False, 'reason': found['reason']}
        if found['options']['paused']:
            return {'connected': True, 'paused': True}
        with connect() as conn:
            state = _state(conn, username)
        if (state.get('busy_until') or 0) > time.time():
            return {'connected': True, 'waiting': True}
        error, busy, report = None, None, {}
        _progress[username] = {'step': 'Asking RSpace whose key this is', 'report': report}
        try:
            current = _Round(username, found)
            report = current.report         # what it had done when it stopped, if it stops
            current.run()
        except Busy as exc:
            error, busy = str(exc), time.time() + exc.wait
        except RSpaceError as exc:
            error = str(exc)
        except Exception as exc:            # noqa: BLE001 - one person's round must not stop the others'
            log.exception('RSpace sync of %s failed', username)
            error = (f'The sync stopped on something unexpected ({exc.__class__.__name__}). It is tried again on the next '
                     'round; if it keeps happening, tell whoever looks after Trellis Tools.')
        with connect() as conn:
            _save_state(conn, username, error=error, busy_until=busy, ran_at=_now(), report=json.dumps(report))
        return {'connected': True, 'error': error, **report}
    finally:
        _progress.pop(username, None)
        lock.release()


# --- what a person sees, and decides ----------------------------------------------------------

def _doc_url(link) -> Optional[str]:
    return f'{link["rspace_url"]}/globalId/{link["global_id"]}' if link['global_id'] and link['rspace_id'] else None


def for_note(conn, note) -> Optional[dict]:
    """How a page stands with its document in RSpace, for the page to show; None when it has none."""
    if note['space'] != 'notebook' or not note['owner']:
        return None
    link = _link(conn, note['id'], note['owner'])
    if link is None:
        return None
    state = link['state']
    if state == 'ok' and link['here_print'] != here_print(note['title'], note['content'], _attachment_ids(conn, note['id'])):
        state = 'waiting'                   # changed here since: goes with the next round
    return {'state': state, 'error': plain(link['error']), 'hold': link['hold'], 'url': _doc_url(link),
            'global_id': link['global_id'], 'origin': link['origin'], 'there_only': link['there_only'] or '',
            'signed': bool(link['signed']), 'matched': link['matched'],
            # What its owner chose for it and the next round does: 'push' (Trellis's kept), 'pull' (RSpace's).
            'choice': link['force'] if link['force'] in ('push', 'pull') else None,
            'synced_at': link['synced_at'], 'tried_at': link['tried_at']}


def remember(username: str, origin: str = '', tz: str = '') -> None:
    """Where the notebook is reached, and its owner's time zone, as their browser says: for links back and for times."""
    origin = origin.rstrip('/') if re.fullmatch(r'https?://[A-Za-z0-9.\-\[\]:]+/?', origin or '') else ''
    with connect() as conn:
        state = _state(conn, username)
        fields = {k: v for k, v in (('origin', origin), ('tz', tz[:60])) if v and state.get(k) != v}
        if fields:
            _save_state(conn, username, **fields)


def status(person: Person) -> dict:
    """The person's connection as the notebook sees it, and how their pages stand."""
    found = connection(person.username)
    out = {'connected': found['connected'], 'reason': found.get('reason') or '', 'url': found.get('url'),
           'options': found.get('options') or options(None), 'interval': interval(), 'hosts': _hosts()}
    with connect() as conn:
        state = _state(conn, person.username)
        rows = conn.execute("SELECT l.*, n.title, n.deleted_at FROM rspace_links l LEFT JOIN notes n ON n.id = l.note_id "
                            "WHERE l.username = ? AND l.kind = 'document' AND (? IS NULL OR l.rspace_url = ?)",
                            (person.username, found.get('url'), found.get('url'))).fetchall()
        asked, spoken = (_asked(conn, person, found['url']), _spoken_for(conn, person.username, found['url'])) \
            if found.get('url') else ([], set())
    counts: Dict[str, int] = {}
    for r in rows:
        counts[r['state']] = counts.get(r['state'], 0) + 1
    # How far it has got: the pages chosen that have no document yet (a first sync takes many rounds).
    to_send = 0
    if found['connected']:
        try:
            walk = _Round(person.username, found)
            walk._load()
            to_send = sum(1 for n in walk.chosen if n not in spoken and walk._is_page(n)
                          and (n not in walk.docs or (not walk.docs[n]['rspace_id'] and walk.docs[n]['state'] in ('failed', 'waiting'))))
        except RSpaceError:
            pass
    busy = state.get('busy_until') or 0
    running = _locks.get(person.username).locked() if person.username in _locks else False
    kept = [r for r in rows if r['state'] not in ('removed', 'unlinked') and not r['deleted_at']]
    out.update(to_send=to_send, resumes_at=busy if busy > time.time() else None)
    out.update(ran_at=state.get('ran_at'), error=plain(state.get('error')), rspace_user=state.get('rspace_user'), counts=counts,
               running=running,
               # Where the round running now is, and what the last one did.
               progress=_shown(_progress.get(person.username)) if running else None,
               last=_loads(state.get('report'), {}),
               # Nothing is here twice: the documents tied to pages that were here already, those brought
               # in as new pages, and those held until the person says whether they are here already.
               linked_here=sum(1 for r in kept if r['matched']),
               brought_in=sum(1 for r in kept if r['origin'] == 'rspace' and not r['matched']),
               asked=asked,
               # Documents that are a page (or protocol) here that cannot take a second document: left in RSpace only.
               left_out=_left_count(person.username, found.get('url')),
               deletions=sum(1 for r in rows if r['state'] == 'held' and r['hold'] == 'deleted-here' and not r['force']),
               attention=[{'note': r['note_id'], 'title': r['title'], 'state': r['state'], 'hold': r['hold'],
                           'error': plain(r['error']), 'url': _doc_url(r), 'deleted': bool(r['deleted_at'])}
                          for r in rows if r['state'] in ('conflict', 'held', 'failed')][:100])
    return out


def _left_count(username: str, url: Optional[str]) -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM rspace_held WHERE username = ? AND rspace_url IS ? AND state = 'same'",
                            (username, url)).fetchone()[0]


def _shown(progress: Optional[dict]) -> Optional[dict]:
    """A round's progress as the dialog gets it: the step it is at, its counts there, and what it has done so far."""
    if not progress:
        return None
    report = dict(progress.get('report') or {})
    return {**{k: v for k, v in progress.items() if k != 'report'}, **report}


def _asked(conn, person: Person, url: str) -> List[dict]:
    """
    The documents held because they may be here already, with the pages (or library protocols) each
    may be, for the person to say: those still waiting, and those they decided that the next round does.
    """
    out = []
    for row in _held_rows(conn, person.username, url):
        if row['state'] not in ('held', 'link', 'import'):
            continue
        candidates = []
        for note_id in _loads(row['candidates'], []):
            note = conn.execute('SELECT * FROM notes WHERE id = ? AND deleted_at IS NULL', (note_id,)).fetchone()
            if note is None:
                continue
            above = conn.execute('SELECT p.title FROM branches b JOIN notes p ON p.id = b.parent_id WHERE b.note_id = ? '
                                 'ORDER BY b.position, b.rowid LIMIT 1', (note_id,)).fetchone()
            has = _link(conn, note_id, person.username)
            candidates.append({'note': note_id, 'title': note['title'], 'protocol': note['space'] == 'library',
                               # It has a document of its own already: this one can only be left out, or brought in.
                               'linked': bool(has is not None and has['rspace_id'] and has['rspace_url'] == url),
                               'where': above['title'] if above and note['space'] != 'library' else '',
                               'updated_at': note['updated_at']})
        out.append({'doc': row['rspace_id'], 'name': row['name'] or 'Untitled', 'state': row['state'], 'choice': row['choice'],
                    'url': f'{url}/globalId/{row["global_id"]}' if row['global_id'] else None,
                    'error': plain(row['error']), 'candidates': candidates})
    return out[:200]


def decide_held(person: Person, doc_id: int, action: str, note_id: Optional[str] = None) -> str:
    """
    What the person says of a document held because it may be here already: 'link' (it is this page
    of theirs: the two are tied on the next round, and where they read differently that is a
    conflict to decide, nothing written over) or 'import' (it is something else: it gets a page of
    its own). Said of a protocol of the library, 'link' leaves the document out for good: the
    library is the lab's and is not kept in step with anyone's RSpace; and so it does said of a page that has a
    document of its own already (one page, one document). Returns what was kept:
    'link', 'same' or 'import'.
    """
    found = connection(person.username)
    with connect() as conn:
        rows = [r for r in conn.execute('SELECT * FROM rspace_held WHERE username = ? AND rspace_id = ?',
                                        (person.username, int(doc_id))) if not found.get('url') or r['rspace_url'] == found['url']]
        if not rows or rows[0]['state'] not in ('held', 'link', 'import'):
            raise notes.NotFound('This document is not waiting for you to say')
        row = rows[0]
        where = (person.username, row['rspace_url'], row['rspace_id'])
        if action == 'import':
            kept = 'import'
            conn.execute("UPDATE rspace_held SET state = 'import', choice = NULL, error = NULL, decided_at = ? "
                         'WHERE username = ? AND rspace_url = ? AND rspace_id = ?', (_now(), *where))
        elif action == 'link':
            candidates = _loads(row['candidates'], [])
            note_id = note_id or (candidates[0] if len(candidates) == 1 else None)
            if not note_id or note_id not in candidates:
                raise ValueError('Choose which page it is')
            note = conn.execute('SELECT * FROM notes WHERE id = ? AND deleted_at IS NULL', (note_id,)).fetchone()
            if note is None:
                raise ValueError('That page is gone. Choose another, or bring the document in.')
            if note['space'] == 'library':
                if not notes.can_edit(person, note):
                    raise notes.Forbidden('That protocol is not yours to say this of')
                kept = 'same'
            elif note['space'] == 'notebook' and note['owner'] == person.username:
                has = _link(conn, note_id, person.username)
                # A page has one document. One that has its own already cannot be tied to a second: saying
                # the two are the same note leaves this document in RSpace only.
                kept = 'same' if has is not None and has['rspace_id'] and has['rspace_url'] == row['rspace_url'] else 'link'
            else:
                raise notes.Forbidden('Only a page of your own notebook can be linked to your document')
            conn.execute('UPDATE rspace_held SET state = ?, choice = ?, error = NULL, decided_at = ? '
                         'WHERE username = ? AND rspace_url = ? AND rspace_id = ?', (kept, note_id, _now(), *where))
        else:
            raise ValueError('Choose link or import')
    nudge(person.username, 0)
    return kept


# --- the two sides of a conflict, to choose between -----------------------------------------------

MAX_LINES = 1500


def _words_diff(a: str, b: str) -> Tuple[List[list], List[list]]:
    """Two lines as runs of words, [text, whether the other line does not have it]."""
    left, right = a.split(), b.split()
    mine: List[list] = []
    theirs: List[list] = []

    def add(to: List[list], words: List[str], changed: bool) -> None:
        if words:
            if to and to[-1][1] == changed:
                to[-1][0] += ' ' + ' '.join(words)
            else:
                to.append([' '.join(words), changed])
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        add(mine, left[i1:i2], tag != 'equal')
        add(theirs, right[j1:j2], tag != 'equal')
    return mine, theirs


def diff_lines(here: List[str], there: List[str]) -> List[dict]:
    """
    Two texts side by side, line by line: 'same' on both sides, 'changed' (the same line, worded
    differently: its words marked), or only 'here' or only 'there'.
    """
    rows: List[dict] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, here, there, autojunk=False).get_opcodes():
        if tag == 'equal':
            rows.extend({'kind': 'same', 'here': [[line, False]], 'there': [[line, False]]} for line in here[i1:i2])
            continue
        both = min(i2 - i1, j2 - j1) if tag == 'replace' else 0
        for k in range(both):
            mine, theirs = _words_diff(here[i1 + k], there[j1 + k])
            rows.append({'kind': 'changed', 'here': mine, 'there': theirs})
        rows.extend({'kind': 'here', 'here': [[line, True]], 'there': []} for line in here[i1 + both:i2])
        rows.extend({'kind': 'there', 'here': [], 'there': [[line, True]]} for line in there[j1 + both:j2])
    return rows


def compare(person: Person, note_id: str) -> dict:
    """
    A page and its document as each reads now, side by side with what differs marked, and who changed
    each last and when: for its owner to choose between them. RSpace is asked for the document as it
    is this moment; the person is waiting, so that does not queue behind a round.
    """
    found = connection(person.username)
    with connect() as conn:
        note = conn.execute('SELECT * FROM notes WHERE id = ? AND deleted_at IS NULL', (note_id,)).fetchone()
        if note is None:
            raise notes.NotFound('Note not found')
        if note['owner'] != person.username or note['space'] != 'notebook':
            raise notes.Forbidden('Only the owner of a page sees it beside its document in RSpace')
        link = _link(conn, note_id, person.username)
    if link is None or not link['rspace_id']:
        raise notes.NotFound('This page has no document in RSpace')
    if not found['connected'] or found['url'] != link['rspace_url']:
        raise RSpaceError('Connect to RSpace first (RSpace sync…)')
    doc = Client(found['url'], found['api_key'], quick=True).get(f'/documents/{int(link["rspace_id"])}')
    walk = _Round(person.username, found)
    walk._load()
    names = walk.names
    here = _lines(walk._plain(note_id))[:MAX_LINES]
    there = _lines(doc_html(doc, found['url'])[0])[:MAX_LINES]
    title_here, title_there = notes.title_of(note, names), str(doc.get('name') or '')
    owner = doc.get('owner') if isinstance(doc.get('owner'), dict) else {}
    whose = ' '.join(str(owner.get(k) or '') for k in ('firstName', 'lastName')).strip() or str(owner.get('username') or '')
    rows = diff_lines(here, there)
    return {'here': {'title': title_here, 'by': people.shown(note['updated_by'] or note['created_by'] or note['owner'], names),
                     'at': note['updated_at']},
            'there': {'title': title_there, 'by': whose, 'at': doc.get('lastModified'), 'version': doc.get('version'),
                      'url': _doc_url(link)},
            'titles_differ': title_here != title_there,
            'same': title_here == title_there and all(r['kind'] == 'same' for r in rows),
            'only_here': trellis_only(_loads(note['content'], [])), 'only_there': link['there_only'] or '',
            'rows': rows}


def decide(person: Person, note_id: str, action: str) -> None:
    """
    What the owner of a page chooses for it: 'keep-trellis' or 'keep-rspace' for a conflict (the page
    is written over the document, or the document over the page; the other stays in that side's own
    history), 'send-again' for a page whose document was deleted there, 'retry', or 'unlink' (the
    two are left as they are and no longer kept in step).
    """
    with connect() as conn:
        note = conn.execute('SELECT * FROM notes WHERE id = ?', (note_id,)).fetchone()
        if note is None:
            raise notes.NotFound('Note not found')
        if note['owner'] != person.username or note['space'] != 'notebook':
            raise notes.Forbidden('Only the owner of a page decides how it is kept in step with RSpace')
        link = _link(conn, note_id, person.username)
        if link is None:
            raise notes.NotFound('This page has no document in RSpace')
        if action in ('keep-trellis', 'keep-rspace'):
            if link['state'] != 'conflict':
                raise ValueError('There is no conflict on this page to decide')
            if action == 'keep-trellis' and link['signed']:
                raise ValueError('Its document is signed in RSpace, which locks it there: it cannot be written over')
            if action == 'keep-trellis' and 'a form with several fields' in (link['there_only'] or ''):
                raise ValueError('Its document in RSpace is a form with several fields, which a page cannot be written into: '
                                 'keep RSpace\'s version, or stop keeping this page in step')
            _set(conn, link, force='push' if action == 'keep-trellis' else 'pull', error=None)
        elif action == 'send-again':
            if not (link['state'] == 'held' and link['hold'] == 'deleted-there'):
                raise ValueError('This page still has its document in RSpace')
            conn.execute("DELETE FROM rspace_links WHERE note_id = ? AND username = ? AND kind = 'document'",
                         (note_id, person.username))
        elif action == 'retry':
            _set(conn, link, state='waiting' if link['state'] == 'failed' else link['state'], error=None)
        elif action == 'unlink':
            _set(conn, link, state='unlinked', hold=None, force=None,
                 error='No longer kept in step with RSpace: the page and its document are each left as they are.')
        else:
            raise ValueError('Choose keep-trellis, keep-rspace, send-again, retry or unlink')
    nudge(person.username, 0)


def decide_deletions(person: Person, action: str, only: Optional[List[str]] = None) -> int:
    """
    Pages deleted here whose documents are still in RSpace (all of them, or ``only`` these): 'delete'
    the documents there too, which only RSpace's own web pages can undo, or 'keep' them there.
    """
    if action not in ('delete', 'keep'):
        raise ValueError('Choose delete or keep')
    with connect() as conn:
        rows = conn.execute("SELECT * FROM rspace_links WHERE username = ? AND kind = 'document' AND state = 'held' "
                            "AND hold = 'deleted-here'", (person.username,)).fetchall()
        rows = [r for r in rows if only is None or r['note_id'] in only]
        for link in rows:
            if action == 'delete':
                _set(conn, link, force='delete')
            else:
                _set(conn, link, state='unlinked', hold=None, force=None, error='Deleted here; its document is kept in RSpace.')
    nudge(person.username, 0)
    return len(rows)


def folders(person: Person, parent: Optional[int] = None) -> dict:
    """The folders and notebooks of the person's RSpace Workspace, under one (or at the top), to choose from."""
    found = connection(person.username)
    if not found['connected']:
        raise RSpaceError('Connect to RSpace first')
    client = Client(found['url'], found['api_key'], quick=True)     # the person is waiting for the list
    out: List[dict] = []
    for page in range(10):
        got = client.get(f'/folders/tree/{int(parent)}' if parent else '/folders/tree',
                         {'typesToInclude': 'folder,notebook', 'pageSize': PAGE_SIZE, 'pageNumber': page, 'orderBy': 'name asc'})
        records = [r for r in got.get('records') or [] if isinstance(r, dict)]
        out.extend({'id': r.get('id'), 'name': r.get('name'), 'notebook': str(r.get('type') or '').upper() == 'NOTEBOOK'}
                   for r in records if not r.get('sharedFolder') and not r.get('systemFolder'))
        if len(records) < PAGE_SIZE:
            break
    return {'folders': out}


# --- keeping it going ----------------------------------------------------------------------------

_wake = threading.Event()
_nudged: Dict[str, float] = {}
_started = False
_lock_file = None


def nudge(username: Optional[str], delay: float = NUDGE_DELAY) -> None:
    """Something of this person's changed: their round comes soon rather than at its usual time."""
    if username:
        _nudged[username] = time.time() + delay
        _wake.set()


def sync_now(username: str) -> None:
    """A round right away, beside the request that asked for it."""
    threading.Thread(target=sync_user, args=(username,), name=f'rspace-{username}', daemon=True).start()


def _loop() -> None:
    next_full = time.time() + 20
    while True:
        try:
            now = time.time()
            for username in [u for u, at in list(_nudged.items()) if at <= now]:
                _nudged.pop(username, None)
                if sync_user(username).get('running'):
                    # A round of theirs is under way (Sync now) and may be past what was just chosen
                    # or saved: another one right after it, rather than at the usual time.
                    _nudged.setdefault(username, time.time() + 5)
            if time.time() >= next_full:
                for username in connected_users():
                    sync_user(username)
                next_full = time.time() + interval()
        except Exception:                   # noqa: BLE001 - the loop goes on whatever one round did
            log.exception('The RSpace sync loop stumbled')
        wait = min([next_full] + list(_nudged.values())) - time.time()
        _wake.clear()
        _wake.wait(max(1.0, wait))


def start() -> bool:
    """
    Start the rounds, once: a thread of this process. The notebook runs as one worker; should it ever
    run as several, a lock file beside its database lets only one of them sync. RSPACE_SYNC=0 turns
    the rounds off (pages are then only synced by Sync now).
    """
    global _started, _lock_file
    if _started or os.environ.get('RSPACE_SYNC', '1') == '0':
        return False
    try:
        import fcntl
        from app import db
        _lock_file = open(db.path() + '.rspace.lock', 'w')
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass                                # no file locks here (Windows): one worker is assumed
    except OSError:
        return False                        # another worker has it
    _started = True
    threading.Thread(target=_loop, name='rspace-sync', daemon=True).start()
    return True
