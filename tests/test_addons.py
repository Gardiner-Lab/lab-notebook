"""What add-ons on people's computers send into the notebook (app/addons.py)."""

import io
import json
import sqlite3
import struct
import zlib

import pytest


def _png():
    raw = b'\x00\xff\x00\x00'
    return (b'\x89PNG\r\n\x1a\n'
            + _chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + _chunk(b'IDAT', zlib.compress(raw)) + _chunk(b'IEND', b''))


def _chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)


MP4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 200


@pytest.fixture()
def addon(world, as_user):
    """as_addon('ana') -> a client calling as the Trellis Cam add-on on ana's computer, as the proxy passes it on."""
    conn = sqlite3.connect(world['paths']['suite'])
    conn.execute('CREATE TABLE addons (id TEXT PRIMARY KEY, name TEXT, glyph TEXT, enabled INTEGER)')
    conn.execute("INSERT INTO addons VALUES ('trellis-cam', 'Trellis Cam', 'camera', 1)")
    conn.commit()
    conn.close()

    def make(username, addon_id='trellis-cam'):
        client = as_user(username)
        client.environ_base['HTTP_X_SUITE_ADDON'] = addon_id
        return client
    return make


def send(client, entry, files=()):
    data = {'entry': json.dumps(entry)}
    if files:
        data['file'] = [(io.BytesIO(body), name) for name, body in files]
    return client.post('/api/addons/entries', data=data, content_type='multipart/form-data')


ENTRY = {
    'title': 'Leaf area, plants 1-12',
    'target': {'day': '2026-12-19'},
    'summary': 'Leaf area rises each night.',
    'data': {'computer': 'Lab-Mac', 'path': '/Users/ana/Documents/Trellis Cam/cam-03', 'dataset': 'cam-03, 10-12-2026'},
    'made_with': {'program': 'Trellis Cam', 'version': '0.3.0', 'command': 'python -m trellis_render --fps 24',
                  'parameters': {'fps': 24, 'nights': [3, 9]}, 'made_at': '2026-12-19T14:02:00Z'},
    'files': [{'name': 'figure.png', 'role': 'figure', 'caption': 'Nights 3 to 9'},
              {'name': 'preview.mp4', 'role': 'video'},
              {'name': 'chart_data.csv', 'role': 'data'},
              {'name': 'chart.R', 'role': 'code'},
              {'name': 'log.txt', 'role': 'log'}],
}
FILES = [('figure.png', _png()), ('preview.mp4', MP4), ('chart_data.csv', b'night,area\n3,1.2\n'),
         ('chart.R', b'library(ggplot2)\nggplot(d, aes(night, area)) + geom_line()\n'), ('log.txt', b'done\n')]


def test_an_entry_lands_on_the_day_with_its_figures_data_and_code(addon, as_user):
    r = send(addon('ana'), ENTRY, FILES)
    assert r.status_code == 201, r.get_json()
    result = r.get_json()
    ana = as_user('ana')
    page = ana.get(f"/api/notes/{result['page']}").get_json()['note']
    section = page['content'][-1]
    assert section['type'] == 'section' and section['title'] == 'Leaf area, plants 1-12'
    assert section['source'] == {'kind': 'addon', 'id': 'trellis-cam', 'name': 'Trellis Cam', 'version': None}
    html = section['blocks'][0]['html']
    ids = {f['name']: f['id'] for f in result['files']}
    assert f'<img data-attachment="{ids["figure.png"]}"' in html
    assert f'<video data-attachment="{ids["preview.mp4"]}"' in html          # the preview plays in the page
    # Where the full data is: its path, and the computer it is on.
    assert '<code>/Users/ana/Documents/Trellis Cam/cam-03</code> on <b>Lab-Mac</b> (cam-03, 10-12-2026)' in html
    assert f'data-attachment="{ids["chart_data.csv"]}"' in html
    assert f'data-note="{result["how_made"]}"' in html
    # The day's history says what came from where.
    history = ana.get(f"/api/notes/{result['page']}/revisions").get_json()
    assert 'Leaf area, plants 1-12 from Trellis Cam (add-on)' in json.dumps(history)

    how = ana.get(f"/api/notes/{result['how_made']}").get_json()['note']
    assert how['title'].startswith('How this was made: Leaf area, plants 1-12, ')
    text = how['content'][0]['html']
    for expected in ('Trellis Cam</b> (add-on)', 'python -m trellis_render --fps 24', '"fps": 24',
                     'library(ggplot2)', '<code>chart.R</code>', 'on <b>Lab-Mac</b>', f'data-attachment="{ids["log.txt"]}"'):
        assert expected in text, expected
    assert [p['parent_id'] for p in how['placements']] == [result['page']]


def test_the_video_plays_from_parts(addon, as_user):
    result = send(addon('ana'), ENTRY, FILES).get_json()
    vid = next(f['id'] for f in result['files'] if f['name'] == 'preview.mp4')
    r = as_user('ana').get(f'/api/attachments/{vid}', headers={'Range': 'bytes=0-9'})
    assert r.status_code == 206 and r.data == MP4[:10]
    assert r.headers['Content-Type'] == 'video/mp4' and r.headers['Accept-Ranges'] == 'bytes'


def test_an_entry_can_go_on_a_page_of_theirs(addon, as_user):
    ana = as_user('ana')
    root = ana.get('/api/me').get_json()['notebook']
    page = ana.post('/api/notes', json={'parent_id': root, 'title': 'Growth experiment'}).get_json()['note']
    entry = dict(ENTRY, target={'note': page['id']}, files=[])
    r = send(addon('ana'), entry)
    assert r.status_code == 201 and r.get_json()['page'] == page['id']
    # Not on someone else's page, nor on the notebook itself.
    assert send(addon('ben'), entry).status_code == 403
    assert send(addon('ana'), dict(entry, target={'note': root})).status_code == 403


def test_without_settings_or_code_there_is_no_how_made_page(addon, as_user):
    entry = {'title': 'A photo', 'files': [{'name': 'figure.png', 'role': 'figure'}]}
    result = send(addon('ana'), entry, [('figure.png', _png())]).get_json()
    assert result['how_made'] is None


def test_the_targets_are_titles_only(addon, as_user):
    ana = as_user('ana')
    root = ana.get('/api/me').get_json()['notebook']
    ana.post('/api/notes', json={'parent_id': root, 'title': 'Growth experiment',
                                 'content': [{'type': 'text', 'html': '<p>secret words</p>'}]})
    found = addon('ana').get('/api/addons/targets').get_json()
    assert 'date' in found['today']
    assert 'Growth experiment' in [p['title'] for p in found['pages']]
    assert all(set(p) == {'id', 'title', 'type', 'where', 'updated_at'} for p in found['pages'])
    assert [p['title'] for p in addon('ana').get('/api/addons/targets?q=growth').get_json()['pages']] == ['Growth experiment']
    assert addon('ana').get('/api/addons/targets?q=secret').get_json()['pages'] == []


def test_an_entrys_how_made_page_is_not_offered_as_a_target(addon, as_user):
    ana = as_user('ana')
    root = ana.get('/api/me').get_json()['notebook']
    page = ana.post('/api/notes', json={'parent_id': root, 'title': 'Growth experiment'}).get_json()['note']['id']
    assert send(addon('ana'), dict(ENTRY, target={'note': page}), [('analysis.R', b'x <- 1')]).status_code == 201
    titles = [p['title'] for p in addon('ana').get('/api/addons/targets?q=growth').get_json()['pages']]
    assert titles == ['Growth experiment']


def test_hello_says_who_it_is_connected_as(addon):
    body = addon('ana').get('/api/addons/hello').get_json()
    assert body['username'] == 'ana' and body['addon'] == {'id': 'trellis-cam', 'name': 'Trellis Cam'}


@pytest.mark.parametrize('method,path', [('GET', '/api/me'), ('POST', '/api/notes'), ('POST', '/api/days/import'),
                                         ('GET', '/api/search?q=x'), ('GET', '/')])
def test_an_addon_reaches_nothing_else(addon, method, path):
    assert addon('ana').open(path, method=method).status_code == 403


def test_the_addon_routes_are_for_addons(as_user):
    ana = as_user('ana')
    assert ana.get('/api/addons/hello').status_code == 403
    assert send(ana, ENTRY, FILES).status_code == 403


def test_a_bad_entry_is_refused(addon):
    client = addon('ana')
    assert client.post('/api/addons/entries', data={'entry': 'nonsense'}, content_type='multipart/form-data').status_code == 400
    assert send(client, dict(ENTRY, target={'day': 'soon'})).status_code == 400
    too_many = [(f'f{i}.csv', b'x') for i in range(13)]
    assert send(client, {'title': 'x'}, too_many).status_code == 400


def test_a_large_video_is_refused_as_a_preview(addon, monkeypatch):
    from app import addons
    monkeypatch.setattr(addons, 'MAX_VIDEO_BYTES', 100)
    r = send(addon('ana'), ENTRY, FILES)
    assert r.status_code == 400 and 'smaller preview' in r.get_json()['error']


def test_the_full_data_line_keeps_paths_as_text():
    from app import addons
    line = addons._data_line({'path': '<script>alert(1)</script>', 'computer': 'Lab "Mac"'})
    assert '<script>' not in line and '&lt;script&gt;' in line
    assert addons._data_line({}) == '' and addons._data_line('nonsense') == ''
    assert addons._data_line({'computer': 'Lab-Mac'}) == '<p><b>Full data:</b> on <b>Lab-Mac</b></p>'


def test_a_page_with_an_entry_exports(addon, as_user):
    """On paper the video is listed as a file, and the heading says which add-on it came from."""
    from app import exporting
    result = send(addon('ana'), ENTRY, FILES).get_json()
    ana = as_user('ana')
    for fmt in ('pdf', 'docx'):
        r = ana.post(f"/api/notes/{result['page']}/export", json={'format': fmt, 'timezone': 'Europe/Amsterdam',
                                                                  'origin': 'http://lab.example:8080',
                                                                  'children': False})
        assert r.status_code == 202, r.get_json()
        job = r.get_json()['job']
        exporting.wait(job['id'])
        assert ana.get(f"/api/exports/{job['id']}").get_json()['job']['status'] == 'done'
        if fmt == 'docx':
            import zipfile
            body = ana.get(f"/api/exports/{job['id']}/file").data
            outer = zipfile.ZipFile(io.BytesIO(body))
            # With files attached, the Word document comes in a zip beside them.
            names = outer.namelist()
            docx = outer.read(next(n for n in names if n.endswith('.docx'))) if 'word/document.xml' not in names else body
            assert any(n.endswith('preview.mp4') for n in names) or 'word/document.xml' in names
            xml = zipfile.ZipFile(io.BytesIO(docx)).read('word/document.xml').decode()
            assert 'From Trellis Cam (add-on)' in xml and 'Attachment: preview.mp4' in xml


CITED = {
    'title': 'Two papers on night growth',
    'target': {'day': '2026-12-19'},
    'summary': 'Background for the leaf-area experiment.',
    'citations': [
        {'html': '<div class="csl-entry">Smith, J. (2024). <i>Leaf growth at night</i>. Plant Journal. '
                 'https://doi.org/10.1/leaf<script>alert(1)</script></div>',
         'csl': {'id': 'ABCD1234', 'type': 'article-journal', 'title': 'Leaf growth at night', 'DOI': '10.1/leaf',
                 'author': [{'family': 'Smith', 'given': 'J.'}], 'issued': {'date-parts': [[2024]]}},
         'note': '<p>Uses <b>the same</b> lights as ours.</p><img src=x onerror=alert(1)>'},
        {'csl': {'type': 'book', 'title': 'Plants in the dark', 'container-title': 'Botany series',
                 'author': [{'family': 'Jones', 'given': 'A.'}, {'literal': 'The Night Lab'}],
                 'issued': {'date-parts': [[2019, 5]]}, 'URL': 'https://example.org/dark'}},
    ],
}


def test_citations_are_listed_with_their_links_notes_and_data(addon, as_user):
    result = send(addon('ana'), CITED).get_json()
    ana = as_user('ana')
    page = ana.get(f"/api/notes/{result['page']}").get_json()['note']
    section = page['content'][-1]
    html = section['blocks'][0]['html']
    assert section['title'] == 'Two papers on night growth'
    assert '<i>Leaf growth at night</i>' in html and 'script' not in html and 'onerror' not in html
    # The link the style printed becomes a link; a reference without one gets its own.
    assert '<a href="https://doi.org/10.1/leaf"' in html and html.count('https://doi.org/10.1/leaf') == 2
    assert 'Jones, A., The Night Lab (2019). Plants in the dark. <i>Botany series</i>.' in html
    assert '<a href="https://example.org/dark"' in html
    assert '<blockquote><p>Uses <b>the same</b> lights as ours.</p>' in html
    assert result['how_made'] is None
    names = {f['name']: f['id'] for f in result['files']}
    assert list(names) == ['references-smith-2024.json']
    data = json.loads(ana.get(f"/api/attachments/{names['references-smith-2024.json']}").data)
    assert [r['title'] for r in data] == ['Leaf growth at night', 'Plants in the dark']
    assert [r['id'] for r in data] == ['ABCD1234', 'ref2']


@pytest.mark.parametrize('citations,message', [
    ('Smith 2024', 'must be a list'),
    (['Smith 2024'], 'must be an object'),
    ([{}], 'needs its reference'),
    ([{'csl': {'title': 'x'}}] * 51, 'At most 50'),
    ([{'csl': {'title': 'x' * 30_000}}], 'too long'),
])
def test_citations_that_are_not_are_refused(addon, citations, message):
    r = send(addon('ana'), dict(CITED, citations=citations))
    assert r.status_code == 400 and message in r.get_json()['error']


def test_a_citation_link_must_be_a_web_link(addon, as_user):
    entry = dict(CITED, citations=[{'html': 'A paper', 'url': 'javascript:alert(1)'}])
    result = send(addon('ana'), entry).get_json()
    html = as_user('ana').get(f"/api/notes/{result['page']}").get_json()['note']['content'][-1]['blocks'][0]['html']
    assert 'javascript' not in html and result['files'] == []


def test_a_note_keeps_no_broken_pictures_or_dead_links_and_a_built_reference_has_one_full_stop(addon, as_user):
    entry = dict(CITED, citations=[{
        'csl': {'title': 'Night growth', 'container-title': 'J. Exp. Bot.', 'author': [{'family': 'Lee'}]},
        'note': '<p>See <img data-attachment-key="ABC"> and <a href="javascript:alert(1)">this</a>.</p>'}])
    result = send(addon('ana'), entry).get_json()
    html = as_user('ana').get(f"/api/notes/{result['page']}").get_json()['note']['content'][-1]['blocks'][0]['html']
    assert '<i>J. Exp. Bot.</i>.' in html and 'Bot.</i>..' not in html
    assert '<img' not in html and '[picture in Zotero]' in html
    assert 'and this.' in html and 'javascript' not in html
    assert [f['name'] for f in result['files']] == ['references-lee.json']


def test_made_on_is_in_local_time_and_today_is_offered_once(addon, as_user):
    from app import dates
    from datetime import date, datetime, timezone
    result = send(addon('ana'), ENTRY, [('chart.R', b'x <- 1')]).get_json()
    how = as_user('ana').get(f"/api/notes/{result['how_made']}").get_json()['note']['content'][0]['html']
    local = datetime(2026, 12, 19, 14, 2, tzinfo=timezone.utc).astimezone().strftime('%d-%m-%Y %H:%M')
    assert f'<b>Made on:</b> {local}' in how
    send(addon('ana'), dict(ENTRY, target={}))           # today's page now exists
    titles = [p['title'] for p in addon('ana').get('/api/addons/targets').get_json()['pages']]
    assert dates.day_title(date.today()) not in titles
