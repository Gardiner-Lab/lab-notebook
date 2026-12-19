"""A notebook kept in step with its owner's RSpace, both ways: against a pretend RSpace, never a real one."""

import io
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from app import rspace
from app.db import connect

URL = 'https://lab.researchspace.com'
PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40

SETTINGS = """
CREATE TABLE IF NOT EXISTS rspace_settings (
    lab TEXT PRIMARY KEY COLLATE NOCASE, url TEXT NOT NULL, api_key TEXT NOT NULL,
    kinds TEXT NOT NULL DEFAULT '[]', options TEXT NOT NULL DEFAULT '{}', set_by TEXT,
    set_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
"""


class FakeRSpace:
    """
    RSpace's ELN API, as far as the notebook uses it, behaving as a real RSpace 2.29.1 was seen to
    (tests/test_rspace_live.py): a list of documents has no fields; a text is written out again in
    RSpace's own way on every save, scripts taken out; a write naming two or more new files fails,
    a failed create leaving an empty document behind; a field's list of files leaves pictures out;
    a deleted document answers 404 and is in no list, its deletion in the activity; a version rises
    with every write; a 429 says how long to wait in X-Rate-Limit-WaitTimeMillis.
    """

    def __init__(self):
        self.calls, self.docs, self.folders, self.files, self.activities = [], {}, {}, {}, []
        self.next, self.ticks = 100, 0
        self.keys = {'KEY-ANA': 'ana.rs', 'KEY-BEN': 'ben.rs'}
        self.homes = {'ana.rs': 1, 'ben.rs': 2}
        self.status = None          # an answer forced on every request (429)
        self.fail_creates = 0       # creates that fail with a 500, each leaving an empty document
        for user, home in self.homes.items():
            self.folders[home] = {'id': home, 'globalId': f'FL{home}', 'name': user, 'parentFolderId': None,
                                  'notebook': False, 'owner': user}

    # what a person does in RSpace itself
    def _id(self):
        self.next += 1
        return self.next

    def _now(self):
        self.ticks += 1
        return (datetime(2026, 12, 17, 9) + timedelta(seconds=self.ticks)).strftime('%Y-%m-%dT%H:%M:%S.000Z')

    def folder(self, name, parent=1, user='ana.rs', notebook=False, shared=False):
        fid = self._id()
        self.folders[fid] = {'id': fid, 'globalId': f'{"NB" if notebook else "FL"}{fid}', 'name': name,
                             'parentFolderId': parent, 'notebook': notebook, 'sharedFolder': shared, 'owner': user}
        return fid

    def doc(self, name, html, parent=1, user='ana.rs', fields=None):
        did = self._id()
        fields = fields or [{'name': 'Data', 'type': 'text', 'content': html}]
        self.docs[did] = {'id': did, 'globalId': f'SD{did}', 'name': name, 'parentFolderId': parent, 'owner': user,
                          'lastModified': self._now(), 'deleted': False, 'versions': 1, 'signed': False, 'tags': None,
                          'fields': [{'id': self._id(), **f} for f in fields]}
        return did

    def edit(self, did, html, field=0):
        d = self.docs[did]
        d['fields'][field]['content'] = html
        d['lastModified'], d['versions'] = self._now(), d['versions'] + 1

    def sign(self, did):
        self.docs[did]['signed'] = True
        self.docs[did]['lastModified'] = self._now()

    def trash(self, did):
        self.docs[did]['deleted'] = True
        self.activities.append({'username': self.docs[did]['owner'], 'action': 'DELETE', 'domain': 'RECORD', 'timestamp': self._now(),
                                'payload': {'id': f'SD{did}', 'name': self.docs[did]['name'], 'type': 'NORMAL'}})

    def restore(self, did):
        """Brought back from Deleted items, as only RSpace's web pages can: its lastModified and version as before."""
        self.docs[did]['deleted'] = False
        self.activities.append({'username': self.docs[did]['owner'], 'action': 'RESTORE', 'domain': 'RECORD', 'timestamp': self._now(),
                                'payload': {'id': f'SD{did}', 'name': self.docs[did]['name'], 'type': 'NORMAL'}})

    def gallery(self, name, data, mime='image/png'):
        fid = self._id()
        self.files[fid] = {'id': fid, 'globalId': f'GL{fid}', 'name': name, 'contentType': mime, 'data': data}
        return fid

    def image(self, fid, field=7):
        return (f'<p><img id="{field}-{fid}" class="imageDropped inlineImageThumbnail" '
                f'src="/thumbnail/data?sourceType=IMAGE&amp;sourceId={fid}&amp;sourceParentId={field}&amp;width=10" '
                f'alt="image {self.files[fid]["name"]}" width="10" height="10" /></p>&nbsp;')

    def attached(self, fid):
        return (f'<div class="attachmentDiv mceNonEditable"><a href="/Streamfile/{fid}" target="_blank">'
                f'<img class="attachmentIcon" src="/images/icons/x.png" height="32" width="32"/></a>'
                f'<p class="attachmentP"><a class="attachmentLinked" id="attachOnText_{fid}" data-type="Miscellaneous" '
                f'href="/Streamfile/{fid}" target="_blank">{self.files[fid]["name"]}</a></p>'
                f'<div class="attachmentInfoDiv" id="attachmentInfoDiv_{fid}"><img class="attachmentInfoIcon" src="/i.png"/></div></div>')

    # the API
    def _expand(self, html):
        """<fileId=N> becomes RSpace's own picture or attachment markup, and the text is written RSpace's way."""
        def put(m):
            f = self.files[int(m.group(1))]
            return self.image(f['id']) if f['contentType'].startswith('image/') else self.attached(f['id'])
        html = re.sub(r'<script\b.*?</script>', '', html or '', flags=re.S | re.I)
        html = re.sub(r'<fileId=(\d+)>', put, html)
        return re.sub(r'(</(?:p|h\d|table|tr|ul|ol|li|div)>)(?=<)', '\\1\n', html)

    def _out(self, d):
        owner = {'username': d['owner'], 'homeFolderId': self.homes[d['owner']]}
        fields = []
        for f in d['fields']:
            used = {int(i) for pair in re.findall(r'sourceId=(\d+)|attachOnText_(\d+)', f.get('content') or '') for i in pair if i}
            fields.append({**f, 'globalId': f'FD{f["id"]}', 'lastModified': d['lastModified'],
                           'files': [self._file(i) for i in sorted(used)
                                     if i in self.files and not self.files[i]['contentType'].startswith('image/')]})
        return {**{k: d[k] for k in ('id', 'globalId', 'name', 'parentFolderId', 'lastModified', 'signed', 'tags')},
                'version': d['versions'], 'owner': owner, 'fields': fields}

    def _file(self, fid):
        return {**{k: v for k, v in self.files[fid].items() if k != 'data'}, 'size': len(self.files[fid]['data'])}

    def __call__(self, method, url, headers, body=None, timeout=0):
        parts = urlparse(url)
        assert parts.scheme == 'https' and parts.netloc == 'lab.researchspace.com', url
        path, q = parts.path[len('/api/v1'):], {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append((method, path))
        if self.status:
            return self.status, {'x-rate-limit-waittimemillis': '4837'} if self.status == 429 else {}, b'{"message": "no"}'
        user = self.keys.get(headers.get('apiKey'))
        if not user:
            return 401, {}, b'{"message": "bad key"}'

        def ok(data, status=200):
            return status, {}, json.dumps(data).encode()
        sent = json.loads(body) if body and headers.get('Content-Type') == 'application/json' else {}
        mine = lambda d: d['owner'] == user and not d['deleted']
        if path == '/userDetails/whoami':
            return ok({'username': user, 'homeFolderId': self.homes[user]})
        if path == '/activity':
            assert q.get('actions') == 'DELETE,RESTORE' and re.fullmatch(r'\d{4}-\d\d-\d\d', q.get('dateFrom', ''))
            return ok({'activities': [a for a in self.activities if a['username'] == user]})
        if path == '/documents' and method == 'GET':
            docs = sorted((d for d in self.docs.values() if mine(d)), key=lambda d: d['lastModified'], reverse=True)
            size, page = int(q.get('pageSize', 20)), int(q.get('pageNumber', 0))
            if not 1 <= size <= 100:
                return 400, {}, b'{"message": "Errors detected: 1", "errors": ["pageSize: Page size must be between 1 and 100."]}'
            return ok({'totalHits': len(docs), 'documents': [
                {k: v for k, v in self._out(d).items() if k != 'fields'} for d in docs[page * size:(page + 1) * size]]})
        if path == '/documents' and method == 'POST':
            parent = sent.get('parentFolderId') or self.homes[user]
            if parent not in self.folders:
                return 404, {}, b'{"message": "no such folder"}'
            assert 'tags' not in sent
            new = len(re.findall(r'<fileId=', sent['fields'][0]['content']))
            if new > 1 or self.fail_creates:
                self.fail_creates = max(0, self.fail_creates - 1)
                self.doc(sent.get('name') or 'Untitled', '', parent, user)        # left behind, empty
                return 500, {}, b'{"message": "An error occurred on the server."}'
            did = self.doc(sent.get('name') or 'Untitled', self._expand(sent['fields'][0]['content']), parent, user)
            return ok(self._out(self.docs[did]), 201)
        m = re.fullmatch(r'/documents/(\d+)', path)
        if m:
            d = self.docs.get(int(m.group(1)))
            if not d or not mine(d):
                return 404, {}, b'{"message": "Document not found"}'
            if method == 'PUT':
                if d['signed']:
                    return 400, {}, (b'{"message": "Errors detected: 1", "errors": ["doc: Document %d is signed and cannot be altered"]}'
                                     % d['id'])
                if any(len(re.findall(r'<fileId=', new.get('content') or '')) > 1 for new in sent.get('fields') or []):
                    return 500, {}, b'{"message": "An error occurred on the server."}'
                if len(sent.get('fields') or []) not in (0, len(d['fields'])):
                    return 422, {}, b'{"message": "fields do not match the form"}'
                d['name'] = sent.get('name', d['name'])
                d['tags'] = sent.get('tags', d['tags'])         # left as they are when none are sent
                for f, new in zip(d['fields'], sent.get('fields') or []):
                    f['content'] = self._expand(new['content'])
                d['lastModified'], d['versions'] = self._now(), d['versions'] + 1
            if method == 'DELETE':
                self.trash(d['id'])
                return 204, {}, b''
            return ok(self._out(d))
        if path == '/folders' and method == 'POST':
            fid = self.folder(sent.get('name') or 'Untitled', sent.get('parentFolderId') or self.homes[user], user,
                              bool(sent.get('notebook')))
            return ok(self.folders[fid])
        m = re.fullmatch(r'/folders/(\d+)', path)
        if m:
            f = self.folders.get(int(m.group(1)))
            return ok(f) if f else (404, {}, b'{"message": "Folder not found"}')
        if path.startswith('/folders/tree'):
            parent = int(path.rsplit('/', 1)[1]) if path != '/folders/tree' else self.homes[user]
            return ok({'records': [{**f, 'type': 'NOTEBOOK' if f['notebook'] else 'FOLDER'}
                                   for f in self.folders.values() if f['parentFolderId'] == parent]})
        if path == '/files' and method == 'POST':
            head, _, rest = body.partition(b'\r\n\r\n')
            name = re.search(rb'filename="([^"]*)"', head).group(1).decode()
            mime = re.search(rb'Content-Type: (\S+)', head).group(1).decode()
            fid = self.gallery(name, rest[:rest.rindex(b'\r\n--')], mime)
            return ok({k: v for k, v in self.files[fid].items() if k != 'data'}, 201)
        m = re.fullmatch(r'/files/(\d+)', path)
        if m:
            return ok(self._file(int(m.group(1)))) if int(m.group(1)) in self.files else (404, {}, b'{}')
        m = re.fullmatch(r'/files/(\d+)/file', path)
        if m:
            return 200, {}, self.files[int(m.group(1))]['data']
        raise AssertionError(f'{method} {path}')

    def wrote(self):
        return [c for c in self.calls if c[0] in ('POST', 'PUT', 'DELETE')]


@pytest.fixture()
def rs(world, monkeypatch):
    """A pretend RSpace, and a Lab Stocks database in which ana has connected her own account for her notebook."""
    fake = FakeRSpace()
    fake.slept = []
    monkeypatch.setattr(rspace, '_send', fake)
    monkeypatch.setattr(rspace.time, 'sleep', fake.slept.append)
    rspace._left_out.clear()
    rspace._spent.clear()
    path = os.path.join(os.path.dirname(world['paths']['notebook']), 'stocks.db')
    monkeypatch.setenv('STOCKS_DATABASE_PATH', path)
    for name in ('RSPACE_HOSTS', 'RSPACE_HOURLY', 'RSPACE_DAILY'):
        monkeypatch.delenv(name, raising=False)
    fake.stocks = path
    connect_user(fake, 'ana', 'KEY-ANA')
    return fake


def connect_user(fake, who, key, url=URL, kinds=('notebook',), opts=None, lab=None):
    conn = sqlite3.connect(fake.stocks)
    conn.executescript(SETTINGS)
    conn.execute('INSERT OR REPLACE INTO rspace_settings (lab, url, api_key, kinds, options) VALUES (?, ?, ?, ?, ?)',
                 (lab or f'user:{who}', url, key, json.dumps(list(kinds)), json.dumps({'notebook': opts or {}})))
    conn.commit()
    conn.close()


def page(client, title, content=None, parent=None):
    parent = parent or client.get('/api/me').get_json()['notebook']
    r = client.post('/api/notes', json={'parent_id': parent, 'title': title,
                                        'content': content or [{'type': 'text', 'html': f'<p>{title} text</p>'}]})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['note']


def note(client, note_id):
    return client.get(f'/api/notes/{note_id}').get_json()['note']


def save(client, n, content):
    r = client.put(f'/api/notes/{n["id"]}', json={'content': content})
    assert r.status_code == 200, r.get_json()
    return r.get_json()['note']


def doc_of(fake, n):
    return fake.docs[int(n['rspace']['global_id'][2:])]


def kids(client, note_id):
    return client.get(f'/api/notes/{note_id}/children').get_json()['children']


def under(client, *titles):
    """The note found by going down the person's notebook by these titles."""
    current = {'id': client.get('/api/me').get_json()['notebook']}
    for title in titles:
        current = next(k for k in kids(client, current['id']) if k['title'] == title)
    return current


# --- who is connected ----------------------------------------------------------------------------

def test_nobody_is_connected_without_lab_stocks_or_its_table(as_user, world, monkeypatch, tmp_path):
    ana = as_user('ana')
    monkeypatch.setenv('STOCKS_DATABASE_PATH', str(tmp_path / 'missing.db'))
    assert rspace.connection('ana') == {'connected': False, 'reason': 'none'}
    assert rspace.sync_user('ana') == {'connected': False, 'reason': 'none'}
    sqlite3.connect(tmp_path / 'old.db').close()            # a Lab Stocks from before it knew RSpace
    monkeypatch.setenv('STOCKS_DATABASE_PATH', str(tmp_path / 'old.db'))
    assert rspace.connection('ana')['connected'] is False and rspace.connected_users() == []
    data = ana.get('/api/rspace').get_json()
    assert data['connected'] is False and data['reason'] == 'none' and 'api_key' not in json.dumps(data)


def test_a_labs_connection_or_the_environments_is_never_a_notebooks(as_user, rs, monkeypatch):
    ana = as_user('ana')
    page(ana, 'Mine')
    conn = sqlite3.connect(rs.stocks)
    conn.execute('DELETE FROM rspace_settings')
    conn.commit()
    conn.close()
    connect_user(rs, 'lab', 'KEY-ANA', lab='1', kinds=('notebook', 'glycerol'))
    connect_user(rs, 'lab', 'KEY-ANA', lab='Gardiner Lab', kinds=('notebook',))
    monkeypatch.setenv('RSPACE_URL', URL)
    monkeypatch.setenv('RSPACE_API_KEY', 'KEY-ANA')
    assert rspace.connection('ana')['connected'] is False and rspace.connected_users() == []
    assert rspace.sync_user('ana')['connected'] is False and rs.calls == []
    # Connected herself, but only for her stocks: still not for her notebook.
    connect_user(rs, 'ana', 'KEY-ANA', kinds=('glycerol',))
    assert rspace.connection('ana') == {'connected': False, 'reason': 'off', 'url': URL}
    assert rspace.sync_user('ana')['connected'] is False and rs.calls == []
    assert 'KEY-ANA' not in json.dumps(ana.get('/api/rspace').get_json())


def test_a_key_goes_only_to_an_allowed_https_host(as_user, rs, monkeypatch):
    ana = as_user('ana')
    page(ana, 'Mine')
    for bad in ('https://evil.example.com', 'http://lab.researchspace.com', 'https://researchspace.com.evil.org',
                'https://user:pw@lab.researchspace.com', 'https://notresearchspace.com'):
        connect_user(rs, 'ana', 'KEY-ANA', url=bad)
        assert rspace.connection('ana')['reason'] == 'host', bad
        assert rspace.sync_user('ana')['connected'] is False
        with pytest.raises(rspace.RSpaceError):
            rspace.Client(bad, 'KEY-ANA')
    assert rs.calls == []
    assert rspace.allowed('https://researchspace.com') and rspace.allowed('https://a.b.researchspace.com/')
    monkeypatch.setenv('RSPACE_HOSTS', 'rspace.uni.example')
    assert rspace.allowed('https://rspace.uni.example') and not rspace.allowed(URL)


def test_plain_http_only_to_this_machine_and_only_when_an_administrator_lists_it(as_user, rs, monkeypatch):
    local = ('http://localhost:8099', 'http://127.0.0.1:8099', 'http://[::1]:8099')
    # As installed, nothing over plain http is accepted, this machine included.
    assert not any(rspace.allowed(u) for u in local)
    connect_user(rs, 'ana', 'KEY-ANA', url='http://localhost:8099')
    assert rspace.connection('ana')['reason'] == 'host' and rspace.sync_user('ana')['connected'] is False
    # Listed by name: that very host, over http; still no other host, however it is listed.
    monkeypatch.setenv('RSPACE_HOSTS', 'researchspace.com, localhost')
    assert rspace.allowed('http://localhost:8099') and rspace.allowed('https://localhost:8099')
    assert not rspace.allowed('http://127.0.0.1:8099') and not rspace.allowed('http://[::1]:8099')
    assert not rspace.allowed('http://lab.researchspace.com') and not rspace.allowed('http://rspace.localhost')
    assert not rspace.allowed('http://localhost.evil.example') and not rspace.allowed('http://user:pw@localhost:8099')
    assert rspace.connection('ana')['connected'] is True
    monkeypatch.setenv('RSPACE_HOSTS', '127.0.0.1,[::1],internal.example')
    assert rspace.allowed('http://127.0.0.1:8099/') and rspace.allowed('http://[::1]:8099')
    assert not rspace.allowed('http://localhost:8099') and not rspace.allowed('http://internal.example')
    # A redirect from there to anywhere else, or to another scheme, is not followed.
    handler = rspace._SameHost()
    req = rspace.urllib.request.Request('http://127.0.0.1:8099/api/v1/status', headers={'apiKey': 'k'})
    for elsewhere in ('http://internal.example/api/v1/status', 'https://internal.example/x', 'https://127.0.0.1:8099/x'):
        with pytest.raises(rspace.urllib.error.HTTPError):
            handler.redirect_request(req, io.BytesIO(), 302, 'Found', {}, elsewhere)
    assert handler.redirect_request(req, io.BytesIO(), 302, 'Found', {}, 'http://127.0.0.1:8099/api/v1/status/') is not None


def test_a_redirect_to_another_host_is_not_followed():
    handler = rspace._SameHost()
    req = rspace.urllib.request.Request(f'{URL}/api/v1/status', headers={'apiKey': 'k'})
    with pytest.raises(rspace.urllib.error.HTTPError):
        handler.redirect_request(req, io.BytesIO(), 302, 'Found', {}, 'https://evil.example.com/api/v1/status')
    with pytest.raises(rspace.urllib.error.HTTPError):
        handler.redirect_request(req, io.BytesIO(), 302, 'Found', {}, 'http://lab.researchspace.com/api/v1/status')


# --- pages to documents ----------------------------------------------------------------------------

def test_a_page_becomes_a_document_in_folders_like_the_notebooks(as_user, rs):
    ana = as_user('ana')
    top = page(ana, 'Cloning')
    sub = page(ana, 'Day one', [{'type': 'text', 'html': '<h2>Plan</h2><p>Digest <b>pGFP</b></p>'}], parent=top['id'])
    report = rspace.sync_user('ana')
    assert report['made_there'] == 2 and not report['error']
    top, sub = note(ana, top['id']), note(ana, sub['id'])
    assert top['rspace']['state'] == 'ok' and top['rspace']['url'] == f'{URL}/globalId/{top["rspace"]["global_id"]}'
    d_top, d_sub = doc_of(rs, top), doc_of(rs, sub)
    assert top['rspace']['global_id'] == f'SD{d_top["id"]}'
    trellis = rs.folders[d_top['parentFolderId']]
    assert trellis['name'] == 'Trellis' and trellis['parentFolderId'] == 1
    folder = rs.folders[d_sub['parentFolderId']]
    assert folder['name'] == 'Cloning' and folder['parentFolderId'] == trellis['id']
    assert d_sub['name'] == 'Day one' and '<h2>Plan</h2>' in d_sub['fields'][0]['content']
    assert 'Trellis page:' in d_sub['fields'][0]['content']
    # Again, and again: nothing is made twice, and nothing is written.
    before = len(rs.docs), len(rs.folders), len(rs.wrote())
    assert rspace.sync_user('ana')['made_there'] == 0 and rspace.sync_user('ana')['sent'] == 0
    assert (len(rs.docs), len(rs.folders), len(rs.wrote())) == before
    assert not [k for k in kids(ana, ana.get('/api/me').get_json()['notebook']) if k['title'] == 'RSpace']


def test_a_change_here_is_a_new_version_there_and_tags_set_there_stay(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Notes')
    rspace.sync_user('ana')
    doc_of(rs, note(ana, n['id']))['tags'] = 'pcr,mouse'
    n = save(ana, note(ana, n['id']), [{'type': 'text', 'html': '<p>Second thoughts</p>'}])
    assert n['rspace']['state'] == 'waiting'
    assert rspace.sync_user('ana')['sent'] == 1
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    assert 'Second thoughts' in d['fields'][0]['content'] and d['versions'] == 2 and n['rspace']['state'] == 'ok'
    assert d['tags'] == 'pcr,mouse'
    assert len(rs.docs) == 1 and rspace.sync_user('ana')['sent'] == 0


def test_a_rich_page_goes_out_with_its_numbers_and_ticks(as_user, rs):
    ana = as_user('ana')
    rspace.remember('ana', 'https://trellis.example', 'Europe/Amsterdam')
    table = {'type': 'table', 'title': 'Mix', 'scale': {'label': 'Reactions', 'value': 2, 'base': 1},
             'columns': [{'name': 'Part', 'kind': 'text'}, {'name': 'Vol', 'kind': 'scaled', 'unit': 'µL'},
                         {'name': 'Twice', 'kind': 'formula', 'formula': '=B*2'}, {'name': 'Done', 'kind': 'check'}],
             'rows': [{'cells': ['Buffer', '5', '', True]}]}
    steps = {'type': 'steps', 'title': 'Do', 'items': [{'html': 'Mix <b>well</b>', 'done': True}, {'html': 'Spin'}]}
    text = {'type': 'text', 'html': '<p>With <a data-plasmid="p1">pGFP-35S</a> and <a data-stock="GL-C-0003">NaCl</a></p>'}
    n = page(ana, 'PCR', [table, steps, text])
    rspace.sync_user('ana')
    html = doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    assert '<td>10</td>' in html and '<td>20</td>' in html and 'Vol (µL)' in html and 'Reactions: 2' in html
    assert '☑ ana' in html and 'Mix <b>well</b>' in html and '✓ ana' in html
    assert 'href="https://trellis.example/editor/editor?open=p1"' in html and '/stocks/#chemical=GL-C-0003' in html
    assert re.search(rf'href="https://trellis\.example/(\w+/)?#note={n["id"]}"', html) and 'active tables' in html


def test_photos_and_files_go_to_the_gallery_once(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Gel day')
    r = ana.post(f'/api/notes/{n["id"]}/attachments', data={'file': [(io.BytesIO(PNG), 'gel.png'), (io.BytesIO(b'a,b\n1,2\n'), 'data.csv')]})
    photo = next(a['id'] for a in r.get_json()['attachments'] if a['filename'] == 'gel.png')
    n = save(ana, note(ana, n['id']), [{'type': 'text', 'html': f'<p>See <img data-attachment="{photo}"></p>'}])
    rspace.sync_user('ana')
    html = doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    by_name = {f['name']: f for f in rs.files.values()}
    assert by_name['gel.png']['data'] == PNG and by_name['data.csv']['data'] == b'a,b\n1,2\n'
    assert f'sourceId={by_name["gel.png"]["id"]}' in html and f'attachOnText_{by_name["data.csv"]["id"]}' in html
    # A write names one new file at most (two can fail on a real server): made without, then one write for each.
    assert [c for c in rs.wrote() if 'documents' in c[1]] == [('POST', '/documents'), ('PUT', f'/documents/{doc_of(rs, note(ana, n["id"]))["id"]}')] * 1 + [('PUT', f'/documents/{doc_of(rs, note(ana, n["id"]))["id"]}')]
    save(ana, note(ana, n['id']), [{'type': 'text', 'html': f'<p>Again <img data-attachment="{photo}"></p>'}])
    writes = len(rs.wrote())
    assert rspace.sync_user('ana')['sent'] == 1
    assert len(rs.wrote()) == writes + 1         # both files are in the document already: one write
    html = doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    assert 'Again' in html and f'sourceId={by_name["gel.png"]["id"]}' in html and f'attachOnText_{by_name["data.csv"]["id"]}' in html
    assert len(rs.files) == 2                    # sent again, the photo is the same Gallery file
    with connect() as conn:
        assert {r[0] for r in conn.execute('SELECT global_id FROM rspace_files')} == {f['globalId'] for f in rs.files.values()}


def test_an_add_on_entry_goes_out_with_its_origin_and_its_video_as_a_gallery_file(as_user, rs, world):
    """An add-on's section says where it came from, and a video playing in the page is sent as a Gallery file."""
    conn = sqlite3.connect(world['paths']['suite'])
    conn.execute('CREATE TABLE IF NOT EXISTS addons (id TEXT PRIMARY KEY, name TEXT, glyph TEXT, enabled INTEGER)')
    conn.execute("INSERT INTO addons VALUES ('trellis-cam', 'Trellis Cam', 'camera', 1)")
    conn.commit()
    conn.close()
    ana = as_user('ana')
    n = page(ana, 'Timelapse')
    cam = as_user('ana')
    cam.environ_base['HTTP_X_SUITE_ADDON'] = 'trellis-cam'
    mp4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 200
    entry = {'title': 'Nights 3 to 9', 'target': {'note': n['id']},
             'files': [{'name': 'preview.mp4', 'role': 'video'}]}
    r = cam.post('/api/addons/entries', data={'entry': json.dumps(entry), 'file': [(io.BytesIO(mp4), 'preview.mp4')]},
                 content_type='multipart/form-data')
    assert r.status_code == 201, r.get_json()
    assert '<video' in json.dumps(note(ana, n['id'])['content'])
    rspace.sync_user('ana')
    html = doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    video = next(f for f in rs.files.values() if f['name'] == 'preview.mp4')
    assert video['data'] == mp4
    assert 'From Trellis Cam (add-on)' in html and 'Nights 3 to 9' in html
    assert f'attachOnText_{video["id"]}' in html and '<video' not in html


# --- documents to pages ----------------------------------------------------------------------------

def test_a_document_becomes_a_page_under_rspace_in_its_folders(as_user, rs):
    ana = as_user('ana')
    book = rs.folder('Thesis', notebook=True, parent=rs.folder('Projects'))
    did = rs.doc('Entry 1', '<p>Hello <strong>there</strong></p><table><tr><th>A</th><th>B</th><th>C</th></tr>'
                            '<tr><td>1</td><td>2</td><td>3</td></tr></table>', parent=book)
    report = rspace.sync_user('ana')
    assert report['made_here'] == 1 and report['made_there'] == 0
    found = under(ana, 'RSpace', 'Projects', 'Thesis', 'Entry 1')
    n = note(ana, found['id'])
    assert [b['type'] for b in n['content']] == ['text', 'table'] and 'Hello <strong>there</strong>' in n['content'][0]['html']
    assert n['rspace']['state'] == 'ok' and n['rspace']['origin'] == 'rspace' and n['rspace']['global_id'] == f'SD{did}'
    history = ana.get(f'/api/notes/{n["id"]}/revisions').get_json()['revisions']
    assert history[0]['kind'] == 'rspace' and f'SD{did}' in history[0]['note']
    with connect() as conn:
        assert {r[0] for r in conn.execute("SELECT global_id FROM rspace_links WHERE kind = 'folder' AND global_id IS NOT NULL")} \
            == {f'NB{book}', f'FL{rs.folders[book]["parentFolderId"]}'}
    # Run again: the same page, the folders made once, and nothing sent back to RSpace.
    rs.doc('Entry 2', '<p>More</p>', parent=book)
    rspace.sync_user('ana')
    rspace.sync_user('ana')
    assert [k['title'] for k in kids(ana, under(ana, 'RSpace', 'Projects', 'Thesis')['id'])] == ['Entry 1', 'Entry 2']
    assert len(kids(ana, under(ana, 'RSpace')['id'])) == 1 and len(rs.docs) == 2 and rs.wrote() == []


def test_a_change_there_is_a_new_version_here_that_says_so(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Plain')
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    rs.edit(d['id'], d['fields'][0]['content'].replace('Plain text', 'Plain text, improved in RSpace'))
    writes = len(rs.wrote())
    assert rspace.sync_user('ana')['taken'] == 1
    after = note(ana, n['id'])
    assert 'improved in RSpace' in after['content'][0]['html'] and 'Trellis page' not in after['content'][0]['html']
    assert after['revision'] == n['revision'] + 1 and after['rspace']['state'] == 'ok'
    history = ana.get(f'/api/notes/{n["id"]}/revisions').get_json()['revisions']
    assert history[0]['kind'] == 'rspace' and 'from RSpace' in history[0]['note'] and history[1]['kind'] == 'created'
    # No ping-pong: what came from RSpace is not sent back to it.
    assert rspace.sync_user('ana')['sent'] == 0 and len(rs.wrote()) == writes


def test_rspace_writing_the_same_text_its_own_way_is_no_change(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Plain')
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    rs.edit(d['id'], d['fields'][0]['content'].replace('<p>', '<p style="margin: 0" class="x">\n  ').replace('</p>', '&nbsp;</p>\n'))
    report = rspace.sync_user('ana')
    assert report['taken'] == 0 and report['conflicts'] == 0 and note(ana, n['id'])['revision'] == n['revision']


def test_what_comes_from_rspace_is_cleaned(as_user, rs):
    ana = as_user('ana')
    rs.doc('Nasty', '<p onclick="steal()">Fine <script>alert(1)</script><img src="x" onerror="alert(2)">'
                    '<a href="javascript:alert(3)">link</a><iframe src="https://evil.example"></iframe>'
                    '<img src="https://evil.example/track.png"><style>p{}</style></p>')
    rspace.sync_user('ana')
    n = note(ana, under(ana, 'RSpace', 'Nasty')['id'])
    stored = json.dumps(n['content'])
    for bad in ('script', 'onclick', 'onerror', 'javascript:', 'iframe', 'alert', '<img', 'style'):
        assert bad not in stored, bad
    assert 'Fine' in stored


def test_pictures_and_files_of_a_document_are_fetched_and_attached(as_user, rs):
    ana = as_user('ana')
    photo, sheet = rs.gallery('blot.png', PNG), rs.gallery('counts.xlsx', b'PK-not-really', 'application/vnd.ms-excel')
    did = rs.doc('Blot', f'<p>Result:</p>{rs.image(photo)}{rs.attached(sheet)}')
    rspace.sync_user('ana')
    n = note(ana, under(ana, 'RSpace', 'Blot')['id'])
    files = {a['filename']: a for a in n['attachments']}
    assert set(files) == {'blot.png', 'counts.xlsx'} and files['blot.png']['image']
    html = n['content'][0]['html']
    assert f'<img data-attachment="{files["blot.png"]["id"]}"' in html
    assert f'<a data-attachment="{files["counts.xlsx"]["id"]}"' in html and 'attachmentIcon' not in html
    assert ana.get(f'/api/attachments/{files["blot.png"]["id"]}').data == PNG
    # Changed there: the same attachments, not fetched or attached again.
    rs.edit(did, f'<p>Result, checked:</p>{rs.image(photo)}{rs.attached(sheet)}')
    fetched = len([c for c in rs.calls if c[1].endswith('/file')])
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    assert len(n['attachments']) == 2 and len([c for c in rs.calls if c[1].endswith('/file')]) == fetched
    # Changed here: sent back with the Gallery files it came with, none uploaded anew.
    save(ana, n, [{'type': 'text', 'html': n['content'][0]['html'].replace('checked', 'checked twice')}])
    assert rspace.sync_user('ana')['sent'] == 1
    assert len(rs.files) == 2 and f'sourceId={photo}' in rs.docs[did]['fields'][0]['content']
    assert 'Trellis page' not in rs.docs[did]['fields'][0]['content']


def test_a_form_with_several_fields_becomes_headed_sections_and_is_not_written_back(as_user, rs):
    ana = as_user('ana')
    did = rs.doc('Experiment', '', fields=[{'name': 'Objective', 'type': 'text', 'content': '<p>Find it</p>'},
                                           {'name': 'Date', 'type': 'date', 'content': '2026-12-01'},
                                           {'name': 'Method', 'type': 'text', 'content': '<p>Look</p>'}])
    rspace.sync_user('ana')
    n = note(ana, under(ana, 'RSpace', 'Experiment')['id'])
    html = n['content'][0]['html']
    assert html.index('<h2>Objective</h2>') < html.index('Find it') < html.index('<h2>Date</h2>') < html.index('2026-12-01') \
        < html.index('<h2>Method</h2>') < html.index('Look')
    assert 'a form with several fields' in n['rspace']['there_only']
    save(ana, n, [{'type': 'text', 'html': html.replace('Look', 'Look harder')}])
    assert rspace.sync_user('ana')['conflicts'] == 1 and [c for c in rs.wrote() if c[0] == 'PUT'] == []
    n = note(ana, n['id'])
    assert n['rspace']['state'] == 'conflict' and 'form with several fields' in n['rspace']['error']
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-trellis'}).status_code == 400
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-rspace'}).status_code == 200
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    assert 'Look harder' not in n['content'][0]['html'] and n['rspace']['state'] == 'ok'
    assert rs.docs[did]['fields'][2]['content'] == '<p>Look</p>'


def test_what_only_rspace_holds_is_named_and_not_written_over(as_user, rs):
    ana = as_user('ana')
    did = rs.doc('Sketchy', '<p>Before</p><p><img id="55" class="sketch" src="/image/getImageSketch/55/1" alt="user sketch" /></p>')
    rspace.sync_user('ana')
    n = note(ana, under(ana, 'RSpace', 'Sketchy')['id'])
    assert '[a sketch, in RSpace]' in n['content'][0]['html'] and f'{URL}/globalId/SD{did}' in n['content'][0]['html']
    save(ana, n, [{'type': 'text', 'html': '<p>Before and after</p>'}])
    assert rspace.sync_user('ana')['conflicts'] == 1
    assert 'sketches' in note(ana, n['id'])['rspace']['error'] and 'getImageSketch' in rs.docs[did]['fields'][0]['content']


# --- both changed, and pages RSpace cannot hold -------------------------------------------------------------

def _conflict(ana, rs):
    n = page(ana, 'Both')
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    rs.edit(d['id'], '<p>RSpace says this</p>')
    n = save(ana, n, [{'type': 'text', 'html': '<p>Trellis says that</p>'}])
    report = rspace.sync_user('ana')
    assert report['conflicts'] == 1 and report['sent'] == 0 and report['taken'] == 0
    n = note(ana, n['id'])
    assert n['rspace']['state'] == 'conflict' and 'both' in n['rspace']['error'].lower()
    assert 'Trellis says that' in n['content'][0]['html'] and d['fields'][0]['content'] == '<p>RSpace says this</p>'
    # It stays as it is, round after round, until its owner decides.
    rspace.sync_user('ana')
    assert note(ana, n['id'])['rspace']['state'] == 'conflict' and d['fields'][0]['content'] == '<p>RSpace says this</p>'
    assert [a['note'] for a in ana.get('/api/rspace').get_json()['attention']] == [n['id']]
    return n, d


def test_a_conflict_is_held_then_trellis_kept(as_user, rs):
    ana = as_user('ana')
    n, d = _conflict(ana, rs)
    assert as_user('ben').post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-trellis'}).status_code in (403, 404)
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-trellis'}).status_code == 200
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    assert 'Trellis says that' in d['fields'][0]['content'] and 'Trellis says that' in n['content'][0]['html']
    assert n['rspace']['state'] == 'ok' and d['versions'] == 3          # RSpace's own history keeps what it said
    assert rspace.sync_user('ana')['sent'] == 0


def test_a_conflict_is_held_then_rspace_kept(as_user, rs):
    ana = as_user('ana')
    n, d = _conflict(ana, rs)
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-rspace'}).status_code == 200
    rspace.sync_user('ana')
    after = note(ana, n['id'])
    assert 'RSpace says this' in after['content'][0]['html'] and after['rspace']['state'] == 'ok'
    assert d['fields'][0]['content'] == '<p>RSpace says this</p>' and d['versions'] == 2
    # What Trellis said is still in the page's history.
    history = ana.get(f'/api/notes/{n["id"]}/revisions').get_json()['revisions']
    old = ana.get(f'/api/notes/{n["id"]}/revisions/{history[1]["number"]}').get_json()['revision']
    assert history[0]['kind'] == 'rspace' and 'Trellis says that' in old['content'][0]['html']


def test_an_active_table_is_never_flattened_by_an_edit_in_rspace(as_user, rs):
    ana = as_user('ana')
    table = {'type': 'table', 'title': 'Mix', 'scale': None,
             'columns': [{'name': 'Vol', 'kind': 'number'}, {'name': 'Twice', 'kind': 'formula', 'formula': '=A*2'}],
             'rows': [{'cells': ['5', '']}]}
    n = page(ana, 'Active', [table])
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    rs.edit(d['id'], d['fields'][0]['content'].replace('<td>10</td>', '<td>99</td>'))
    report = rspace.sync_user('ana')
    assert report['conflicts'] == 1 and report['taken'] == 0
    after = note(ana, n['id'])
    assert after['content'] == n['content'] and after['revision'] == n['revision']
    assert after['rspace']['state'] == 'conflict' and 'active tables' in after['rspace']['error']
    # Keeping Trellis's writes the table's own numbers back over the edit.
    ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-trellis'})
    rspace.sync_user('ana')
    assert '<td>10</td>' in d['fields'][0]['content'] and note(ana, n['id'])['content'] == n['content']


def test_a_signed_document_is_never_written_to(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Signed off')
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    rs.sign(d['id'])
    report = rspace.sync_user('ana')
    assert report['held'] == 0 and report['failed'] == 0
    n = note(ana, n['id'])
    assert n['rspace']['signed'] and n['rspace']['state'] == 'ok' and n['rspace']['url']
    save(ana, n, [{'type': 'text', 'html': '<p>An afterthought</p>'}])
    report = rspace.sync_user('ana')
    assert report['held'] == 1 and report['failed'] == 0 and report['sent'] == 0
    held = note(ana, n['id'])['rspace']
    assert held['state'] == 'held' and held['hold'] == 'signed' and 'signed in RSpace' in held['error']
    assert not [c for c in rs.wrote() if c[0] == 'PUT'] and 'afterthought' not in d['fields'][0]['content']
    # Round after round it stays held: no write is tried, and it is not a failure.
    writes = len(rs.wrote())
    assert rspace.sync_user('ana')['failed'] == 0 and len(rs.wrote()) == writes
    assert note(ana, n['id'])['rspace']['state'] == 'held'
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-trellis'}).status_code == 400


def test_a_document_signed_unnoticed_is_held_when_the_write_is_refused(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Signed quietly')
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    doc_of(rs, n)['signed'] = True              # signed, without RSpace counting it a change
    save(ana, n, [{'type': 'text', 'html': '<p>An afterthought</p>'}])
    report = rspace.sync_user('ana')
    assert report['held'] == 1 and report['failed'] == 0
    assert note(ana, n['id'])['rspace']['hold'] == 'signed'
    writes = len(rs.wrote())
    rspace.sync_user('ana')
    assert len(rs.wrote()) == writes


# --- deleted ------------------------------------------------------------------------------------------

def test_a_document_deleted_there_holds_its_page(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Kept')
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    first = doc_of(rs, n)
    rs.trash(first['id'])
    assert rspace.sync_user('ana')['held'] == 1
    held = note(ana, n['id'])
    assert held['rspace']['state'] == 'held' and held['rspace']['hold'] == 'deleted-there' and held['content'] == n['content']
    # Held: a change here is not sent, and no new document appears on its own.
    save(ana, held, [{'type': 'text', 'html': '<p>Still writing</p>'}])
    report = rspace.sync_user('ana')
    assert report['sent'] == 0 and report['made_there'] == 0 and len(rs.docs) == 1
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'send-again'}).status_code == 200
    assert rspace.sync_user('ana')['made_there'] == 1
    again = note(ana, n['id'])
    assert again['rspace']['state'] == 'ok' and doc_of(rs, again)['id'] != first['id']
    assert 'Still writing' in doc_of(rs, again)['fields'][0]['content']


def test_a_document_brought_back_in_rspace_is_in_step_again(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Back')
    rspace.sync_user('ana')
    d = doc_of(rs, note(ana, n['id']))
    rs.trash(d['id'])
    assert rspace.sync_user('ana')['held'] == 1
    rs.restore(d['id'])
    report = rspace.sync_user('ana')
    assert report['held'] == 0 and report['made_there'] == 0 and note(ana, n['id'])['rspace']['state'] == 'ok'
    save(ana, note(ana, n['id']), [{'type': 'text', 'html': '<p>On it goes</p>'}])
    assert rspace.sync_user('ana')['sent'] == 1 and 'On it goes' in d['fields'][0]['content'] and len(rs.docs) == 1


def test_a_document_that_answers_404_holds_its_page(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Out of sight')
    rspace.sync_user('ana')
    d = doc_of(rs, note(ana, n['id']))
    d['deleted'] = True                         # gone, or no longer this account's to see, with nothing in the activity
    save(ana, note(ana, n['id']), [{'type': 'text', 'html': '<p>More</p>'}])
    report = rspace.sync_user('ana')
    assert report['held'] == 1 and report['failed'] == 0 and report['made_there'] == 0
    held = note(ana, n['id'])
    assert held['rspace']['hold'] == 'deleted-there' and 'More' in held['content'][0]['html']


def test_a_page_deleted_here_leaves_its_document_until_its_owner_says(as_user, rs):
    ana = as_user('ana')
    n, other = page(ana, 'Going'), page(ana, 'Staying there')
    rspace.sync_user('ana')
    d, d2 = doc_of(rs, note(ana, n['id'])), doc_of(rs, note(ana, other['id']))
    assert ana.delete(f'/api/notes/{n["id"]}').status_code == 200 and ana.delete(f'/api/notes/{other["id"]}').status_code == 200
    writes = len(rs.wrote())
    report = rspace.sync_user('ana')
    # RSpace's API cannot bring a deleted document back, so nothing is deleted there on its own.
    assert report['deleted_there'] == 0 and report['held'] == 2 and len(rs.wrote()) == writes and not d['deleted']
    data = ana.get('/api/rspace').get_json()
    assert data['deletions'] == 2 and {a['title'] for a in data['attention'] if a['deleted']} == {'Going', 'Staying there'}
    report = rspace.sync_user('ana')
    assert report['held'] == 0 and report['made_here'] == 0          # nor is its document brought in as a new page
    # One of them is to go there too, the other to stay.
    assert as_user('ben').post('/api/rspace/deletions', json={'action': 'delete'}).get_json() == {'pages': 0}
    assert ana.post('/api/rspace/deletions', json={'action': 'delete', 'notes': [n['id']]}).get_json() == {'pages': 1}
    assert ana.post('/api/rspace/deletions', json={'action': 'keep', 'notes': [other['id']]}).get_json() == {'pages': 1}
    assert rspace.sync_user('ana')['deleted_there'] == 1 and d['deleted'] and not d2['deleted']
    assert ana.get('/api/rspace').get_json()['deletions'] == 0
    report = rspace.sync_user('ana')
    assert report['held'] == 0 and report['made_here'] == 0 and report['deleted_there'] == 0
    # Brought back here: the one whose document was deleted goes as a new document.
    assert ana.post(f'/api/deleted/{n["id"]}/restore').status_code == 200
    assert rspace.sync_user('ana')['made_there'] == 1 and not doc_of(rs, note(ana, n['id']))['deleted']
    assert doc_of(rs, note(ana, n['id']))['id'] != d['id']


def test_a_page_brought_back_before_its_owner_chose_is_in_step_again(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Second thoughts')
    rspace.sync_user('ana')
    d = doc_of(rs, note(ana, n['id']))
    ana.delete(f'/api/notes/{n["id"]}')
    rspace.sync_user('ana')
    assert ana.post(f'/api/deleted/{n["id"]}/restore').status_code == 200
    report = rspace.sync_user('ana')
    assert report['made_there'] == 0 and note(ana, n['id'])['rspace']['state'] == 'ok' and doc_of(rs, note(ana, n['id'])) is d


def test_a_failed_create_does_not_leave_two_documents(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Once')
    rs.fail_creates = 1                         # RSpace answers 500, yet leaves an empty document behind
    report = rspace.sync_user('ana')
    assert report['made_there'] == 1 and report['failed'] == 0
    assert len(rs.docs) == 1 and 'Once text' in doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    assert rspace.sync_user('ana')['made_there'] == 0 and len(rs.docs) == 1


def test_a_document_half_sent_is_finished_not_made_again(as_user, rs, monkeypatch):
    ana = as_user('ana')
    n = page(ana, 'Gel day')
    ana.post(f'/api/notes/{n["id"]}/attachments', data={'file': [(io.BytesIO(PNG), 'gel.png'), (io.BytesIO(b'a,b\n'), 'data.csv')]})
    real, puts = rs.__call__, []

    def flaky(method, url, headers, body=None, timeout=0):
        if method == 'PUT':
            puts.append(url)
            if len(puts) == 2:
                return 500, {}, b'{"message": "An error occurred on the server."}'
        return real(method, url, headers, body, timeout)
    monkeypatch.setattr(rspace, '_send', flaky)
    assert rspace.sync_user('ana')['failed'] == 1
    half = note(ana, n['id'])['rspace']
    assert half['state'] == 'failed' and half['url'] and len(rs.docs) == 1
    assert 'still being sent' in doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    report = rspace.sync_user('ana')
    html = doc_of(rs, note(ana, n['id']))['fields'][0]['content']
    assert report['failed'] == 0 and len(rs.docs) == 1 and len(rs.files) == 2
    assert 'still being sent' not in html and 'imageDropped' in html and 'attachOnText_' in html
    assert note(ana, n['id'])['rspace']['state'] == 'ok'


# --- whose pages ------------------------------------------------------------------------------------------

def test_only_a_persons_own_pages_go_to_their_rspace(as_user, rs):
    ana, ben = as_user('ana'), as_user('ben')
    mine = page(ana, 'Ana writes')
    bens = page(ben, 'Ben writes')
    assert ben.post(f'/api/notes/{bens["id"]}/shares', json={'target_type': 'person', 'target': 'ana'}).status_code in (200, 201)
    assert ana.get(f'/api/notes/{bens["id"]}').status_code == 200          # shared with ana to work on
    rs.doc('Of Ben', '<p>Ben\'s own</p>', parent=2, user='ben.rs')
    shared = rs.folder('Shared', shared=True)
    rs.doc('In Shared', '<p>Shared with ana</p>', parent=shared)
    rspace.sync_user('ana')
    assert [d['name'] for d in rs.docs.values() if d['owner'] == 'ana.rs' and d['name'] != 'In Shared'] == ['Ana writes']
    assert not any('Ben writes' in json.dumps(d) for d in rs.docs.values())
    assert note(ben, bens['id'])['rspace'] is None and note(ana, mine['id'])['rspace']['state'] == 'ok'
    assert not [k for k in kids(ana, ana.get('/api/me').get_json()['notebook']) if k['title'] == 'RSpace']
    # Ben is not connected: nothing of his is synced by anyone's round.
    assert rspace.connected_users() == ['ana'] and rspace.sync_user('ben') == {'connected': False, 'reason': 'none'}
    # Once he connects his own account, his page goes to his RSpace, and his document comes to him.
    connect_user(rs, 'ben', 'KEY-BEN')
    rspace.sync_user('ben')
    assert [d['name'] for d in rs.docs.values() if d['owner'] == 'ben.rs'] == ['Of Ben', 'Ben writes']
    assert under(ben, 'RSpace', 'Of Ben') and note(ben, bens['id'])['rspace']['state'] == 'ok'


def test_the_protocol_library_stays_out(as_user, rs):
    ana = as_user('ana')
    library = ana.get('/api/me').get_json()['library']
    r = ana.post('/api/notes', json={'parent_id': library, 'title': 'Lab protocol', 'type': 'protocol',
                                     'content': [{'type': 'steps', 'items': [{'html': 'Step'}]}]})
    assert r.status_code == 201
    rspace.sync_user('ana')
    assert rs.docs == {}


# --- what is synced ----------------------------------------------------------------------------------------

def test_only_the_chosen_pages_and_folders(as_user, rs):
    ana = as_user('ana')
    chosen, other = page(ana, 'Chosen'), page(ana, 'Other')
    below = page(ana, 'Below', parent=chosen['id'])
    wanted, unwanted = rs.folder('Wanted'), rs.folder('Unwanted')
    rs.doc('In', '<p>in</p>', parent=rs.folder('Deeper', parent=wanted))
    rs.doc('Out', '<p>out</p>', parent=unwanted)
    connect_user(rs, 'ana', 'KEY-ANA', opts={'out': 'pages', 'out_pages': [chosen['id']], 'in': 'folders', 'in_folders': [wanted]})
    rspace.sync_user('ana')
    assert sorted(d['name'] for d in rs.docs.values()) == ['Below', 'Chosen', 'In', 'Out']
    assert note(ana, other['id'])['rspace'] is None and note(ana, below['id'])['rspace']['state'] == 'ok'
    assert [k['title'] for k in kids(ana, under(ana, 'RSpace')['id'])] == ['Wanted']
    connect_user(rs, 'ana', 'KEY-ANA', opts={'out': 'none', 'in': 'none'})
    rs.doc('Later', '<p>later</p>')
    page(ana, 'Later here')
    report = rspace.sync_user('ana')
    assert report['made_there'] == 0 and report['made_here'] == 0
    connect_user(rs, 'ana', 'KEY-ANA', opts={'paused': True})
    assert rspace.sync_user('ana') == {'connected': True, 'paused': True}
    listed = ana.get('/api/rspace/folders').get_json()['folders']
    assert {f['name'] for f in listed} >= {'Wanted', 'Unwanted', 'Trellis'}


# --- when RSpace says no, or not so fast ---------------------------------------------------------------------------

def test_a_refused_key_stops_the_round_and_says_to_connect_again(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Waiting')
    connect_user(rs, 'ana', 'OLD-KEY')
    report = rspace.sync_user('ana')
    assert 'Connect to RSpace again' in report['error'] and rs.calls == [('GET', '/userDetails/whoami')]
    data = ana.get('/api/rspace').get_json()
    assert data['connected'] and 'Connect to RSpace again' in data['error'] and note(ana, n['id'])['rspace'] is None
    connect_user(rs, 'ana', 'KEY-ANA')
    assert rspace.sync_user('ana')['made_there'] == 1 and ana.get('/api/rspace').get_json()['error'] is None


def test_asked_to_slow_down_the_rounds_wait(as_user, rs):
    ana = as_user('ana')
    page(ana, 'Waiting')
    rs.status = 429
    assert 'fewer requests' in rspace.sync_user('ana')['error'] and len(rs.calls) == 2      # tried once more, then left
    rs.status = None
    assert rspace.sync_user('ana') == {'connected': True, 'waiting': True} and len(rs.calls) == 2
    with connect() as conn:
        conn.execute('UPDATE rspace_state SET busy_until = 0')
    assert rspace.sync_user('ana')['made_there'] == 1


def test_requests_are_spaced_and_a_first_sync_carries_on_over_rounds(as_user, rs, monkeypatch):
    ana = as_user('ana')
    for i in range(8):
        page(ana, f'Page {i}')
    monkeypatch.setenv('RSPACE_HOURLY', '10')
    report = rspace.sync_user('ana')
    # whoami, activity, the list, the Trellis folder: six requests left for documents this hour.
    assert len(rs.calls) == 10 and len(rs.docs) == 6
    assert 'requests an hour' in report['error'] and not [d for d in rs.docs.values() if d['deleted']]
    assert all(gap > 0.9 for gap in rs.slept) and len(rs.slept) == 9          # a second between requests
    data = ana.get('/api/rspace').get_json()
    assert data['to_send'] == 2 and data['resumes_at'] and data['counts'] == {'ok': 6}
    assert rspace.sync_user('ana') == {'connected': True, 'waiting': True} and len(rs.calls) == 10
    # The hour over: it goes on from where it stopped, and nothing is made twice.
    monkeypatch.setenv('RSPACE_HOURLY', '600')
    with connect() as conn:
        conn.execute('UPDATE rspace_state SET busy_until = 0')
    assert rspace.sync_user('ana')['made_there'] == 2
    assert sorted(d['name'] for d in rs.docs.values()) == [f'Page {i}' for i in range(8)]
    assert ana.get('/api/rspace').get_json()['to_send'] == 0


def test_a_failure_on_one_page_is_kept_shown_and_tried_again(as_user, rs, monkeypatch):
    ana = as_user('ana')
    good, bad = page(ana, 'Good'), page(ana, 'Bad')

    def broken(method, url, headers, body=None, timeout=0):
        if method == 'POST' and url.endswith('/documents') and b'"Bad"' in body:
            return 500, {}, b'{"message": "Something went wrong"}'
        return rs(method, url, headers, body, timeout)
    monkeypatch.setattr(rspace, '_send', broken)
    report = rspace.sync_user('ana')
    assert report['failed'] == 1 and report['made_there'] == 1
    state = note(ana, bad['id'])['rspace']
    assert state['state'] == 'failed' and 'Something went wrong' in state['error'] and note(ana, good['id'])['rspace']['state'] == 'ok'
    monkeypatch.setattr(rspace, '_send', rs)
    assert rspace.sync_user('ana')['made_there'] == 1 and note(ana, bad['id'])['rspace']['state'] == 'ok'
    assert sorted(d['name'] for d in rs.docs.values()) == ['Bad', 'Good']


def test_another_accounts_key_is_noticed(as_user, rs):
    ana = as_user('ana')
    page(ana, 'Mine')
    rspace.sync_user('ana')
    connect_user(rs, 'ana', 'KEY-BEN')
    assert 'another RSpace account' in rspace.sync_user('ana')['error']
    assert [d['owner'] for d in rs.docs.values()] == ['ana.rs']


# --- nothing is here twice ----------------------------------------------------------------------------

def held(conn_user):
    return conn_user.get('/api/rspace').get_json()['asked']


def titles(client):
    """The titles of everything in the person's notebook, top down."""
    found, todo = [], [client.get('/api/me').get_json()['notebook']]
    while todo:
        for k in kids(client, todo.pop(0)):
            found.append(k['title'])
            todo.append(k['id'])
    return sorted(found)


def test_a_document_that_is_a_page_here_is_tied_to_it_and_not_copied(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'PCR mix', [{'type': 'text', 'html': '<p>Hello <b>there</b></p><ul><li>one</li><li>two</li></ul>'}])
    # The same thing in RSpace, as RSpace writes it: other capitals and spacing in its name, its own markup.
    did = rs.doc('  pcr   MIX ', '<p class="x">Hello <strong>there</strong></p>\n<ul>\n<li>one</li>\n<li>two</li>\n</ul>\n<p>&nbsp;</p>')
    report = rspace.sync_user('ana')
    assert report['linked'] == 1 and report['made_here'] == 0 and report['made_there'] == 0 and report['asked'] == 0
    assert rs.wrote() == [] and titles(ana) == ['PCR mix']             # no copy here, and nothing written there
    state = note(ana, n['id'])['rspace']
    assert state['state'] == 'ok' and state['matched'] == 'same' and state['global_id'] == f'SD{did}'
    data = ana.get('/api/rspace').get_json()
    assert data['linked_here'] == 1 and data['brought_in'] == 0 and data['asked'] == [] and data['last']['linked'] == 1
    # From now on they are kept in step like any other pair, both ways, and there is still one of each.
    rs.edit(did, '<p>Hello <strong>there</strong>, changed in RSpace</p>')
    assert rspace.sync_user('ana')['taken'] == 1 and 'changed in RSpace' in note(ana, n['id'])['content'][0]['html']
    save(ana, note(ana, n['id']), [{'type': 'text', 'html': '<p>Changed here</p>'}])
    assert rspace.sync_user('ana')['sent'] == 1 and 'Changed here' in rs.docs[did]['fields'][0]['content']
    assert len(rs.docs) == 1 and titles(ana) == ['PCR mix']


def test_a_document_that_names_its_page_is_tied_to_it_again(as_user, rs):
    ana = as_user('ana')
    ana.get('/api/rspace?origin=https://trellis.example&tz=Europe/Amsterdam')
    same, moved = page(ana, 'Kept'), page(ana, 'Moved on')
    rspace.sync_user('ana')
    assert f'#note={same["id"]}' in doc_of(rs, note(ana, same['id']))['fields'][0]['content']      # its line says which page
    # The ties are lost (a notebook put back from a backup, say), and one page was renamed and rewritten since.
    with connect() as conn:
        conn.execute("DELETE FROM rspace_links WHERE kind = 'document'")
        conn.execute('UPDATE rspace_state SET seen_until = NULL')
    ana.put(f'/api/notes/{moved["id"]}', json={'title': 'Renamed here', 'content': [{'type': 'text', 'html': '<p>Other words</p>'}]})
    before = {d['id']: json.dumps(d['fields']) for d in rs.docs.values()}
    rs.calls.clear()
    report = rspace.sync_user('ana')
    assert report['linked'] == 2 and report['made_here'] == 0 and report['made_there'] == 0 and report['conflicts'] == 1
    assert rs.wrote() == [] and {d['id']: json.dumps(d['fields']) for d in rs.docs.values()} == before
    assert sorted(t for t in titles(ana) if 'Kept' in t or 'Renamed' in t or 'Moved' in t) == ['Kept', 'Renamed here']
    assert note(ana, same['id'])['rspace']['state'] == 'ok' and note(ana, same['id'])['rspace']['matched'] == 'mark'
    # The one that reads differently is the same page, but nobody's text is written over until its owner says.
    state = note(ana, moved['id'])['rspace']
    assert state['state'] == 'conflict' and 'read differently' in state['error']
    assert 'Other words' in note(ana, moved['id'])['content'][0]['html']
    assert ana.post(f'/api/notes/{moved["id"]}/rspace', json={'action': 'keep-trellis'}).status_code == 200
    assert rspace.sync_user('ana')['sent'] == 1 and 'Other words' in doc_of(rs, note(ana, moved['id']))['fields'][0]['content']
    assert len(rs.docs) == 2


def test_the_same_title_with_other_words_is_held_until_its_owner_says(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Gel recipe', [{'type': 'text', 'html': '<p>1% agarose in TAE</p>'}])
    did = rs.doc('gel  Recipe', '<p>2% agarose in TBE</p>')
    report = rspace.sync_user('ana')
    # Neither brought in, nor tied, nor is the page sent to RSpace as a second document.
    assert report['asked'] == 1 and report['linked'] == 0 and report['made_here'] == 0 and report['made_there'] == 0
    assert rs.wrote() == [] and titles(ana) == ['Gel recipe'] and note(ana, n['id'])['rspace'] is None
    asked = held(ana)
    assert [(a['doc'], a['name'], a['state']) for a in asked] == [(did, 'gel  Recipe', 'held')]
    assert [(c['note'], c['title'], c['protocol']) for c in asked[0]['candidates']] == [(n['id'], 'Gel recipe', False)]
    assert asked[0]['url'].endswith(f'/globalId/SD{did}') and ana.get('/api/rspace').get_json()['to_send'] == 0
    # It waits, round after round, without RSpace being asked for it again.
    rs.calls.clear()
    assert rspace.sync_user('ana')['asked'] == 0 and ('GET', f'/documents/{did}') not in rs.calls
    assert len(held(ana)) == 1 and rs.wrote() == [] and titles(ana) == ['Gel recipe']
    # "Same page": tied, and as the two read differently that is a conflict; nothing is written over on its own.
    r = ana.post(f'/api/rspace/held/{did}', json={'action': 'link'})
    assert r.status_code == 200 and r.get_json() == {'kept': 'link'}
    report = rspace.sync_user('ana')
    assert report['linked'] == 1 and report['conflicts'] == 1 and report['made_here'] == 0 and rs.wrote() == []
    state = note(ana, n['id'])['rspace']
    assert state['state'] == 'conflict' and state['matched'] == 'chosen' and state['global_id'] == f'SD{did}'
    assert '1% agarose' in note(ana, n['id'])['content'][0]['html'] and '2% agarose' in rs.docs[did]['fields'][0]['content']
    assert held(ana) == [] and ana.get('/api/rspace').get_json()['linked_here'] == 1
    # The conflict is decided as any other.
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-rspace'}).status_code == 200
    assert rspace.sync_user('ana')['taken'] == 1 and '2% agarose' in note(ana, n['id'])['content'][0]['html']
    assert len(rs.docs) == 1 and titles(ana) == ['Gel recipe']


def test_a_held_document_said_to_be_something_else_is_brought_in(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Notes', [{'type': 'text', 'html': '<p>Mine, written here</p>'}])
    did = rs.doc('Notes', '<p>Something else altogether</p>')
    assert rspace.sync_user('ana')['asked'] == 1
    assert ana.post(f'/api/rspace/held/{did}', json={'action': 'import'}).get_json() == {'kept': 'import'}
    assert held(ana)[0]['state'] == 'import'                 # said, and done on the next round
    report = rspace.sync_user('ana')
    assert report['made_here'] == 1 and report['linked'] == 0
    assert 'Something else' in note(ana, under(ana, 'RSpace', 'Notes')['id'])['content'][0]['html']
    # The page here is no longer kept back: it goes to RSpace as a document of its own.
    assert report['made_there'] == 1 and note(ana, n['id'])['rspace']['state'] == 'ok'
    assert held(ana) == [] and sorted(d['name'] for d in rs.docs.values()) == ['Notes', 'Notes']
    assert ana.get('/api/rspace').get_json()['brought_in'] == 1
    assert ana.post(f'/api/rspace/held/{did}', json={'action': 'import'}).status_code == 404
    assert rspace.sync_user('ana')['made_here'] == 0 and titles(ana).count('Notes') == 2


def test_several_pages_of_that_title_and_its_owner_picks_one(as_user, rs):
    ana = as_user('ana')
    first = page(ana, 'Buffer', [{'type': 'text', 'html': '<p>Tris pH 8</p>'}])
    second = page(ana, 'Buffer', [{'type': 'text', 'html': '<p>Tris pH 7</p>'}])
    did = rs.doc('Buffer', '<p>Tris pH 7.5</p>')
    assert rspace.sync_user('ana')['asked'] == 1 and rs.wrote() == []
    assert {c['note'] for c in held(ana)[0]['candidates']} == {first['id'], second['id']}
    r = ana.post(f'/api/rspace/held/{did}', json={'action': 'link'})
    assert r.status_code == 400 and 'which page' in r.get_json()['error']
    assert ana.post(f'/api/rspace/held/{did}', json={'action': 'link', 'note': 'feedbeef'}).status_code == 400
    assert ana.post(f'/api/rspace/held/{did}', json={'action': 'link', 'note': second['id']}).status_code == 200
    report = rspace.sync_user('ana')
    assert report['linked'] == 1 and note(ana, second['id'])['rspace']['global_id'] == f'SD{did}'
    # The other page was never the document: it is an ordinary page again, and gets a document of its own.
    assert report['made_there'] == 1 and note(ana, first['id'])['rspace']['state'] == 'ok'
    assert len(rs.docs) == 2 and titles(ana) == ['Buffer', 'Buffer']


def test_two_pages_that_read_the_same_are_not_guessed_between(as_user, rs):
    ana = as_user('ana')
    a, b = page(ana, 'Twin', [{'type': 'text', 'html': '<p>Same words</p>'}]), page(ana, 'Twin', [{'type': 'text', 'html': '<p>Same words</p>'}])
    rs.doc('Twin', '<p>Same words</p>')
    report = rspace.sync_user('ana')
    assert report['asked'] == 1 and report['linked'] == 0 and report['made_here'] == 0 and rs.wrote() == []
    assert {c['note'] for c in held(ana)[0]['candidates']} == {a['id'], b['id']}


def test_two_documents_that_are_one_page_are_held_for_its_owner_to_say_which(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Once', [{'type': 'text', 'html': '<p>Written once</p>'}])
    one, two = rs.doc('Once', '<p>Written once</p>'), rs.doc('Once', '<p>Written once</p>')
    report = rspace.sync_user('ana')
    assert report['asked'] == 2 and report['linked'] == 0 and report['made_here'] == 0 and rs.wrote() == []
    assert ana.post(f'/api/rspace/held/{two}', json={'action': 'link'}).status_code == 200
    report = rspace.sync_user('ana')
    assert report['linked'] == 1 and report['conflicts'] == 0 and note(ana, n['id'])['rspace']['global_id'] == f'SD{two}'
    # One document a page: the other still waits, its page now named as having a document already, and
    # is not brought in by itself. Said to be the same, it is left in RSpace only.
    assert rspace.sync_user('ana')['made_here'] == 0
    assert [(a['doc'], [(c['note'], c['linked']) for c in a['candidates']]) for a in held(ana)] == [(one, [(n['id'], True)])]
    assert ana.post(f'/api/rspace/held/{one}', json={'action': 'link'}).get_json() == {'kept': 'same'}
    assert rspace.sync_user('ana')['made_here'] == 0 and held(ana) == [] and titles(ana) == ['Once']
    with connect() as conn:
        assert [r[0] for r in conn.execute("SELECT rspace_id FROM rspace_links WHERE kind = 'document'")] == [two]


def test_tying_comes_before_bringing_in_within_a_round(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Minutes', [{'type': 'text', 'html': '<p>What was said</p>'}])
    other = rs.doc('Minutes', '<p>Another meeting</p>')            # older, so looked at first
    same = rs.doc('Minutes', '<p>What was said</p>')
    report = rspace.sync_user('ana')
    # Looked at in order, the first would have been held for a page that turns out to be the second's.
    assert report['linked'] == 1 and report['made_here'] == 1 and report['asked'] == 0 and report['made_there'] == 0
    assert note(ana, n['id'])['rspace']['global_id'] == f'SD{same}'
    assert note(ana, under(ana, 'RSpace', 'Minutes')['id'])['rspace']['global_id'] == f'SD{other}'
    assert rs.wrote() == []


def test_a_deleted_page_or_document_is_never_the_same_one(as_user, rs):
    ana = as_user('ana')
    gone = page(ana, 'Old plan', [{'type': 'text', 'html': '<p>The plan</p>'}])
    assert ana.delete(f'/api/notes/{gone["id"]}').status_code == 200
    did = rs.doc('Old plan', '<p>The plan</p>')
    report = rspace.sync_user('ana')
    assert report['made_here'] == 1 and report['linked'] == 0 and report['asked'] == 0
    assert note(ana, under(ana, 'RSpace', 'Old plan')['id'])['rspace']['global_id'] == f'SD{did}'
    # And a document in RSpace's Deleted items is not one a page here is tied to: the page gets a new document.
    trashed = rs.doc('Fresh', '<p>Fresh text</p>')
    rs.trash(trashed)
    n = page(ana, 'Fresh', [{'type': 'text', 'html': '<p>Fresh text</p>'}])
    report = rspace.sync_user('ana')
    assert report['linked'] == 0 and report['made_there'] == 1
    assert note(ana, n['id'])['rspace']['global_id'] != f'SD{trashed}' and note(ana, n['id'])['rspace']['matched'] is None


def test_a_held_document_whose_page_is_deleted_since_is_brought_in(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Draft', [{'type': 'text', 'html': '<p>Draft one</p>'}])
    did = rs.doc('Draft', '<p>Draft two</p>')
    assert rspace.sync_user('ana')['asked'] == 1
    assert ana.delete(f'/api/notes/{n["id"]}').status_code == 200
    assert rspace.sync_user('ana')['made_here'] == 1 and held(ana) == []
    assert note(ana, under(ana, 'RSpace', 'Draft')['id'])['rspace']['global_id'] == f'SD{did}'


def test_a_page_chosen_and_then_deleted_is_asked_about_again(as_user, rs):
    ana = as_user('ana')
    a = page(ana, 'Plan', [{'type': 'text', 'html': '<p>Plan A</p>'}])
    b = page(ana, 'Plan', [{'type': 'text', 'html': '<p>Plan B</p>'}])
    did = rs.doc('Plan', '<p>Plan C</p>')
    rspace.sync_user('ana')
    assert ana.post(f'/api/rspace/held/{did}', json={'action': 'link', 'note': a['id']}).status_code == 200
    assert ana.delete(f'/api/notes/{a["id"]}').status_code == 200
    report = rspace.sync_user('ana')
    assert report['linked'] == 0 and report['made_here'] == 0
    asked = held(ana)
    assert asked[0]['state'] == 'held' and 'Choose again' in asked[0]['error'] and note(ana, b['id'])['rspace'] is None
    rspace.sync_user('ana')
    assert [c['note'] for c in held(ana)[0]['candidates']] == [b['id']]


def test_a_document_that_is_a_library_protocol_is_held_and_never_tied(as_user, rs):
    ana, ben = as_user('ana'), as_user('ben')
    library = ana.get('/api/me').get_json()['library']
    steps = [{'type': 'steps', 'items': [{'html': 'Spin down'}, {'html': 'Resuspend'}]}]
    mine = ana.post('/api/notes', json={'parent_id': library, 'title': 'Miniprep', 'type': 'protocol', 'content': steps}).get_json()['note']
    # Someone else's protocol, which ana cannot change, is not hers to say it of.
    ben.post('/api/notes', json={'parent_id': library, 'title': 'Maxiprep', 'type': 'protocol', 'content': steps})
    did = rs.doc('miniprep', '<ol><li>Spin down</li><li>Resuspend</li></ol>')
    other = rs.doc('Maxiprep', '<p>Mine, of the same name as ben\'s</p>')
    report = rspace.sync_user('ana')
    assert report['asked'] == 1 and report['made_here'] == 1 and report['linked'] == 0
    asked = held(ana)
    assert [(a['doc'], [(c['note'], c['protocol']) for c in a['candidates']]) for a in asked] == [(did, [(mine['id'], True)])]
    assert under(ana, 'RSpace', 'Maxiprep') and note(ana, mine['id'])['rspace'] is None
    # "The same": the library is the lab's and is not kept in step, so the document is left out, for good.
    assert ana.post(f'/api/rspace/held/{did}', json={'action': 'link'}).get_json() == {'kept': 'same'}
    report = rspace.sync_user('ana')
    assert report['made_here'] == 0 and report['linked'] == 0 and held(ana) == []
    rs.edit(did, '<ol><li>Spin down</li><li>Resuspend in more</li></ol>')
    assert rspace.sync_user('ana')['made_here'] == 0 and rspace.sync_user('ana')['asked'] == 0
    assert titles(ana).count('miniprep') == 0 and note(ana, mine['id'])['rspace'] is None and rs.wrote() == []
    with connect() as conn:
        assert [tuple(r) for r in conn.execute('SELECT rspace_id, state, choice FROM rspace_held')] == [(did, 'same', mine['id'])]


def test_what_is_held_and_decided_is_kept_in_the_database(as_user, rs, world):
    ana = as_user('ana')
    n = page(ana, 'Kept', [{'type': 'text', 'html': '<p>Here</p>'}])
    did = rs.doc('Kept', '<p>There</p>')
    rspace.sync_user('ana')
    with connect() as conn:
        row = conn.execute('SELECT * FROM rspace_held').fetchone()
        assert (row['username'], row['rspace_url'], row['rspace_id'], row['state']) == ('ana', URL, did, 'held')
        assert json.loads(row['candidates']) == [n['id']] and row['name'] == 'Kept' and row['there_modified']
    # A notebook started again (nothing in memory) still knows it is held, and asks RSpace nothing new about it.
    rspace._left_out.clear()
    rspace._progress.clear()
    from app import db
    db.initialize()
    rs.calls.clear()
    report = rspace.sync_user('ana')
    assert report['asked'] == 0 and report['made_here'] == 0 and ('GET', f'/documents/{did}') not in rs.calls
    assert [a['doc'] for a in held(ana)] == [did]
    ana.post(f'/api/rspace/held/{did}', json={'action': 'link'})
    with connect() as conn:
        row = conn.execute('SELECT state, choice, decided_at FROM rspace_held').fetchone()
        assert (row['state'], row['choice']) == ('link', n['id']) and row['decided_at']
    rspace.sync_user('ana')
    with connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM rspace_held').fetchone()[0] == 0
        link = conn.execute("SELECT * FROM rspace_links WHERE note_id = ? AND kind = 'document'", (n['id'],)).fetchone()
        assert (link['rspace_id'], link['matched'], link['origin'], link['state']) == (did, 'chosen', 'rspace', 'conflict')
    # A changed document that is held is looked at again: reading the same by now, it is tied without asking.
    m = page(ana, 'Later', [{'type': 'text', 'html': '<p>Agreed text</p>'}])
    later = rs.doc('Later', '<p>Not yet agreed</p>')
    assert rspace.sync_user('ana')['asked'] == 1
    rs.edit(later, '<p>Agreed text</p>')
    assert rspace.sync_user('ana')['linked'] == 1 and note(ana, m['id'])['rspace']['state'] == 'ok' and held(ana) == []


def test_an_older_database_gets_the_new_table_and_columns(world):
    from app import db
    with connect() as conn:
        conn.execute('DROP TABLE rspace_held')
        conn.execute('DROP TABLE rspace_links')
        conn.execute('DROP TABLE rspace_state')
        # As the first version of the sync made them.
        conn.execute('CREATE TABLE rspace_links (note_id TEXT NOT NULL, username TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '
                     "'document', rspace_url TEXT NOT NULL, rspace_id INTEGER, global_id TEXT, rspace_parent INTEGER, origin TEXT "
                     "NOT NULL DEFAULT 'trellis', here_print TEXT, there_print TEXT, there_modified TEXT, there_only TEXT, signed "
                     "INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'waiting', hold TEXT, force TEXT, error TEXT, "
                     'tried_at TIMESTAMP, synced_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, '
                     'PRIMARY KEY (note_id, username, kind))')
        conn.execute('CREATE TABLE rspace_state (username TEXT PRIMARY KEY, rspace_url TEXT, rspace_user TEXT, seen_until TEXT, '
                     'deletes_since TEXT, origin TEXT, tz TEXT, error TEXT, busy_until REAL, ran_at TIMESTAMP)')
        conn.execute("INSERT INTO rspace_links (note_id, username, rspace_url, rspace_id) VALUES ('abc', 'ana', ?, 7)", (URL,))
    db.initialize()
    with connect() as conn:
        assert 'matched' in {r['name'] for r in conn.execute('PRAGMA table_info(rspace_links)')}
        assert 'report' in {r['name'] for r in conn.execute('PRAGMA table_info(rspace_state)')}
        assert conn.execute('SELECT COUNT(*) FROM rspace_held').fetchone()[0] == 0
        assert conn.execute('SELECT matched, rspace_id FROM rspace_links').fetchone()[:] == (None, 7)


def test_with_nothing_coming_in_nothing_is_looked_for(as_user, rs):
    ana = as_user('ana')
    connect_user(rs, 'ana', 'KEY-ANA', opts={'in': 'none'})
    page(ana, 'Solo', [{'type': 'text', 'html': '<p>Text</p>'}])
    rs.doc('Solo', '<p>Text</p>')
    report = rspace.sync_user('ana')
    assert report['linked'] == 0 and report['asked'] == 0 and report['made_here'] == 0 and titles(ana) == ['Solo']


def test_a_page_waits_while_a_document_of_its_title_is_not_looked_at_yet(as_user, rs, monkeypatch):
    ana = as_user('ana')
    monkeypatch.setattr(rspace, 'MAX_IN', 2)
    for i in range(2):
        rs.doc(f'Other {i}', f'<p>Other {i}</p>')
    rs.doc('Late', '<p>The same text</p>')                     # the third: not reached in the first round
    n = page(ana, 'Late', [{'type': 'text', 'html': '<p>The same text</p>'}])
    report = rspace.sync_user('ana')
    assert report['made_here'] == 2 and report['made_there'] == 0 and note(ana, n['id'])['rspace'] is None
    report = rspace.sync_user('ana')
    assert report['linked'] == 1 and report['made_there'] == 0 and len(rs.docs) == 3 and titles(ana).count('Late') == 1


# --- what a person is told, and how soon --------------------------------------------------------------

def test_what_rspace_answers_is_put_in_words_never_shown_as_json(as_user, rs, monkeypatch):
    raw = (b'{"status":"BAD_REQUEST","httpCode":400,"internalCode":40002,"apiCode":40002,"message":"Errors detected : 1",'
           b'"messageCode":null,"errors":["name: Name is too long (max 255 chars)"],"iso8601Timestamp":"2026-12-17T10:00:00Z",'
           b'"data":null}')
    assert rspace._refusal(400, raw) == 'RSpace did not accept this: name: Name is too long (max 255 chars).'
    assert rspace._refusal(400, b'{"status":"BAD_REQUEST","httpCode":400,"message":"No such form","errors":[]}') \
        == 'RSpace did not accept this: No such form.'
    assert rspace._refusal(422, b'<html>Unprocessable</html>') == 'RSpace did not accept this (it answered 422).'
    assert rspace._refusal(500, b'not json') == 'RSpace ran into a problem of its own (500).'
    assert rspace.plain('RSpace answered 400: ' + raw.decode()) == 'RSpace answered 400: name: Name is too long (max 255 chars)'
    assert rspace.plain('Its document is signed') == 'Its document is signed' and rspace.plain(None) is None
    ana = as_user('ana')
    n = page(ana, 'Refused')

    def refuse(method, url, headers, body=None, timeout=0):
        if method == 'POST' and url.endswith('/documents'):
            return 400, {}, raw
        return rs(method, url, headers, body, timeout)
    monkeypatch.setattr(rspace, '_send', refuse)
    rspace.sync_user('ana')
    shown = [note(ana, n['id'])['rspace']['error'], ana.get('/api/rspace').get_json()['attention'][0]['error']]
    assert shown == ['RSpace did not accept this: name: Name is too long (max 255 chars).'] * 2
    # One kept by an earlier version, JSON and all, is put in words when shown.
    with connect() as conn:
        conn.execute('UPDATE rspace_links SET error = ?', ('RSpace answered 400: ' + raw.decode(),))
        conn.execute('UPDATE rspace_state SET error = ?', (raw.decode(),))
    data = ana.get('/api/rspace').get_json()
    for text in (note(ana, n['id'])['rspace']['error'], data['attention'][0]['error'], data['error']):
        assert '{' not in text and 'httpCode' not in text and 'Name is too long' in text
    # The folders, asked for by the dialog: an error there is words too.
    monkeypatch.setattr(rspace, '_send', lambda *a, **k: (400, {}, raw))
    r = ana.get('/api/rspace/folders')
    assert r.status_code == 400 and r.get_json()['error'] == 'RSpace did not accept this: name: Name is too long (max 255 chars).'


def test_what_a_person_waits_for_goes_ahead_of_a_round_inside_the_same_allowance(rs, monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(rspace.time, 'time', lambda: clock[0])
    monkeypatch.setattr(rspace.time, 'sleep', lambda s: rs.slept.append(s))
    slow, quick = rspace.Client(URL, 'KEY-ANA'), rspace.Client(URL, 'KEY-ANA', quick=True)
    for _ in range(3):
        slow.get('/userDetails/whoami')                 # a round: at 0, and due at 3 and 6 seconds
    assert rs.slept == [3.0, 6.0]
    # Someone opens the list of folders meanwhile: it does not wait for the round's turn...
    quick.get('/folders/tree')
    quick.get('/folders/tree')
    assert rs.slept == [3.0, 6.0]
    # ...but only while fewer than five are made or due in fifteen seconds; then it waits its turn like the round.
    quick.get('/folders/tree')
    assert rs.slept == [3.0, 6.0, 15.0]                 # five from 0 to 6 seconds: the sixth at 15
    # The round's next one keeps its three seconds after that: no more in any fifteen seconds than before.
    slow.get('/userDetails/whoami')
    assert rs.slept[-1] == 18.0
    clock[0] += 60
    quick.get('/folders/tree')
    assert len(rs.slept) == 4
    # And it counts toward the hour like any other request: with the hour's used, it is told so, not sent.
    monkeypatch.setenv('RSPACE_HOURLY', '10')
    sent = len(rs.calls)
    for _ in range(2):
        quick.get('/folders/tree')
    with pytest.raises(rspace.Busy):
        quick.get('/folders/tree')
    assert len(rs.calls) == sent + 2 == 10


def test_a_round_says_how_far_it_is_while_it_runs(as_user, rs, monkeypatch):
    ana = as_user('ana')
    page(ana, 'Here already', [{'type': 'text', 'html': '<p>Same</p>'}])
    page(ana, 'To send')
    rs.doc('Here already', '<p>Same</p>')
    ids = [rs.doc(f'New {i}', f'<p>New {i}</p>') for i in range(3)]
    seen = []

    def watching(method, url, headers, body=None, timeout=0):
        if method == 'POST' or url.endswith(f'/documents/{ids[-1]}'):
            data = ana.get('/api/rspace').get_json()
            seen.append((data['running'], data['progress']))
        return rs(method, url, headers, body, timeout)
    monkeypatch.setattr(rspace, '_send', watching)
    assert ana.get('/api/rspace').get_json()['progress'] is None
    rspace.sync_user('ana')
    running, reading = seen[0]
    assert running and reading['step'] == 'Looking at your documents in RSpace' and (reading['checked'], reading['documents']) == (3, 4)
    running, sending = seen[-1]
    assert sending['step'] == 'Sending your pages to RSpace' and (sending['pages_done'], sending['pages']) == (1, 1)
    assert (sending['linked'], sending['made_here']) == (1, 3)
    after = ana.get('/api/rspace').get_json()
    assert not after['running'] and after['progress'] is None
    assert (after['last']['linked'], after['last']['made_here'], after['last']['made_there']) == (1, 3, 1)
    assert (after['linked_here'], after['brought_in']) == (1, 3)


def test_the_two_sides_of_a_conflict_are_shown_side_by_side(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Both', [{'type': 'text', 'html': '<p>First line stays</p><p>The buffer is at pH 8</p><p>Only here</p>'}])
    rspace.sync_user('ana')
    n = note(ana, n['id'])
    d = doc_of(rs, n)
    rs.edit(d['id'], '<p>First line stays</p><p>The buffer is at pH 7.5</p><h2>Only there</h2><p>Added in RSpace</p>')
    save(ana, n, [{'type': 'text', 'html': '<p>First line stays</p><p>The buffer is now at pH 8</p><p>Only here</p>'}])
    assert rspace.sync_user('ana')['conflicts'] == 1
    rs.calls.clear()
    r = ana.get(f'/api/notes/{n["id"]}/rspace/compare')
    assert r.status_code == 200 and rs.calls == [('GET', f'/documents/{d["id"]}')] and rs.wrote() == []
    data = r.get_json()
    assert data['here']['by'] == 'ana' and data['here']['at'] and data['there']['by'] == 'ana.rs'
    assert data['there']['at'] == d['lastModified'] and data['there']['version'] == d['versions'] and not data['same']
    rows = data['rows']
    assert rows[0] == {'kind': 'same', 'here': [['First line stays', False]], 'there': [['First line stays', False]]}
    assert rows[1]['kind'] == 'changed'
    assert rows[1]['here'] == [['The buffer is', False], ['now', True], ['at pH', False], ['8', True]]
    assert rows[1]['there'] == [['The buffer is at pH', False], ['7.5', True]]
    assert rows[2:] == [{'kind': 'changed', 'here': [['Only', False], ['here', True]], 'there': [['Only', False], ['there', True]]},
                        {'kind': 'there', 'here': [], 'there': [['Added in RSpace', True]]}]
    # Only its owner, and only a page that has a document.
    assert as_user('ben').get(f'/api/notes/{n["id"]}/rspace/compare').status_code in (403, 404)
    lone = page(ana, 'Alone')
    with connect() as conn:
        conn.execute("DELETE FROM rspace_links WHERE note_id = ?", (lone['id'],))
    assert ana.get(f'/api/notes/{lone["id"]}/rspace/compare').status_code == 404


def test_lines_read_the_same_whoever_wrote_them_out():
    ours = '<p>Hello <b>there</b></p><table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr></tbody></table>'
    theirs = ('<p class="x">Hello&nbsp;<strong>the</strong><strong>re</strong></p>\n<table>\n<tr><th>A</th>\n<th>B</th></tr>\n<tr><td>1</td><td>2</td></tr></table>'
              '<p>&nbsp;</p><p><em>Trellis page: <a href="https://t.example/notebook/#note=abcdef0123456789">Hello</a>, in the Lab Notebook.</em></p>')
    assert rspace._lines(ours) == rspace._lines(theirs) == ['Hello there', 'A | B', '1 | 2']
    assert rspace._named_page({'fields': [{'content': theirs}]}) == 'abcdef0123456789'
    assert rspace._named_page({'fields': [{'content': ours}]}) is None
    assert rspace.fold('  PCR \n Mix ') == rspace.fold('pcr mix')


def test_a_second_document_of_a_page_already_sent_is_not_brought_in_by_itself(as_user, rs):
    """The migration: Trellis sent a person's pages to RSpace, then the same notes land there again from eLab."""
    ana = as_user('ana')
    day = page(ana, '17-12-2026 Thursday', [{'type': 'text', 'html': '<p>What was done today</p>'}])
    rspace.sync_user('ana')
    own = doc_of(rs, note(ana, day['id']))['id']
    other = rs.doc('17-12-2026  thursday', '<p>Migrated from eLab: a different text about the same experiment.</p>')
    twin = rs.doc('17-12-2026 Thursday', '<p>What was done today</p>')
    rs.calls.clear()
    report = rspace.sync_user('ana')
    # Word for word the page: left in RSpace only, and counted. Other words: held for its owner. Neither brought in.
    assert (report['same'], report['asked'], report['made_here'], report['linked']) == (1, 1, 0, 0) and rs.wrote() == []
    assert titles(ana) == ['17-12-2026 Thursday'] and note(ana, day['id'])['rspace']['global_id'] == f'SD{own}'
    data = ana.get('/api/rspace').get_json()
    assert data['left_out'] == 1 and data['brought_in'] == 0 and data['last']['same'] == 1
    assert [(a['doc'], [(c['note'], c['linked']) for c in a['candidates']]) for a in data['asked']] == [(other, [(day['id'], True)])]
    assert rspace.sync_user('ana')['made_here'] == 0 and len(held(ana)) == 1
    with connect() as conn:
        assert conn.execute('SELECT state, choice FROM rspace_held WHERE rspace_id = ?', (twin,)).fetchone()[:] == ('same', day['id'])
    # "The same": a page has one document, so this one is left in RSpace only, for good.
    assert ana.post(f'/api/rspace/held/{other}', json={'action': 'link'}).get_json() == {'kept': 'same'}
    rs.edit(other, '<p>Changed again there</p>')
    report = rspace.sync_user('ana')
    assert (report['made_here'], report['asked'], report['linked']) == (0, 0, 0) and held(ana) == []
    assert ana.get('/api/rspace').get_json()['left_out'] == 2 and titles(ana) == ['17-12-2026 Thursday']
    assert note(ana, day['id'])['rspace']['global_id'] == f'SD{own}' and note(ana, day['id'])['rspace']['state'] == 'ok'
    # "Different" brings it in, as for any held document.
    third = rs.doc('17-12-2026 Thursday', '<p>Another thing altogether</p>')
    assert rspace.sync_user('ana')['asked'] == 1
    assert ana.post(f'/api/rspace/held/{third}', json={'action': 'import'}).get_json() == {'kept': 'import'}
    assert rspace.sync_user('ana')['made_here'] == 1 and titles(ana).count('17-12-2026 Thursday') == 2


def test_two_documents_of_one_title_that_are_both_rspaces_are_two_pages(as_user, rs):
    ana = as_user('ana')
    first = rs.doc('Lab meeting', '<p>The first one</p>')
    assert rspace.sync_user('ana')['made_here'] == 1
    # A page that itself came in from RSpace does not hold back another document of its title: in RSpace
    # they are two documents the person keeps, and the notebook shows RSpace as it is.
    second = rs.doc('Lab meeting', '<p>The second one</p>')
    report = rspace.sync_user('ana')
    assert (report['made_here'], report['asked'], report['same']) == (1, 0, 0) and held(ana) == []
    assert titles(ana).count('Lab meeting') == 2
    with connect() as conn:
        assert sorted(r[0] for r in conn.execute("SELECT rspace_id FROM rspace_links WHERE kind = 'document'")) == [first, second]


def test_a_held_document_whose_linked_page_is_deleted_is_brought_in(as_user, rs):
    ana = as_user('ana')
    n = page(ana, 'Sent', [{'type': 'text', 'html': '<p>Sent earlier</p>'}])
    rspace.sync_user('ana')
    did = rs.doc('Sent', '<p>Other words</p>')
    assert rspace.sync_user('ana')['asked'] == 1
    assert ana.delete(f'/api/notes/{n["id"]}').status_code == 200
    assert rspace.sync_user('ana')['made_here'] == 1 and held(ana) == []
    assert note(ana, under(ana, 'RSpace', 'Sent')['id'])['rspace']['global_id'] == f'SD{did}'
