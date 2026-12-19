"""
The RSpace sync against a real RSpace server, end to end. Skipped unless asked for:

    RSPACE_LIVE_URL=http://localhost:8099 RSPACE_LIVE_KEY=<a person's API key> pytest tests/test_rspace_live.py

Optional: RSPACE_LIVE_OTHER_KEY, the key of someone who can see that person's documents (their
PI), to prove another person's work is never taken; RSPACE_LIVE_USER and RSPACE_LIVE_PASSWORD,
the first person's sign-in, to sign a document (RSpace's API cannot).

Everything it makes is inside one folder, NBTEST, of the account's Workspace (a folder of its own
per run), and is deleted afterwards. The files it uploads go to the account's Gallery, where the
API cannot delete them: they are named nbtest-*.
"""

import http.cookiejar
import io
import json
import os
import re
import secrets
import sqlite3
import struct
import urllib.parse
import urllib.request
import zlib

import pytest

from app import rspace
from app.db import connect
from tests.test_rspace import SETTINGS, kids, note, page, save, under

LIVE = os.environ.get('RSPACE_LIVE_URL', '').rstrip('/')
KEY = os.environ.get('RSPACE_LIVE_KEY', '')
OTHER = os.environ.get('RSPACE_LIVE_OTHER_KEY', '')
SIGN_IN = (os.environ.get('RSPACE_LIVE_USER', ''), os.environ.get('RSPACE_LIVE_PASSWORD', ''))

pytestmark = pytest.mark.skipif(not (LIVE and KEY), reason='RSPACE_LIVE_URL and RSPACE_LIVE_KEY are not set')


def png(colour=(200, 30, 30)) -> bytes:
    """A real little picture, as RSpace makes a thumbnail of what it is given."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\x00' + bytes(colour) * 8 for _ in range(8))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 8, 8, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b'')


def _connect(path, who, key, opts):
    conn = sqlite3.connect(path)
    conn.executescript(SETTINGS)
    conn.execute('INSERT OR REPLACE INTO rspace_settings (lab, url, api_key, kinds, options) VALUES (?, ?, ?, ?, ?)',
                 (f'user:{who}', LIVE, key, json.dumps(['notebook']), json.dumps({'notebook': opts})))
    conn.commit()
    conn.close()


def _empty(client, folder):
    """Delete what is in a folder made by this test, and the folder."""
    for page_number in range(20):
        got = client.get(f'/folders/tree/{folder}', {'pageSize': 100, 'pageNumber': 0})
        records = got.get('records') or []
        if not records:
            break
        for r in records:
            try:
                if str(r.get('type')).upper() in ('FOLDER', 'NOTEBOOK'):
                    _empty(client, r['id'])
                else:
                    client.delete(f'/documents/{r["id"]}')
            except rspace.RSpaceError:
                pass
    try:
        client.delete(f'/folders/{folder}')
    except rspace.RSpaceError:
        pass


@pytest.fixture()
def live(world, monkeypatch):
    host = urllib.parse.urlparse(LIVE).hostname
    monkeypatch.setenv('RSPACE_HOSTS', host)
    monkeypatch.setenv('RSPACE_HOURLY', '100000')
    monkeypatch.setenv('RSPACE_DAILY', '100000')
    monkeypatch.setattr(rspace, 'MIN_GAP', 0.05)
    rspace._left_out.clear()
    rspace._spent.clear()
    stocks = os.path.join(os.path.dirname(world['paths']['notebook']), 'stocks.db')
    monkeypatch.setenv('STOCKS_DATABASE_PATH', stocks)
    client = rspace.Client(LIVE, KEY)
    assert client.get('/status').get('message') == 'OK'
    me = client.get('/userDetails/whoami')
    top = next((r for r in client.get('/folders/tree', {'typesToInclude': 'folder', 'pageSize': 100}).get('records') or []
                if r.get('name') == 'NBTEST'), None) or client.post('/folders', {'name': 'NBTEST'})
    run = client.post('/folders', {'name': f'run-{secrets.token_hex(4)}', 'parentFolderId': top['id']})
    out = client.post('/folders', {'name': 'Trellis', 'parentFolderId': run['id']})
    incoming = client.post('/folders', {'name': 'Incoming', 'parentFolderId': run['id']})
    _connect(stocks, 'ana', KEY, {'out': 'all', 'in': 'folders', 'in_folders': [run['id']]})
    calls = []
    real = rspace._send

    def recorded(method, url, headers, body=None, timeout=rspace.TIMEOUT):
        calls.append((method, urllib.parse.urlparse(url).path, headers.get('apiKey')))
        return real(method, url, headers, body, timeout)
    monkeypatch.setattr(rspace, '_send', recorded)
    try:
        yield {'client': client, 'me': me, 'run': run, 'out': out, 'incoming': incoming, 'stocks': stocks, 'calls': calls,
               'top': top}
    finally:
        _empty(client, run['id'])


def _root_goes_to(ana, folder):
    """The notebook's pages go under this folder of RSpace, rather than a folder "Trellis" at the top of the Workspace."""
    root = ana.get('/api/me').get_json()['notebook']
    with connect() as conn:
        rspace._put_link(conn, root, 'ana', 'folder', rspace_url=LIVE, origin='trellis', rspace_id=folder['id'],
                         global_id=folder['globalId'], rspace_parent=folder.get('parentFolderId'), state='ok')


def _sync(expect_error=None):
    report = rspace.sync_user('ana')
    assert report.get('error') == expect_error, report
    return report


def _there(live, n):
    return live['client'].get(f'/documents/{int(n["rspace"]["global_id"][2:])}')


def _edit_there(live, n, change):
    doc = _there(live, n)
    new = change(doc['fields'][0]['content'])
    assert new != doc['fields'][0]['content']
    return live['client'].put(f'/documents/{doc["id"]}', {'fields': [{'content': new}]})


def _in(live, folder):
    return [r for r in live['client'].get(f'/folders/tree/{folder["id"]}', {'pageSize': 100}).get('records') or []]


def test_a_notebook_and_a_real_rspace_stay_in_step(as_user, live):
    ana = as_user('ana')
    client = live['client']
    _root_goes_to(ana, live['out'])
    picture, sheet = png(), b'well,od\nA1,0.42\n'

    # --- a page with text, a table, a picture and a file becomes a document with both files -------------------
    n = page(ana, 'nbtest PCR')
    r = ana.post(f'/api/notes/{n["id"]}/attachments',
                 data={'file': [(io.BytesIO(picture), 'nbtest-gel.png'), (io.BytesIO(sheet), 'nbtest-od.csv')]})
    photo = next(a['id'] for a in r.get_json()['attachments'] if a['filename'] == 'nbtest-gel.png')
    table = {'type': 'table', 'title': 'Samples', 'scale': None,
             'columns': [{'name': 'Lane', 'kind': 'text'}, {'name': 'Sample', 'kind': 'text'}],
             'rows': [{'cells': ['1', 'ladder']}, {'cells': ['2', 'col-0']}]}
    n = save(ana, note(ana, n['id']), [{'type': 'text', 'html': f'<h2>Result</h2><p>First words <img data-attachment="{photo}"></p>'}, table])
    report = _sync()
    assert report['made_there'] == 1 and report['failed'] == 0, report
    n = note(ana, n['id'])
    assert n['rspace']['state'] == 'ok' and n['rspace']['url'] == f'{LIVE}/globalId/{n["rspace"]["global_id"]}'
    doc = _there(live, n)
    html = doc['fields'][0]['content']
    assert doc['name'] == 'nbtest PCR' and doc['parentFolderId'] == live['out']['id']
    assert 'First words' in html and 'col-0' in html and '<table' in html and 'Trellis page:' in html
    shown = rspace._embedded(html)
    assert len(shown) == 2 and 'still being sent' not in html, html
    assert sorted(client.file(i) for i in shown) == sorted([picture, sheet])           # the very bytes, in the Gallery
    assert 'imageDropped' in html and 'attachOnText_' in html
    # At most one new file was named in any one write.
    with connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM rspace_files').fetchone()[0] == 2

    # --- found again, not made twice ------------------------------------------------------------------------
    before = len(live['calls'])
    report = _sync()
    assert report['made_there'] == 0 and report['sent'] == 0 and report['taken'] == 0 and report['conflicts'] == 0, report
    assert not [c for c in live['calls'][before:] if c[0] != 'GET']
    assert [r['name'] for r in _in(live, live['out'])] == ['nbtest PCR']

    # --- a change here goes there -----------------------------------------------------------------------------
    n = save(ana, n, [{'type': 'text', 'html': f'<h2>Result</h2><p>Second words <img data-attachment="{photo}"></p>'}, table])
    assert n['rspace']['state'] == 'waiting'
    assert _sync()['sent'] == 1
    after = _there(live, n)
    assert 'Second words' in after['fields'][0]['content'] and after['version'] > doc['version']
    assert set(rspace._embedded(after['fields'][0]['content'])) == set(shown)           # the same two Gallery files
    with connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM rspace_files').fetchone()[0] == 2
    report = _sync()
    assert report['sent'] == 0 and report['taken'] == 0, report

    # --- a change there comes here, as a version that says so -----------------------------------------------------
    _edit_there(live, n, lambda h: h.replace('Second words', 'Words from RSpace'))
    report = _sync()
    assert report['taken'] == 1 and report['conflicts'] == 0, report
    n = note(ana, n['id'])
    text = json.dumps(n['content'])
    assert 'Words from RSpace' in text and 'col-0' in text and photo in text and n['rspace']['state'] == 'ok'
    assert ana.get(f'/api/notes/{n["id"]}/revisions').get_json()['revisions'][0]['kind'] == 'rspace'
    assert len(n['attachments']) == 2             # nothing fetched twice
    before = len(live['calls'])
    report = _sync()                               # and it does not go back and forth
    assert report['sent'] == 0 and report['taken'] == 0, report
    assert not [c for c in live['calls'][before:] if c[0] != 'GET']

    # --- both changed: a conflict, kept each way --------------------------------------------------------------
    def both(here, there):
        current = note(ana, n['id'])
        blocks = json.loads(json.dumps(current['content']).replace('Words from RSpace', here).replace('Trellis wins', here).replace('RSpace wins', here))
        save(ana, current, blocks)
        _edit_there(live, current, lambda h: re.sub(r'Words from RSpace|Trellis wins|RSpace wins', there, h))
        report = _sync()
        assert report['conflicts'] == 1 and report['sent'] == 0 and report['taken'] == 0, report
        assert note(ana, n['id'])['rspace']['state'] == 'conflict'
        assert _sync()['conflicts'] == 0           # it waits for the person

    both('Trellis wins', 'RSpace loses')
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-trellis'}).status_code == 200
    assert _sync()['sent'] == 1
    assert 'Trellis wins' in _there(live, n)['fields'][0]['content'] and note(ana, n['id'])['rspace']['state'] == 'ok'
    both('Trellis loses', 'RSpace wins')
    assert ana.post(f'/api/notes/{n["id"]}/rspace', json={'action': 'keep-rspace'}).status_code == 200
    assert _sync()['taken'] == 1
    assert 'RSpace wins' in json.dumps(note(ana, n['id'])['content']) and 'RSpace wins' in _there(live, n)['fields'][0]['content']
    report = _sync()
    assert report['sent'] == 0 and report['taken'] == 0 and report['conflicts'] == 0, report

    # --- a document made in RSpace, with a picture, becomes a page with the picture attached -----------------------
    blue = png((20, 40, 220))
    gallery = client.upload('nbtest-blue.png', 'image/png', blue)
    made = client.post('/documents', {'name': 'nbtest from RSpace', 'parentFolderId': live['incoming']['id'],
                                      'fields': [{'content': f'<p>Written in RSpace</p><fileId={gallery["id"]}>'}]})
    report = _sync()
    assert report['made_here'] == 1 and report['failed'] == 0, report
    came = under(ana, 'RSpace', 'NBTEST', live['run']['name'], 'Incoming', 'nbtest from RSpace')
    came = note(ana, came['id'])
    assert came['rspace']['state'] == 'ok' and came['rspace']['global_id'] == made['globalId']
    assert 'Written in RSpace' in json.dumps(came['content'])
    files = came['attachments']
    assert [f['filename'] for f in files] == ['nbtest-blue.png'] and files[0]['id'] in json.dumps(came['content'])
    assert ana.get(f'/api/attachments/{files[0]["id"]}').data == blue
    report = _sync()
    assert report['made_here'] == 0 and report['sent'] == 0 and report['taken'] == 0, report
    # Written on here, it goes back with its picture still the same Gallery file.
    blocks = came['content'] + [{'type': 'text', 'html': '<p>Added in Trellis</p>'}]
    save(ana, came, blocks)
    assert _sync()['sent'] == 1
    back = client.get(f'/documents/{made["id"]}')['fields'][0]['content']
    assert 'Added in Trellis' in back and list(rspace._embedded(back)) == [gallery['id']]

    # --- an active table is sent with its numbers, and an edit in RSpace never flattens it -------------------------
    active = {'type': 'table', 'title': 'Mix', 'scale': None,
              'columns': [{'name': 'Vol', 'kind': 'number'}, {'name': 'Twice', 'kind': 'formula', 'formula': '=A*2'}],
              'rows': [{'cells': ['5', '']}]}
    a = page(ana, 'nbtest active', [active])
    assert _sync()['made_there'] == 1
    a = note(ana, a['id'])
    assert re.search(r'<td>\s*10\s*</td>', _there(live, a)['fields'][0]['content'])
    _edit_there(live, a, lambda h: re.sub(r'(<td>\s*)10(\s*</td>)', r'\g<1>99\2', h))
    report = _sync()
    assert report['conflicts'] == 1 and report['taken'] == 0, report
    held = note(ana, a['id'])
    assert held['content'] == a['content'] and held['revision'] == a['revision']
    assert held['rspace']['state'] == 'conflict' and 'active tables' in held['rspace']['error']

    # --- a document deleted there holds its page; nothing is deleted here ------------------------------------------
    client.delete(f'/documents/{int(n["rspace"]["global_id"][2:])}')
    report = _sync()
    assert report['held'] == 1, report
    kept = note(ana, n['id'])
    assert kept['rspace']['state'] == 'held' and kept['rspace']['hold'] == 'deleted-there' and 'RSpace wins' in json.dumps(kept['content'])
    assert _sync()['made_there'] == 0              # and it is not sent again on its own

    # --- a page deleted here leaves its document, until its owner says to delete that too ----------------------------
    assert ana.delete(f'/api/notes/{came["id"]}').status_code == 200
    report = _sync()
    assert report['deleted_there'] == 0, report
    assert client.get(f'/documents/{made["id"]}')['name'] == 'nbtest from RSpace'
    assert ana.get('/api/rspace').get_json()['deletions'] == 1
    assert _sync()['made_here'] == 0               # its document is not brought in again as a new page
    assert ana.post('/api/rspace/deletions', json={'action': 'delete'}).get_json() == {'pages': 1}
    assert _sync()['deleted_there'] == 1
    with pytest.raises(rspace.Gone):
        client.get(f'/documents/{made["id"]}')
    assert _sync()['held'] == 0

    # --- every request went to this server, with this person's key ------------------------------------------------
    assert {c[2] for c in live['calls']} == {KEY}


def test_what_a_person_set_on_a_document_in_rspace_survives_a_write_from_here(as_user, live):
    """
    The notebook's write names the document and gives its text, nothing else. Tags (and their
    ontology data), the form and where the document is are a person's in RSpace: left as they are.
    (RSpace's Inventory clears a sample's tags on a write that leaves them out; documents do not.)
    """
    ana = as_user('ana')
    _root_goes_to(ana, live['out'])
    n = page(ana, 'nbtest tagged')
    assert _sync()['made_there'] == 1
    n = note(ana, n['id'])
    doc_id = int(n['rspace']['global_id'][2:])
    live['client'].put(f'/documents/{doc_id}', {'tags': 'pcr,mouse'})
    before = live['client'].get(f'/documents/{doc_id}')
    assert before['tags'] == 'pcr,mouse' and before['tagMetaData']
    report = _sync()                               # tagging it there is not a change to take over
    assert report['taken'] == 0 and report['conflicts'] == 0 and report['sent'] == 0, report
    calls = len(live['calls'])
    save(ana, note(ana, n['id']), [{'type': 'text', 'html': '<p>Written after it was tagged</p>'}])
    assert _sync()['sent'] == 1
    assert ('PUT', f'/api/v1/documents/{doc_id}', KEY) in live['calls'][calls:]
    after = live['client'].get(f'/documents/{doc_id}')
    assert 'Written after it was tagged' in after['fields'][0]['content'] and after['version'] > before['version']
    for kept in ('tags', 'tagMetaData', 'name', 'parentFolderId', 'signed', 'created'):
        assert after[kept] == before[kept], kept
    assert after['form']['id'] == before['form']['id'] and after['owner']['username'] == before['owner']['username']
    assert [f['id'] for f in after['fields']] == [f['id'] for f in before['fields']]


def test_a_document_that_is_a_page_here_is_tied_not_copied_and_one_that_may_be_is_held(as_user, live):
    """
    Nothing is here twice, against a real RSpace: its own way of writing a text out is no difference,
    the same title with other words waits for its owner, and tying changes nothing on either side.
    """
    ana = as_user('ana')
    client = live['client']
    _root_goes_to(ana, live['out'])
    same = page(ana, 'nbtest Same Page', [{'type': 'text', 'html': '<p>Written <b>once</b>, in both.</p><ul><li>one</li><li>two</li></ul>'}])
    alike = page(ana, 'nbtest alike', [{'type': 'text', 'html': '<p>What Trellis says</p>'}])
    twin = client.post('/documents', {'name': 'NBTEST  same page', 'parentFolderId': live['incoming']['id'],
                                      'fields': [{'content': '<p>Written <strong>once</strong>, in both.</p><ul><li>one</li><li>two</li></ul>'}]})
    other = client.post('/documents', {'name': 'nbtest alike', 'parentFolderId': live['incoming']['id'],
                                       'fields': [{'content': '<p>What RSpace says</p>'}]})
    before = {d['id']: client.get(f'/documents/{d["id"]}') for d in (twin, other)}
    calls = len(live['calls'])
    report = _sync()
    assert (report['linked'], report['asked'], report['made_here'], report['made_there']) == (1, 1, 0, 0), report
    assert not [c for c in live['calls'][calls:] if c[0] in ('POST', 'PUT', 'DELETE') and '/documents' in c[1]]
    state = note(ana, same['id'])['rspace']
    assert (state['state'], state['matched'], state['global_id']) == ('ok', 'same', twin['globalId'])
    assert note(ana, alike['id'])['rspace'] is None
    asked = ana.get('/api/rspace').get_json()['asked']
    assert [(a['doc'], [c['note'] for c in a['candidates']]) for a in asked] == [(other['id'], [alike['id']])]
    for d in (twin, other):                             # neither document was touched
        assert client.get(f'/documents/{d["id"]}')['version'] == before[d['id']]['version']
    assert [r['name'] for r in _in(live, live['out'])] == []        # and no second document made for either page
    # Round after round it waits; then its owner says it is the same page.
    assert (_sync()['asked'], _sync()['made_here']) == (0, 0)
    assert ana.post(f'/api/rspace/held/{other["id"]}', json={'action': 'link'}).get_json() == {'kept': 'link'}
    report = _sync()
    assert (report['linked'], report['conflicts']) == (1, 1), report
    state = note(ana, alike['id'])['rspace']
    assert (state['state'], state['matched'], state['global_id']) == ('conflict', 'chosen', other['globalId'])
    assert 'What RSpace says' in client.get(f'/documents/{other["id"]}')['fields'][0]['content']
    assert 'What Trellis says' in note(ana, alike['id'])['content'][0]['html']
    # The two side by side, as RSpace has it now.
    compared = ana.get(f'/api/notes/{alike["id"]}/rspace/compare').get_json()
    assert [r['kind'] for r in compared['rows']] == ['changed'] and compared['there']['version'] == before[other['id']]['version']
    assert compared['rows'][0]['here'] == [['What', False], ['Trellis', True], ['says', False]]
    assert compared['rows'][0]['there'] == [['What', False], ['RSpace', True], ['says', False]]
    # Decided like any conflict: Trellis's is kept, as a new version of that same document.
    assert ana.post(f'/api/notes/{alike["id"]}/rspace', json={'action': 'keep-trellis'}).status_code == 200
    assert _sync()['sent'] == 1
    after = client.get(f'/documents/{other["id"]}')
    assert 'What Trellis says' in after['fields'][0]['content'] and after['version'] > before[other['id']]['version']
    assert note(ana, alike['id'])['rspace']['state'] == 'ok'
    report = _sync()
    assert (report['made_here'], report['made_there'], report['linked'], report['sent'], report['taken']) == (0, 0, 0, 0, 0), report
    assert sorted(r['name'] for r in _in(live, live['incoming'])) == ['NBTEST  same page', 'nbtest alike']
    assert [r['name'] for r in _in(live, live['out'])] == []
    # The same notes land in RSpace once more (from eLab, say), their pages having documents by now:
    # word for word the page, it is left in RSpace only; other words, it waits. Neither becomes a page.
    again = client.post('/documents', {'name': 'nbtest alike', 'parentFolderId': live['incoming']['id'],
                                       'fields': [{'content': '<p>What Trellis says</p>'}]})
    differs = client.post('/documents', {'name': 'Nbtest Same Page', 'parentFolderId': live['incoming']['id'],
                                         'fields': [{'content': '<p>Migrated from eLab, in other words.</p>'}]})
    was = {d['id']: client.get(f'/documents/{d["id"]}')['version'] for d in (again, differs)}
    report = _sync()
    assert (report['same'], report['asked'], report['made_here'], report['linked']) == (1, 1, 0, 0), report
    data = ana.get('/api/rspace').get_json()
    assert data['left_out'] == 1
    assert [(a['doc'], [(c['note'], c['linked']) for c in a['candidates']]) for a in data['asked']] == [(differs['id'], [(same['id'], True)])]
    assert ana.post(f'/api/rspace/held/{differs["id"]}', json={'action': 'link'}).get_json() == {'kept': 'same'}
    report = _sync()
    assert (report['made_here'], report['asked'], report['sent'], report['taken']) == (0, 0, 0, 0), report
    assert {d: client.get(f'/documents/{d}')['version'] for d in was} == was          # neither was written to
    assert ana.get('/api/rspace').get_json()['left_out'] == 2
    assert note(ana, same['id'])['rspace']['global_id'] == twin['globalId']


@pytest.mark.skipif(not OTHER, reason='RSPACE_LIVE_OTHER_KEY is not set')
def test_another_persons_documents_are_never_taken_or_touched(as_user, live):
    """Someone who can see a colleague's documents in RSpace (their PI) syncs: only their own come in."""
    client = live['client']
    theirs = client.post('/documents', {'name': f'nbtest theirs {live["run"]["name"]}', 'parentFolderId': live['incoming']['id'],
                                        'fields': [{'content': '<p>Not the PI\'s</p>'}]})
    other = rspace.Client(LIVE, OTHER)
    pi = other.get('/userDetails/whoami')
    assert pi['username'] != live['me']['username']
    listed = [d['id'] for d in other.get('/documents', {'pageSize': 100, 'orderBy': 'lastModified desc'})['documents']]
    sees = theirs['id'] in listed                # a PI is given their group's documents in the list
    _connect(live['stocks'], 'ana', OTHER, {'out': 'none', 'in': 'all'})
    ana = as_user('ana')
    before = len(live['calls'])
    report = rspace.sync_user('ana')
    assert not report.get('error'), report
    assert not [c for c in live['calls'][before:] if c[0] != 'GET']              # nothing of anyone's is written
    with connect() as conn:
        linked = {r[0] for r in conn.execute("SELECT rspace_id FROM rspace_links WHERE kind = 'document'")}
        titles = [r[0] for r in conn.execute("SELECT title FROM notes WHERE deleted_at IS NULL")]
    assert theirs['id'] not in linked and not [t for t in titles if t.startswith('nbtest theirs')]
    assert sees, 'this other key does not list the first person\'s documents, so the check proved less than it should'


def _web():
    """RSpace's web pages, signed in as the person: for what its API cannot do (sign, bring back from Deleted)."""
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def web(path, fields):
        req = urllib.request.Request(LIVE + path, data=urllib.parse.urlencode(fields, doseq=True).encode(),
                                     headers={'Origin': LIVE, 'Referer': LIVE + '/', 'X-Requested-With': 'XMLHttpRequest'})
        with opener.open(req, timeout=60) as r:
            return r.read().decode('utf-8', 'replace')
    web('/login', {'username': SIGN_IN[0], 'password': SIGN_IN[1]})
    return web


@pytest.mark.skipif(not all(SIGN_IN), reason='RSPACE_LIVE_USER and RSPACE_LIVE_PASSWORD are not set')
def test_a_document_brought_back_in_rspace_is_in_step_again(as_user, live):
    ana = as_user('ana')
    _root_goes_to(ana, live['out'])
    n = page(ana, 'nbtest restored')
    assert _sync()['made_there'] == 1
    n = note(ana, n['id'])
    doc_id = int(n['rspace']['global_id'][2:])
    live['client'].delete(f'/documents/{doc_id}')
    assert _sync()['held'] == 1 and note(ana, n['id'])['rspace']['hold'] == 'deleted-there'
    said = _web()('/workspace/revisionHistory/restore', {'recordId': doc_id, 'revision': 0, 'deleted': 'true'})
    assert live['client'].get(f'/documents/{doc_id}')['id'] == doc_id, said
    report = _sync()
    assert report['made_there'] == 0 and report['held'] == 0, report
    assert note(ana, n['id'])['rspace']['state'] == 'ok'
    save(ana, note(ana, n['id']), [{'type': 'text', 'html': '<p>On it goes</p>'}])
    assert _sync()['sent'] == 1 and 'On it goes' in _there(live, n)['fields'][0]['content']


@pytest.mark.skipif(not all(SIGN_IN), reason='RSPACE_LIVE_USER and RSPACE_LIVE_PASSWORD are not set')
def test_a_document_signed_in_rspace_is_never_written_to(as_user, live):
    ana = as_user('ana')
    _root_goes_to(ana, live['out'])
    n = page(ana, 'nbtest signed')
    assert _sync()['made_there'] == 1
    n = note(ana, n['id'])
    doc_id = int(n['rspace']['global_id'][2:])
    web = _web()                                 # signing is done in RSpace's web pages
    said = web('/workspace/editor/structuredDocument/ajax/proceedSigning',
               {'recordId': doc_id, 'statement': 'I am the author', 'witnesses[]': 'NoWitnesses', 'password': SIGN_IN[1]})
    assert _there(live, n)['signed'] is True, said
    report = _sync()
    assert report['failed'] == 0 and report['held'] == 0, report
    n = note(ana, n['id'])
    assert n['rspace']['signed'] and n['rspace']['state'] == 'ok'
    save(ana, n, [{'type': 'text', 'html': '<p>An afterthought</p>'}])
    before = len(live['calls'])
    report = _sync()
    assert report['held'] == 1 and report['failed'] == 0 and report['sent'] == 0, report
    held = note(ana, n['id'])['rspace']
    assert held['state'] == 'held' and held['hold'] == 'signed'
    assert 'afterthought' not in _there(live, n)['fields'][0]['content']
    live['wrote_to_signed'] = [c for c in live['calls'][before:] if c[0] == 'PUT']
    # What RSpace itself answers to a write of a signed document, for the record.
    try:
        live['client'].put(f'/documents/{doc_id}', {'fields': [{'content': '<p>forced</p>'}]})
        refused = None
    except rspace.RSpaceError as exc:
        refused = exc
    assert refused is not None and 400 <= refused.status < 500, refused
    print('RSpace refuses a write to a signed document with', refused.status, refused)
