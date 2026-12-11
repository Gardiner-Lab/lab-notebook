"""Importing notes exported from elsewhere: folders kept, pictures attached, tables made tables."""

import base64
import hashlib
import io
import zipfile

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


def _me(client):
    return client.get('/api/me').get_json()


def _import(client, parent, files, paths=None):
    data = {'file': [(io.BytesIO(body), name) for name, body in files]}
    if paths:
        data['path'] = paths
    return client.post(f'/api/notes/{parent}/import', data=data, content_type='multipart/form-data')


def _children(client, note_id):
    return client.get(f'/api/notes/{note_id}/children').get_json()['children']


def _note(client, note_id):
    return client.get(f'/api/notes/{note_id}').get_json()['note']


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()


def test_a_zip_of_folders_keeps_its_folders_and_pictures(as_user):
    ana = as_user('ana')
    root = _me(ana)['notebook']
    archive = _zip({
        'Notes/Lab/Cloning.md': '# Cloning\n\nDigest with **BsaI**.\n\n- [x] miniprep\n- [ ] sequence\n\n![gel](attachments/gel.png)\n',
        'Notes/Lab/attachments/gel.png': PNG,
        'Notes/Lab/Plates/Recipes.html': '<html><head><script>alert(1)</script></head><body><h1>LB</h1>'
                                          '<table><tr><th>Component</th><th>g/L</th></tr><tr><td>Tryptone</td><td>10</td></tr></table>'
                                          '<p>Autoclave.</p></body></html>',
        'Notes/Ideas.txt': 'First line\nsecond line\n\nNew paragraph',
        'Notes/stray.pdf': b'%PDF-1.4 stray',
        'Notes/.DS_Store': b'junk',
        '__MACOSX/Notes/._Ideas.txt': b'junk',
    })
    r = _import(ana, root, [('Notes.zip', archive)])
    assert r.status_code == 201, r.get_json()
    out = r.get_json()
    assert (out['pages'], out['folders'], out['attachments']) == (3, 3, 2)

    top = _note(ana, out['root'])
    assert top['title'] == 'Notes' and top['type'] == 'folder'
    assert [a['filename'] for a in top['attachments']] == ['stray.pdf']
    kids = {c['title']: c for c in _children(ana, out['root'])}
    assert set(kids) == {'Lab', 'Ideas'}
    lab = {c['title']: c for c in _children(ana, kids['Lab']['id'])}
    assert set(lab) == {'Cloning', 'Plates'}             # the attachments folder is not a page

    cloning = _note(ana, lab['Cloning']['id'])
    html = cloning['content'][0]['html']
    assert '<h1>Cloning' not in html and '<strong>BsaI</strong>' in html
    assert '☑ miniprep' in html and '☐ sequence' in html
    gel = cloning['attachments'][0]
    assert gel['filename'] == 'gel.png' and f'data-attachment="{gel["id"]}"' in html

    recipes = _note(ana, _children(ana, lab['Plates']['id'])[0]['id'])
    assert [b['type'] for b in recipes['content']] == ['text', 'table', 'text']
    assert 'alert' not in str(recipes['content'])
    table = recipes['content'][1]
    assert [c['name'] for c in table['columns']] == ['Component', 'g/L']
    assert table['rows'][0]['cells'] == ['Tryptone', '10']

    ideas = _note(ana, kids['Ideas']['id'])
    assert ideas['content'][0]['html'] == '<p>First line<br>second line</p><p>New paragraph</p>'


def test_a_folder_chosen_whole_comes_with_its_paths(as_user):
    ana = as_user('ana')
    root = _me(ana)['notebook']
    r = _import(ana, root, [('a.md', b'alpha'), ('b.md', b'beta')], paths=['Export/Sub/a.md', 'Export/b.md'])
    assert r.status_code == 201, r.get_json()
    top = r.get_json()['root']
    assert _note(ana, top)['title'] == 'Export'
    kids = {c['title']: c for c in _children(ana, top)}
    assert set(kids) == {'Sub', 'b'}
    assert [c['title'] for c in _children(ana, kids['Sub']['id'])] == ['a']


def test_evernote_notes_with_their_pictures_and_checkboxes(as_user):
    ana = as_user('ana')
    root = _me(ana)['notebook']
    picture = base64.b64encode(PNG).decode()
    md5 = hashlib.md5(PNG).hexdigest()
    enex = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE en-export SYSTEM "http://xml.evernote.com/pub/evernote-export4.dtd">
<en-export>
  <note><title>Primers to order</title>
    <content><![CDATA[<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE en-note SYSTEM "http://xml.evernote.com/pub/enml2.dtd">
      <en-note><div><en-todo checked="true"/>oJG001</div><div><en-todo/>oJG002</div><en-media hash="{md5}" type="image/png"/></en-note>]]></content>
    <tag>cloning</tag>
    <resource><data encoding="base64">{picture}</data><mime>image/png</mime>
      <resource-attributes><file-name>plate.png</file-name></resource-attributes></resource>
  </note>
  <note><title>Second</title><content><![CDATA[<en-note><p>Hello</p></en-note>]]></content></note>
</en-export>'''.encode()
    r = _import(ana, root, [('Lab book.enex', enex)])
    assert r.status_code == 201, r.get_json()
    out = r.get_json()
    assert out['pages'] == 2 and out['attachments'] == 1
    book = _children(ana, out['root'])
    assert [b['title'] for b in book] == ['Lab book']
    notes = {c['title']: c for c in _children(ana, book[0]['id'])}
    primers = _note(ana, notes['Primers to order']['id'])
    html = ''.join(b.get('html', '') for b in primers['content'])
    assert '☑ oJG001' in html and '☐ oJG002' in html
    assert f'data-attachment="{primers["attachments"][0]["id"]}"' in html
    assert 'Tags: cloning' in html


def test_only_where_you_may_add_and_only_notes(as_user):
    ana, zoe = as_user('ana'), as_user('zoe')
    root = _me(ana)['notebook']
    assert _import(zoe, root, [('a.md', b'x')]).status_code in (403, 404)
    r = _import(ana, root, [('photo.png', PNG)])
    assert r.status_code == 400 and 'No notes found' in r.get_json()['error']
    # Nothing is left behind by an import that failed.
    assert not [c for c in _children(ana, root) if c['title'].startswith('Imported')]
