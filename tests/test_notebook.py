"""The notebook: days, pages, who may see and change what, history and links."""

import io
import json
import sqlite3
from datetime import date


def _me(client):
    r = client.get('/api/me')
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _lab_admin(world, username):
    """Make them lab admin of their lab (the suite's lab_members, with lab_admin set)."""
    conn = sqlite3.connect(world['paths']['suite'])
    conn.executescript('CREATE TABLE IF NOT EXISTS lab_members (username TEXT, lab_id INTEGER, role TEXT, '
                       'lab_admin INTEGER DEFAULT 0, joined_at TEXT, PRIMARY KEY (username, lab_id));'
                       'INSERT OR IGNORE INTO lab_members SELECT username, lab_id, role, 0, rowid FROM members;')
    conn.execute("UPDATE lab_members SET role = 'lab_lead', lab_admin = 1 WHERE username = ?", (username,))
    conn.commit()
    conn.close()


def _page(client, parent, title='Page', content=None):
    r = client.post('/api/notes', json={'parent_id': parent, 'title': title, 'content': content})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['note']


def test_nothing_without_the_suite_saying_who_you_are(world):
    client = world['app'].test_client()
    assert client.get('/api/me').status_code == 401
    page = client.get('/')
    assert page.status_code == 302 and '/account/login' in page.headers['Location']
    assert client.get('/health').get_json()['status'] == 'healthy'


def test_starting_a_day_files_it_under_year_and_month(as_user):
    ana = as_user('ana')
    r = ana.post('/api/days', json={'date': '2026-10-15'})
    assert r.status_code == 201
    day = r.get_json()['note']
    assert day['title'] == '15-10-2026 Thursday' and day['type'] == 'day'
    assert [p['title'] for p in day['path']] == ["ana's notebook", '2026', 'October 2026', '15-10-2026 Thursday']
    assert {'type': 'label', 'name': 'dateNote', 'value': '2026-10-15'} in [
        {k: a[k] for k in ('type', 'name', 'value')} for a in day['attributes']]

    # The same day again is the same page; today works without a date.
    assert ana.post('/api/days', json={'date': '2026-10-15'}).get_json()['note']['id'] == day['id']
    today = ana.post('/api/days', json={}).get_json()['note']
    assert today['path'][-1]['title'].startswith(date.today().strftime('%d-%m-%Y'))
    assert ana.post('/api/days', json={'date': '15/10/2026'}).status_code == 400


def test_notebooks_are_private_except_to_the_lab_lead(as_user):
    ana, ben, lead, boss, zoe = (as_user(u) for u in ('ana', 'ben', 'lead', 'boss', 'zoe'))
    day = ana.post('/api/days', json={'date': '2026-10-15'}).get_json()['note']

    assert ben.get(f"/api/notes/{day['id']}").status_code == 403      # same lab, not the lead
    assert zoe.get(f"/api/notes/{day['id']}").status_code == 403      # another lab
    seen = lead.get(f"/api/notes/{day['id']}")
    assert seen.status_code == 200 and seen.get_json()['note']['can_edit'] is False
    # An administrator of the suite, in no lab: no more than anyone else.
    assert boss.get(f"/api/notes/{day['id']}").status_code == 403
    # Leads read; only the owner writes.
    assert lead.put(f"/api/notes/{day['id']}", json={'content': []}).status_code == 403

    assert [n['owner'] for n in _me(lead)['others']] == ['ana']
    assert _me(boss)['others'] == []
    assert _me(ben)['others'] == []
    assert _me(zoe)['others'] == []


def test_text_is_cleaned_and_ticks_are_stamped_by_the_server(as_user):
    ana = as_user('ana')
    day = ana.post('/api/days', json={'date': '2026-10-15'}).get_json()['note']
    content = [
        {'id': 't1', 'type': 'text',
         'html': '<p onclick="x()">Hi <script>alert(1)</script><b>bold</b> '
                 '<a data-plasmid="p1" href="javascript:alert(1)">pGFP</a></p>'},
        {'id': 's1', 'type': 'steps', 'title': 'Do',
         'items': [{'id': 'i1', 'text': 'Thaw', 'done': True, 'by': 'someone-else', 'at': '1999-01-01'},
                   {'id': 'i2', 'text': 'Mix', 'done': False}]},
        {'id': 'x', 'type': 'script', 'code': 'evil'},
    ]
    r = ana.put(f"/api/notes/{day['id']}", json={'content': content, 'base_version': day['version']})
    assert r.status_code == 200, r.get_json()
    saved = r.get_json()['note']
    html = saved['content'][0]['html']
    assert '<script' not in html and 'onclick' not in html and 'javascript:' not in html
    assert '<b>bold</b>' in html and 'data-plasmid="p1"' in html
    assert [b['type'] for b in saved['content']] == ['text', 'steps']
    first, second = saved['content'][1]['items']
    assert first['by'] == 'ana' and first['at'] != '1999-01-01', 'a new tick is stamped here, not by the browser'
    assert second['by'] is None

    # Saving again keeps the original tick, whoever saves later.
    again = ana.put(f"/api/notes/{day['id']}", json={'content': saved['content'],
                                                     'base_version': saved['version']}).get_json()['note']
    assert again['content'][1]['items'][0] == first


def test_a_save_from_an_older_version_is_held_back(as_user):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Plan')
    ok = ana.put(f"/api/notes/{page['id']}", json={'title': 'Plan A', 'base_version': page['version']})
    assert ok.status_code == 200
    stale = ana.put(f"/api/notes/{page['id']}", json={'title': 'Plan B', 'base_version': page['version']})
    assert stale.status_code == 409 and stale.get_json()['stale'] is True
    assert stale.get_json()['note']['title'] == 'Plan A'


def test_history_keeps_versions_and_restores_them(as_user, monkeypatch):
    from app import notes
    monkeypatch.setattr(notes, 'REVISION_WINDOW_MINUTES', 0)        # every save its own version
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Gel', [{'type': 'text', 'html': '<p>one</p>'}])
    v = page['version']
    for text in ('two', 'three'):
        v = ana.put(f"/api/notes/{page['id']}", json={'content': [{'type': 'text', 'html': f'<p>{text}</p>'}],
                                                     'base_version': v}).get_json()['note']['version']
    history = ana.get(f"/api/notes/{page['id']}/revisions").get_json()
    assert [r['number'] for r in history['revisions']] == [3, 2, 1] and history['current'] == 3
    assert history['revisions'][0]['changed_by'] == 'ana'

    restored = ana.post(f"/api/notes/{page['id']}/revisions/1/restore").get_json()['note']
    assert restored['content'][0]['html'] == '<p>one</p>' and restored['revision'] == 4
    assert ana.get(f"/api/notes/{page['id']}/revisions").get_json()['revisions'][0]['kind'] == 'restored'
    assert as_user('lead').post(f"/api/notes/{page['id']}/revisions/2/restore").status_code == 403


def test_quick_edits_make_one_version(as_user):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Typing')
    v = page['version']
    for n in range(4):
        v = ana.put(f"/api/notes/{page['id']}", json={'content': [{'type': 'text', 'html': f'<p>{n}</p>'}],
                                                     'base_version': v}).get_json()['note']['version']
    revisions = ana.get(f"/api/notes/{page['id']}/revisions").get_json()['revisions']
    assert [r['number'] for r in revisions] == [2, 1], 'autosaves within minutes fold into one version'


def test_the_protocol_library_is_shared_and_its_authors_keep_it(as_user, world):
    ana, ben, lead, zoe = (as_user(u) for u in ('ana', 'ben', 'lead', 'zoe'))
    library = _me(ana)['library']
    protocols = ana.get(f'/api/notes/{library}/children').get_json()['children']
    assert [p['title'] for p in protocols] == ['How to write a protocol (start here)', 'MoClo Golden Gate assembly']

    mine = _page(ana, library, 'Miniprep', [
        {'type': 'steps', 'items': [{'text': 'Spin down'}]},
        {'type': 'table', 'columns': [{'name': 'Item'}, {'name': 'Done', 'kind': 'check'}],
         'rows': [{'cells': ['Buffer P1', True]}]}])
    assert mine['type'] == 'page'
    proto = ana.post('/api/notes', json={'parent_id': library, 'title': 'Miniprep', 'type': 'protocol'}).get_json()['note']
    assert proto['type'] == 'protocol' and proto['space'] == 'library'

    edit = {'title': 'Miniprep (Qiagen)'}
    assert ben.get(f"/api/notes/{proto['id']}").status_code == 200         # everyone can use it
    assert ben.put(f"/api/notes/{proto['id']}", json=edit).status_code == 403
    assert zoe.put(f"/api/notes/{proto['id']}", json=edit).status_code == 403
    assert lead.put(f"/api/notes/{proto['id']}", json=edit).status_code == 200   # the author's lab lead
    assert ana.put(f"/api/notes/{proto['id']}", json={'title': 'Miniprep v2'}).status_code == 200
    # Only a lab admin changes the protocol MoClo supplied; not an administrator of the suite.
    moclo = protocols[1]['id']
    assert ana.put(f'/api/notes/{moclo}', json=edit).status_code == 403
    assert as_user('boss').put(f'/api/notes/{moclo}', json=edit).status_code == 403
    _lab_admin(world, 'lead')
    assert lead.put(f'/api/notes/{moclo}', json={'title': 'MoClo Golden Gate assembly'}).status_code == 200


def test_a_protocol_goes_into_a_day_as_the_version_used(as_user):
    ana = as_user('ana')
    library = _me(ana)['library']
    moclo = next(c for c in ana.get(f'/api/notes/{library}/children').get_json()['children']
                 if c['title'] == 'MoClo Golden Gate assembly')
    snap = ana.get(f"/api/protocols/{moclo['id']}/snapshot").get_json()['section']
    assert snap['source'] == {'kind': 'protocol', 'id': moclo['id'], 'version': 1,
                              'name': 'MoClo Golden Gate assembly'}
    kinds = [b['type'] for b in snap['blocks']]
    assert 'table' in kinds and 'steps' in kinds

    day = ana.post('/api/days', json={'date': '2026-10-16'}).get_json()['note']
    saved = ana.put(f"/api/notes/{day['id']}", json={'content': [snap], 'base_version': day['version']}).get_json()['note']
    assert saved['content'][0]['source']['version'] == 1
    # The protocol shows the days that used it.
    backlinks = ana.get(f"/api/notes/{moclo['id']}").get_json()['note']['backlinks']
    assert [b['id'] for b in backlinks] == [day['id']]
    # The lead sees it among the backlinks; ben cannot see ana's day, so does not.
    assert as_user('lead').get(f"/api/notes/{moclo['id']}").get_json()['note']['backlinks']
    assert as_user('ben').get(f"/api/notes/{moclo['id']}").get_json()['note']['backlinks'] == []


def test_moclo_reactions_become_active_tables(as_user):
    ana = as_user('ana')
    saved = ana.get('/api/moclo/reactions').get_json()['saved']
    assert [(s['id'], s['title']) for s in saved] == [('s1', 'pGFP L1')]
    section = ana.get('/api/moclo/reactions/s1/section').get_json()['section']
    table = section['blocks'][1]
    assert [c['name'] for c in table['columns']] == ['Component', 'Plasmid size', 'Amount', 'Concentration',
                                                    'DNA', 'Volume', 'Added']
    assert table['columns'][4]['formula'] == '=B*C*660/1000000' and table['columns'][5]['formula'] == '=E/D'
    first = table['rows'][0]['cells']
    assert first[:3] == ['pL1V (acceptor vector)', '5000', '40']
    assert table['rows'][1]['cells'][2] == '80'
    assert table['rows'][-1]['cells'][5] == '=20-SUM(F1:F7)'
    # Someone else's saved assemblies are not theirs to see.
    assert as_user('ben').get('/api/moclo/reactions/s1/section').status_code == 404


def test_plasmids_to_link_follow_the_editors_rules(as_user):
    found = as_user('ana').get('/api/plasmids?q=pGFP').get_json()['plasmids']
    assert [p['id'] for p in found] == ['p1'] and found[0]['length'] == 400
    assert [p['id'] for p in as_user('ben').get('/api/plasmids').get_json()['plasmids']] == ['p1']
    # An administrator of the suite in no lab: none of them.
    assert as_user('boss').get('/api/plasmids').get_json()['plasmids'] == []
    # Shared means shared within the owner's labs: Zoe, in another lab, sees only her own.
    assert {p['id'] for p in as_user('zoe').get('/api/plasmids').get_json()['plasmids']} == {'p2'}


def test_a_note_can_sit_in_two_places_and_move(as_user):
    ana = as_user('ana')
    root = _me(ana)['notebook']
    folder = _page(ana, root, 'Project GFP')
    other = _page(ana, root, 'Results')
    note = _page(ana, folder['id'], 'Western blot')
    r = ana.post(f"/api/notes/{note['id']}/placements", json={'parent_id': other['id']})
    assert r.status_code == 201 and len(r.get_json()['note']['placements']) == 2
    kids = ana.get(f"/api/notes/{other['id']}/children").get_json()['children']
    assert kids[0]['id'] == note['id'] and kids[0]['cloned'] is True

    # Moving: not into itself, and not into someone else's notebook.
    branch = {c['id']: c['branch_id'] for c in ana.get(f'/api/notes/{root}/children').get_json()['children']}
    assert ana.post(f"/api/branches/{branch[folder['id']]}/move", json={'parent_id': note['id']}).status_code == 400
    assert ana.post(f"/api/branches/{branch[other['id']]}/move", json={'parent_id': folder['id']}).status_code == 200
    assert [c['id'] for c in ana.get(f"/api/notes/{folder['id']}/children").get_json()['children']] ==         [note['id'], other['id']]
    ben_root = _me(as_user('ben'))['notebook']
    assert ana.post(f"/api/notes/{note['id']}/placements", json={'parent_id': ben_root}).status_code == 403

    placements = ana.get(f"/api/notes/{note['id']}").get_json()['note']['placements']
    assert ana.delete(f"/api/branches/{placements[0]['branch_id']}").status_code == 200
    assert ana.delete(f"/api/branches/{placements[1]['branch_id']}").status_code == 400   # its last place


def test_attributes_and_deleting(as_user):
    ana = as_user('ana')
    root = _me(ana)['notebook']
    page = _page(ana, root, 'Seeds')
    attr = ana.post(f"/api/notes/{page['id']}/attributes", json={'type': 'label', 'name': '#project', 'value': 'GFP'})
    assert attr.status_code == 201 and attr.get_json()['attribute']['name'] == 'project'
    assert ana.post(f"/api/notes/{page['id']}/attributes", json={'name': 'bad name!'}).status_code == 400
    assert as_user('lead').post(f"/api/notes/{page['id']}/attributes", json={'name': 'x'}).status_code == 403
    found = ana.get('/api/search?q=Seed').get_json()['notes']
    assert [n['id'] for n in found] == [page['id']]
    assert as_user('ben').get('/api/search?q=Seed').get_json()['notes'] == []

    assert ana.delete(f"/api/notes/{page['id']}").status_code == 200
    assert ana.get(f"/api/notes/{page['id']}").status_code == 404
    assert ana.delete(f'/api/notes/{root}').status_code == 403


def test_search_finds_words_in_pages_and_labels(as_user):
    ana, ben, lead = as_user('ana'), as_user('ben'), as_user('lead')
    root = _me(ana)['notebook']
    gel = _page(ana, root, 'Gel run', [
        {'type': 'text', 'html': '<p>Ran the <b>colony PCR</b> products on a 1% agarose gel.</p>'},
        {'type': 'table', 'columns': [{'name': 'Lane'}, {'name': 'Sample'}], 'rows': [{'cells': ['1', 'pGFP clone 4']}]},
        {'type': 'steps', 'items': [{'text': 'Stain with SYBR Safe'}]}])
    _page(ana, root, 'Agarose stock recipe')

    found = ana.get('/api/search?q=agarose').get_json()['notes']
    assert [n['title'] for n in found] == ['Agarose stock recipe', 'Gel run'], 'title matches come first'
    assert 'agarose gel' in found[1]['snippet'] and found[1]['where'] == ''
    # Every word must appear, in text, table cells or steps.
    assert [n['id'] for n in ana.get('/api/search?q=SYBR colony').get_json()['notes']] == [gel['id']]
    assert [n['id'] for n in ana.get('/api/search?q=lane pgfp').get_json()['notes']] == [gel['id']]
    assert ana.get('/api/search?q=<b>').get_json()['notes'] == [], 'markup is not searched'
    # Others find it only where they may open it.
    assert ben.get('/api/search?q=agarose').get_json()['notes'] == []
    assert len(lead.get('/api/search?q=agarose').get_json()['notes']) == 2

    ana.post(f"/api/notes/{gel['id']}/attributes", json={'name': 'project', 'value': 'GFP'})
    assert [n['id'] for n in ana.get('/api/search?q=%23project').get_json()['notes']] == [gel['id']]
    assert [n['id'] for n in ana.get('/api/search?q=%23project=gfp').get_json()['notes']] == [gel['id']]
    assert ana.get('/api/search?q=%23project=RFP').get_json()['notes'] == []

    # Saving changes what is found.
    ana.put(f"/api/notes/{gel['id']}", json={'content': [{'type': 'text', 'html': '<p>Western blot</p>'}]})
    assert [n['id'] for n in ana.get('/api/search?q=agarose').get_json()['notes']] != [gel['id']]
    assert [n['id'] for n in ana.get('/api/search?q=western').get_json()['notes']] == [gel['id']]


def test_search_can_keep_to_your_own_notebook(as_user):
    ana, lead = as_user('ana'), as_user('lead')
    mine = _page(ana, _me(ana)['notebook'], 'Agarose gel')
    lead_page = _page(lead, _me(lead)['notebook'], 'Agarose for the class')
    protocol = ana.post('/api/notes', json={'parent_id': _me(ana)['library'], 'title': 'Agarose protocol',
                                            'type': 'protocol'}).get_json()['note']

    everything = {n['id'] for n in lead.get('/api/search?q=agarose').get_json()['notes']}
    assert {mine['id'], lead_page['id'], protocol['id']} <= everything, 'a lead sees the lab and the library'
    # Only my notebook: neither the lab's pages nor the protocol library.
    assert [n['id'] for n in lead.get('/api/search?q=agarose&own=1').get_json()['notes']] == [lead_page['id']]
    assert [n['id'] for n in ana.get('/api/search?q=agarose&own=1').get_json()['notes']] == [mine['id']]
    ana.post(f"/api/notes/{mine['id']}/attributes", json={'name': 'project', 'value': 'GFP'})
    assert [n['id'] for n in ana.get('/api/search?q=%23project&own=1').get_json()['notes']] == [mine['id']]
    assert lead.get('/api/search?q=%23project&own=1').get_json()['notes'] == []


def test_the_protocol_list_and_favourites(as_user):
    ana, ben = as_user('ana'), as_user('ben')
    library = _me(ana)['library']
    folder = ana.post('/api/notes', json={'parent_id': library, 'title': 'Cloning', 'type': 'folder'}).get_json()['note']
    mini = ana.post('/api/notes', json={'parent_id': folder['id'], 'title': 'Miniprep', 'type': 'protocol',
                                        'content': [{'type': 'steps', 'items': [{'text': 'Lyse with buffer P2'}]}]}).get_json()['note']
    listed = {p['title']: p for p in ben.get('/api/protocols').get_json()['protocols']}
    assert set(listed) == {'How to write a protocol (start here)', 'MoClo Golden Gate assembly', 'Miniprep'}
    assert listed['Miniprep']['folder'] == 'Cloning' and listed['Miniprep']['created_by'] == 'ana'
    assert listed['Miniprep']['can_edit'] is False and listed['Miniprep']['favorite'] is False
    assert [p['title'] for p in ben.get('/api/protocols?q=lyse').get_json()['protocols']] == ['Miniprep']

    # Used on a day: counted.
    day = ana.post('/api/days', json={'date': '2026-10-20'}).get_json()['note']
    snap = ana.get(f"/api/protocols/{mini['id']}/snapshot").get_json()['section']
    ana.put(f"/api/notes/{day['id']}", json={'content': [snap]})
    assert {p['title']: p['uses'] for p in ana.get('/api/protocols').get_json()['protocols']}['Miniprep'] == 1

    # Favourites are each person's own.
    r = ben.put(f"/api/favorites/{mini['id']}")
    assert r.status_code == 200 and [f['title'] for f in r.get_json()['favorites']] == ['Miniprep']
    assert ana.get('/api/favorites').get_json()['favorites'] == []
    assert ben.get(f"/api/notes/{mini['id']}").get_json()['note']['favorite'] is True
    assert {p['title']: p['favorite'] for p in ben.get('/api/protocols').get_json()['protocols']}['Miniprep'] is True
    assert ben.put(f"/api/favorites/{day['id']}").status_code in (400, 403, 404)
    assert ben.delete(f"/api/favorites/{mini['id']}").get_json()['favorites'] == []
    # A deleted protocol leaves the favourites.
    ben.put(f"/api/favorites/{mini['id']}")
    ana.delete(f"/api/notes/{mini['id']}")
    assert ben.get('/api/favorites').get_json()['favorites'] == []


def test_the_how_to_protocol_teaches_by_example(as_user, world):
    ana = as_user('ana')
    found = ana.get('/api/protocols?q=how to write').get_json()['protocols']
    assert [p['title'] for p in found] == ['How to write a protocol (start here)']
    note = ana.get(f"/api/notes/{found[0]['id']}").get_json()['note']
    tables = [b for b in note['content'] if b['type'] == 'table']
    kinds = {c['kind'] for t in tables for c in t['columns']}
    assert kinds == {'text', 'number', 'formula', 'scaled', 'fill', 'check'}, 'every kind of column is shown'
    assert any(t['scale'] for t in tables) and any(b['type'] == 'steps' for b in note['content'])
    assert note['can_edit'] is False and as_user('boss').get(f"/api/notes/{found[0]['id']}").get_json()['note']['can_edit'] is False
    _lab_admin(world, 'lead')
    assert as_user('lead').get(f"/api/notes/{found[0]['id']}").get_json()['note']['can_edit']
    # First in the library, and its marker label stays.
    assert ana.get('/api/protocols').get_json()['protocols'][0]['id'] == found[0]['id']
    seed = next(a for a in note['attributes'] if a['name'] == 'seed')
    assert as_user('lead').delete(f"/api/attributes/{seed['id']}").status_code == 400
    # Found by what it teaches.
    assert found[0]['id'] in [n['id'] for n in ana.get('/api/search?q=master mix').get_json()['notes']]


def test_make_a_copy_to_start_from(as_user, world):
    ana, ben = as_user('ana'), as_user('ben')
    howto = ana.get('/api/protocols?q=how to write').get_json()['protocols'][0]
    r = ben.post(f"/api/notes/{howto['id']}/copy")
    assert r.status_code == 201
    copy = r.get_json()['note']
    assert copy['title'] == 'How to write a protocol (start here) (copy)' and copy['type'] == 'protocol'
    assert copy['space'] == 'library' and copy['created_by'] == 'ben' and copy['can_edit'] is True
    original = ben.get(f"/api/notes/{howto['id']}").get_json()['note']
    assert [b['type'] for b in copy['content']] == [b['type'] for b in original['content']]
    assert {b['id'] for b in copy['content']}.isdisjoint({b['id'] for b in original['content']})

    # A page with ticks: copied into the copier's notebook, without the ticks.
    day = ana.post('/api/days', json={'date': '2026-10-21'}).get_json()['note']
    ana.put(f"/api/notes/{day['id']}", json={'content': [
        {'type': 'steps', 'items': [{'text': 'Thaw', 'done': True}]},
        {'type': 'table', 'columns': [{'name': 'x'}, {'name': 'ok', 'kind': 'check'}], 'rows': [{'cells': ['a', True]}]}]})
    page = ana.post(f"/api/notes/{day['id']}/copy").get_json()['note']
    assert page['type'] == 'page' and page['path'][-2]['id'] == day['path'][-2]['id'], 'beside the original'
    assert page['content'][0]['items'][0]['by'] is None and page['content'][1]['rows'][0]['cells'][1] is None
    # Someone who may only read a notebook copies into their own.
    lead_copy = as_user('lead').post(f"/api/notes/{page['id']}/copy").get_json()['note']
    assert lead_copy['owner'] == 'lead' and lead_copy['path'][0]['title'] == "lead's notebook"
    assert ben.post(f"/api/notes/{page['id']}/copy").status_code == 403


def test_the_database_can_be_read_from_a_read_only_copy(world):
    """The suite's backup opens it read-only: that fails for a database in WAL mode."""
    import sqlite3
    path = world['paths']['notebook']
    assert sqlite3.connect(path).execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
    ro = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    assert ro.execute("SELECT COUNT(*) FROM notes WHERE type = 'protocol'").fetchone()[0] == 2


def test_no_one_sees_into_another_labs_notebooks(as_user):
    """A lab lead reads their own lab's notebooks, never another lab's, by any route."""
    ana, zoe, olead = as_user('ana'), as_user('zoe'), as_user('olead')
    day = ana.post('/api/days', json={'date': '2026-10-22'}).get_json()['note']
    ana.put(f"/api/notes/{day['id']}", json={'content': [{'type': 'text', 'html': '<p>Secret gel result</p>'}]})
    zday = zoe.post('/api/days', json={'date': '2026-10-22'}).get_json()['note']

    # The other lab's lead reads their own lab, and nothing of ana's.
    assert olead.get(f"/api/notes/{zday['id']}").status_code == 200
    assert [n['owner'] for n in _me(olead)['others']] == ['zoe']
    for client in (olead, zoe):
        assert client.get(f"/api/notes/{day['id']}").status_code == 403
        assert client.get(f"/api/notes/{day['id']}/children").status_code == 403
        assert client.get(f"/api/notes/{day['id']}/revisions").status_code == 403
        assert client.get(f"/api/notes/{day['id']}/revisions/1").status_code == 403
        assert client.post(f"/api/notes/{day['id']}/copy").status_code == 403
        assert client.get('/api/search?q=secret').get_json()['notes'] == []
        dated = client.get('/api/search?q=%23dateNote=2026-10-22').get_json()['notes']
        assert all(n['owner'] != 'ana' for n in dated)
    # And ana's lead cannot read the other lab.
    assert as_user('lead').get(f"/api/notes/{zday['id']}").status_code == 403


def test_deleted_notes_can_be_brought_back(as_user):
    ana, ben, lead, boss = (as_user(u) for u in ('ana', 'ben', 'lead', 'boss'))
    root = _me(ana)['notebook']
    project = _page(ana, root, 'Project GFP', [{'type': 'text', 'html': '<p>plan</p>'}])
    gel = _page(ana, project['id'], 'Gel')
    blot = _page(ana, project['id'], 'Blot')
    ana.delete(f"/api/notes/{blot['id']}")            # on its own, first
    ana.delete(f"/api/notes/{project['id']}")         # then the project, with the gel

    listed = {d['title']: d for d in ana.get('/api/deleted').get_json()['deleted']}
    assert {t: (d['pages'], d['deleted_by']) for t, d in listed.items()} == {'Project GFP': (2, 'ana'), 'Blot': (1, 'ana')}
    assert listed['Blot']['was_under'] == 'Project GFP' and listed['Blot']['parent_deleted'] is True
    assert ana.get(f"/api/deleted/{project['id']}").get_json()['note']['content'][0]['html'] == '<p>plan</p>'
    assert ana.get('/api/search?q=gel').get_json()['notes'] == []

    # Others: not ben; ana's lead reads notebooks but does not restore them; nor an administrator.
    assert ben.get('/api/deleted').get_json()['deleted'] == []
    assert ben.post(f"/api/deleted/{project['id']}/restore").status_code == 403
    assert lead.get('/api/deleted').get_json()['deleted'] == []
    assert boss.get('/api/deleted').get_json()['deleted'] == []
    assert boss.post(f"/api/deleted/{blot['id']}/restore").status_code == 403

    # Restoring the project brings the gel back with it, where it was; the blot stays deleted.
    r = ana.post(f"/api/deleted/{project['id']}/restore")
    assert r.status_code == 200 and r.get_json()['note']['path'][-2]['id'] == root
    kids = [c['title'] for c in ana.get(f"/api/notes/{project['id']}/children").get_json()['children']]
    assert kids == ['Gel']
    assert [d['title'] for d in ana.get('/api/deleted').get_json()['deleted']] == ['Blot']

    # Then the blot: back under its project.
    r = ana.post(f"/api/deleted/{blot['id']}/restore")
    assert r.status_code == 200
    assert sorted(c['title'] for c in ana.get(f"/api/notes/{project['id']}/children").get_json()['children']) == ['Blot', 'Gel']
    assert ana.get('/api/deleted').get_json()['deleted'] == []
    assert ana.post(f"/api/deleted/{gel['id']}/restore").status_code == 404


def test_a_note_whose_place_is_gone_comes_back_at_the_top(as_user):
    ana = as_user('ana')
    root = _me(ana)['notebook']
    folder = _page(ana, root, 'Old folder')
    note = _page(ana, folder['id'], 'Keep me')
    ana.delete(f"/api/notes/{note['id']}")
    ana.delete(f"/api/notes/{folder['id']}")
    restored = ana.post(f"/api/deleted/{note['id']}/restore").get_json()['note']
    assert [p['title'] for p in restored['path']] == ["ana's notebook", 'Keep me']

    # A deleted protocol: its author restores it, and it is a favourite again.
    library = _me(ana)['library']
    proto = ana.post('/api/notes', json={'parent_id': library, 'title': 'PCR', 'type': 'protocol'}).get_json()['note']
    as_user('ben').put(f"/api/favorites/{proto['id']}")
    ana.delete(f"/api/notes/{proto['id']}")
    assert as_user('ben').get('/api/favorites').get_json()['favorites'] == []
    assert as_user('lead').get('/api/deleted').get_json()['deleted'][0]['title'] == 'PCR'   # ana's lead may change it
    ana.post(f"/api/deleted/{proto['id']}/restore")
    assert [f['title'] for f in as_user('ben').get('/api/favorites').get_json()['favorites']] == ['PCR']


PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64


def _attach(client, note_id, *files):
    data = {'file': [(io.BytesIO(body), name) for name, body in files]}
    return client.post(f'/api/notes/{note_id}/attachments', data=data, content_type='multipart/form-data')



def test_a_copied_box_brings_its_photos_to_the_page_it_is_pasted_into(as_user):
    ana, zoe = as_user('ana'), as_user('zoe')
    first = _page(ana, _me(ana)['notebook'], 'Gel day')
    second = _page(ana, _me(ana)['notebook'], 'Write-up')
    gel, = _attach(ana, first['id'], ('gel.png', PNG)).get_json()['attachments']
    here, = _attach(ana, second['id'], ('own.png', PNG)).get_json()['attachments']
    theirs = _page(zoe, _me(zoe)['notebook'], 'Private')
    secret, = _attach(zoe, theirs['id'], ('secret.png', PNG)).get_json()['attachments']

    r = ana.post(f"/api/notes/{second['id']}/attachments/copy",
                 json={'ids': [gel['id'], here['id'], secret['id'], 'not-an-id', gel['id']]})
    assert r.status_code == 200
    copied = r.get_json()['copied']
    # Its own copy of the photo from the other page; the one already here stays; one she cannot open is not copied.
    assert list(copied) == [gel['id']] and copied[gel['id']] != gel['id']
    assert {a['filename'] for a in r.get_json()['attachments']} == {'own.png', 'gel.png'}
    assert ana.get(f"/api/attachments/{copied[gel['id']]}").data == PNG
    # Only onto a page she may change.
    assert zoe.post(f"/api/notes/{second['id']}/attachments/copy", json={'ids': [gel['id']]}).status_code == 403

def test_photos_and_files_attach_to_notes(as_user):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Gel photos')
    r = _attach(ana, page['id'], ('gel.png', PNG), ('protocol.pdf', b'%PDF-1.4 test'))
    assert r.status_code == 201
    gel, pdf = r.get_json()['attachments']
    assert (gel['filename'], gel['image'], gel['mime'], gel['created_by']) == ('gel.png', True, 'image/png', 'ana')
    assert pdf['image'] is False and pdf['size'] == len(b'%PDF-1.4 test')
    assert [a['id'] for a in ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments']] == [gel['id'], pdf['id']]

    # A photo shows in the page; anything else only downloads, and is never read as a page.
    shown = ana.get(f"/api/attachments/{gel['id']}")
    assert shown.status_code == 200 and shown.data == PNG and shown.mimetype == 'image/png'
    assert shown.headers['Content-Disposition'].startswith('inline')
    assert shown.headers['X-Content-Type-Options'] == 'nosniff' and 'sandbox' in shown.headers['Content-Security-Policy']
    # A PDF opens in the browser's own viewer.
    got = ana.get(f"/api/attachments/{pdf['id']}")
    assert got.headers['Content-Disposition'].startswith('inline') and got.mimetype == 'application/pdf'
    assert pdf['preview'] is True and pdf['kind'] == 'pdf'
    assert ana.get(f"/api/attachments/{gel['id']}?download").headers['Content-Disposition'].startswith('attachment')

    # Text can show it by its attachment, never by an address of its own.
    saved = ana.put(f"/api/notes/{page['id']}", json={'content': [{'type': 'text', 'html':
        f'<p><img data-attachment="{gel["id"]}" alt="gel" src="https://evil.example/x.png" onerror="alert(1)"></p>'}]}).get_json()['note']
    html = saved['content'][0]['html']
    assert f'data-attachment="{gel["id"]}"' in html and 'src=' not in html and 'onerror' not in html


def test_files_that_could_run_as_a_page_only_download(as_user):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Risky')
    svg, html, fake = _attach(ana, page['id'], ('x.svg', b'<svg onload="alert(1)"/>'),
                              ('x.html', b'<script>alert(1)</script>'), ('photo.png', b'not really a png')).get_json()['attachments']
    for a in (svg, html, fake):
        assert a['image'] is False
        r = ana.get(f"/api/attachments/{a['id']}")
        assert r.headers['Content-Disposition'].startswith('attachment') and r.mimetype == 'application/octet-stream'


def test_3d_models_and_gaussian_splats_open_in_the_3d_viewer(as_user, world):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Scans')
    nl = chr(10)
    files = [('plant.glb', b'glTF' + bytes([2, 0, 0, 0])), ('plant.usdz', b'PK' + bytes([3, 4]) + b'usdc'),
             ('mesh.gltf', b'{}'), ('scan.ply', f'ply{nl}format binary_little_endian 1.0{nl}end_header{nl}'.encode()),
             ('scan.splat', bytes(32)), ('scan.ksplat', bytes(8)), ('scan.spz', bytes([31, 139])), ('scan.sog', b'PK'),
             ('notes.txt', b'not a model')]
    found = {a['filename']: a for a in _attach(ana, page['id'], *files).get_json()['attachments']}
    for name, _ in files[:-1]:
        assert found[name]['model'] is True and found[name]['kind'] == 'model', name
        assert found[name]['image'] is False and found[name]['preview'] is False
    assert found['notes.txt']['model'] is False and found['notes.txt']['kind'] == 'text'
    # The viewer fetches the bytes; they are sent as a download, never as a page.
    r = ana.get(f"/api/attachments/{found['plant.glb']['id']}?download")
    assert r.data.startswith(b'glTF') and r.headers['Content-Disposition'].startswith('attachment')
    assert 'sandbox' in r.headers['Content-Security-Policy']

    # A scan attached before the notebook knew these endings, kept as plain bytes, opens in the viewer too.
    import sqlite3
    with sqlite3.connect(world['paths']['notebook']) as db:
        db.execute("UPDATE attachments SET mime = 'application/octet-stream' WHERE id = ?", (found['scan.spz']['id'],))
    again = {a['filename']: a for a in ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments']}
    assert again['scan.spz']['model'] is True and again['scan.spz']['kind'] == 'model'


def test_who_may_see_and_add_attachments(as_user):
    ana, ben, lead, zoe = (as_user(u) for u in ('ana', 'ben', 'lead', 'zoe'))
    page = _page(ana, _me(ana)['notebook'], 'Private photo')
    att = _attach(ana, page['id'], ('gel.png', PNG)).get_json()['attachments'][0]
    assert lead.get(f"/api/attachments/{att['id']}").status_code == 200         # reads the lab's notebooks
    assert ben.get(f"/api/attachments/{att['id']}").status_code == 403
    assert zoe.get(f"/api/attachments/{att['id']}").status_code == 403
    assert _attach(lead, page['id'], ('x.png', PNG)).status_code == 403          # but does not add
    assert lead.delete(f"/api/attachments/{att['id']}").status_code == 403
    # Protocol photos: the lab sees them, other labs once it is shared with them; the author adds them.
    proto = ana.post('/api/notes', json={'parent_id': _me(ana)['library'], 'title': 'Western', 'type': 'protocol'}).get_json()['note']
    patt = _attach(ana, proto['id'], ('setup.png', PNG)).get_json()['attachments'][0]
    assert ben.get(f"/api/attachments/{patt['id']}").status_code == 200
    assert zoe.get(f"/api/attachments/{patt['id']}").status_code == 403
    ana.post(f"/api/notes/{proto['id']}/shares", json={'target_type': 'lab', 'target': '2'})
    assert zoe.get(f"/api/attachments/{patt['id']}").status_code == 200
    assert _attach(ben, proto['id'], ('x.png', PNG)).status_code == 403


def test_attachment_limits_and_removal(as_user, monkeypatch):
    from app import attachments
    monkeypatch.setattr(attachments, 'MAX_BYTES', 100)
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Limits')
    assert _attach(ana, page['id'], ('big.bin', b'x' * 101)).status_code == 400
    assert _attach(ana, page['id'], ('empty.txt', b'')).status_code == 400
    att = _attach(ana, page['id'], ('../../etc/pass\x00wd', b'abc')).get_json()['attachments'][0]
    assert '/' not in att['filename'] and '\x00' not in att['filename']

    assert ana.delete(f"/api/attachments/{att['id']}").status_code == 200
    assert ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments'] == []
    # Still there for the versions that show it.
    assert ana.get(f"/api/attachments/{att['id']}").status_code == 200
    assert ana.delete(f"/api/attachments/{att['id']}").status_code == 404


def test_a_copy_gets_its_own_attachments(as_user):
    ana = as_user('ana')
    proto = ana.post('/api/notes', json={'parent_id': _me(ana)['library'], 'title': 'Imaging', 'type': 'protocol'}).get_json()['note']
    att = _attach(ana, proto['id'], ('scope.png', PNG)).get_json()['attachments'][0]
    ana.put(f"/api/notes/{proto['id']}", json={'content': [{'type': 'text', 'html': f'<p><img data-attachment="{att["id"]}"></p>'}]})
    copy = as_user('ben').post(f"/api/notes/{proto['id']}/copy").get_json()['note']
    [mine] = copy['attachments']
    assert mine['id'] != att['id'] and mine['filename'] == 'scope.png' and mine['created_by'] == 'ben'
    assert f'data-attachment="{mine["id"]}"' in copy['content'][0]['html']
    assert as_user('ben').get(f"/api/attachments/{mine['id']}").data == PNG



def test_office_documents_and_other_files(as_user):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Documents')
    zipped = b'PK\x03\x04' + b'\x00' * 40          # Office files are zip archives
    files = [('Methods.docx', zipped), ('Lab meeting.pptx', zipped), ('Plate reader.xlsx', zipped),
             ('old.doc', b'\xd0\xcf\x11\xe0 word'), ('counts.csv', b'a,b\n1,2\n'), ('pGFP.gb', b'LOCUS pGFP'),
             ('notes.txt', b'hello'), ('fake.pdf', b'not a pdf')]
    added = {a['filename']: a for a in _attach(ana, page['id'], *files).get_json()['attachments']}
    assert {n: a['kind'] for n, a in added.items()} == {
        'Methods.docx': 'word', 'Lab meeting.pptx': 'powerpoint', 'Plate reader.xlsx': 'excel', 'old.doc': 'word',
        'counts.csv': 'excel', 'pGFP.gb': 'sequence', 'notes.txt': 'text', 'fake.pdf': 'file'}

    # Office files download with their own type and name, so they open in Word or PowerPoint.
    r = ana.get(f"/api/attachments/{added['Methods.docx']['id']}")
    assert r.headers['Content-Disposition'] == "attachment; filename*=UTF-8''Methods.docx"
    assert r.mimetype == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' and r.data == zipped
    r = ana.get(f"/api/attachments/{added['Lab meeting.pptx']['id']}")
    assert r.mimetype.endswith('presentationml.presentation') and "Lab%20meeting.pptx" in r.headers['Content-Disposition']
    # Named like a PDF, but not one: downloaded, not shown.
    r = ana.get(f"/api/attachments/{added['fake.pdf']['id']}")
    assert r.headers['Content-Disposition'].startswith('attachment') and added['fake.pdf']['preview'] is False


def test_links_to_the_seed_bank_are_kept_and_indexed(as_user, world):
    import sqlite3
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Sowing')
    saved = ana.put(f"/api/notes/{page['id']}", json={'content': [{'type': 'text', 'html':
        '<p>Sowed <a data-seed="S-0002" href="javascript:alert(1)">S-0002 35S:GFP-2 T2</a></p>'}]}).get_json()['note']
    html = saved['content'][0]['html']
    assert 'data-seed="S-0002"' in html and 'javascript:' not in html
    conn = sqlite3.connect(world['paths']['notebook'])
    assert conn.execute("SELECT target_id FROM links WHERE note_id = ? AND target_type = 'seed'", (page['id'],)).fetchall() == [('S-0002',)]


def test_links_to_lab_stocks_are_kept_and_indexed(as_user, world):
    import sqlite3
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Miniprep')
    saved = ana.put(f"/api/notes/{page['id']}", json={'content': [{'type': 'text', 'html':
        '<p>From <a data-stock="GL-G-0001">GL-G-0001 pGFP</a>, primer <a data-stock="GL-O-0002">GL-O-0002</a>, '
        '<a data-stock="GL-C-0003">GL-C-0003 Ethanol</a>, <a data-stock="GL-A-0004">GL-A-0004 aGFP</a></p>'}]}).get_json()['note']
    assert 'data-stock="GL-G-0001"' in saved['content'][0]['html']
    conn = sqlite3.connect(world['paths']['notebook'])
    got = sorted(r[0] for r in conn.execute("SELECT target_id FROM links WHERE note_id = ? AND target_type = 'stock'", (page['id'],)))
    assert got == ['GL-A-0004', 'GL-C-0003', 'GL-G-0001', 'GL-O-0002']
    # Exports link each to its page in Lab Stocks.
    from types import SimpleNamespace
    from app.exporting import Context
    ctx = SimpleNamespace(absolute=lambda path: path)
    assert [Context.stock_link(ctx, c).split('#')[1] for c in got] == [
        'antibody=GL-A-0004', 'chemical=GL-C-0003', 'glycerol=GL-G-0001', 'primer=GL-O-0002']


def _png_bytes(colour=(10, 10, 10)):
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', (60, 40), colour).save(out, 'PNG')
    return out.getvalue()


def _mark(client, att_id, marks, picture=None):
    return client.post(f'/api/attachments/{att_id}/markup', content_type='multipart/form-data', data={
        'picture': (io.BytesIO(picture or _png_bytes((200, 0, 0))), 'marked.png'), 'marks': json.dumps(marks)})


def test_a_photo_marked_up_keeps_the_original_and_its_marks(as_user):
    ana, lead = as_user('ana'), as_user('lead')
    page = _page(ana, _me(ana)['notebook'], 'Western')
    photo = _attach(ana, page['id'], ('blot.png', _png_bytes())).get_json()['attachments'][0]
    arrow = {'t': 'arrow', 'c': '#ef4444', 'w': 4, 'p': [5, 5, 30, 20]}
    note = {'t': 'text', 'c': '#ffffff', 'w': 14, 'p': [2, 30], 's': 'band of interest'}

    # Nothing marked yet: the editor opens the photo itself, without marks.
    assert ana.get(f"/api/attachments/{photo['id']}/markup").get_json() == \
        {'id': photo['id'], 'source_id': photo['id'], 'mime': 'image/png', 'marks': []}
    r = _mark(ana, photo['id'], [arrow, note, {'t': 'text', 'c': '#000000', 'w': 9, 'p': [0, 0], 's': '  '}])
    assert r.status_code == 201, r.get_json()
    first = r.get_json()['attachment']
    assert first['filename'] == 'blot (marked up).png' and first['source_id'] == photo['id'] and first['image']
    # The original is kept as it was, beside it.
    assert ana.get(f"/api/attachments/{photo['id']}").data == _png_bytes()
    listed = [a['id'] for a in ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments']]
    assert listed == [photo['id'], first['id']]
    # Opened again: the original, with the marks to change (the empty text dropped).
    again = ana.get(f"/api/attachments/{first['id']}/markup").get_json()
    assert again['source_id'] == photo['id'] and [m['t'] for m in again['marks']] == ['arrow', 'text']

    # Marked up again: the earlier marked-up picture leaves the list (kept for the history).
    second = _mark(ana, first['id'], [arrow]).get_json()['attachment']
    assert second['source_id'] == photo['id']
    listed = [a['id'] for a in ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments']]
    assert listed == [photo['id'], second['id']]
    assert ana.get(f"/api/attachments/{first['id']}").status_code == 200

    # Only who may change the note marks up its photos; nothing but pictures, nor a PDF that cannot be read.
    assert lead.get(f"/api/attachments/{photo['id']}/markup").status_code == 200
    assert _mark(lead, photo['id'], [arrow]).status_code == 403
    pdf = _attach(ana, page['id'], ('scan.pdf', b'%PDF-1.4 x')).get_json()['attachments'][0]
    assert _mark(ana, pdf['id'], [arrow]).status_code == 400
    assert _mark(ana, photo['id'], [arrow], picture=b'<svg onload="x()"/>').status_code == 400
    assert _mark(ana, photo['id'], [{'t': 'script', 'p': [1, 2]}]).status_code == 400
    assert _mark(ana, photo['id'], [{'t': 'pen', 'c': 'red;}', 'p': [1, 2, 3]}]).status_code == 400
    bad_colour = _mark(ana, photo['id'], [{'t': 'pen', 'c': 'url(x)', 'w': 3, 'p': [1, 2, 3, 4]}]).get_json()['attachment']
    assert ana.get(f"/api/attachments/{bad_colour['id']}/markup").get_json()['marks'][0]['c'] == '#ef4444'


def _two_page_pdf():
    """A portrait page, cropped, and a page turned a quarter: the editor sees each as it is shown."""
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=300, height=400).cropbox.lower_left = (20, 30)
    w.add_blank_page(width=300, height=400).rotate(90)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def _shown(pdf_bytes, index):
    import pypdfium2 as pdfium
    return pdfium.PdfDocument(pdf_bytes)[index].render(scale=1).to_pil().convert('RGB')


def test_a_pdf_marked_up_gets_its_marks_drawn_into_a_copy_where_they_were_put(as_user):
    ana, lead = as_user('ana'), as_user('lead')
    page = _page(ana, _me(ana)['notebook'], 'Paper to read')
    original = _two_page_pdf()
    pdf = _attach(ana, page['id'], ('paper.pdf', original)).get_json()['attachments'][0]

    # The editor gets each page's size as shown (cropped; turned), and each page as a picture.
    opened = ana.get(f"/api/attachments/{pdf['id']}/markup").get_json()
    assert opened == {'id': pdf['id'], 'source_id': pdf['id'], 'mime': 'application/pdf', 'marks': [],
                      'pages': [{'w': 280, 'h': 370}, {'w': 400, 'h': 300}]}
    picture = ana.get(f"/api/attachments/{pdf['id']}/pages/1")
    assert picture.status_code == 200 and picture.mimetype == 'image/png'
    from PIL import Image
    assert Image.open(io.BytesIO(picture.data)).size == (1200, 900)
    assert ana.get(f"/api/attachments/{pdf['id']}/pages/2").status_code == 400

    box = {'t': 'rect', 'c': '#ff0000', 'w': 4, 'p': [10, 10, 100, 60], 'pg': 1}
    words = {'t': 'text', 'c': '#0000ff', 'w': 12, 'p': [40, 200], 's': 'see (Fig. 2) 5 µl', 'pg': 0}
    r = ana.post(f"/api/attachments/{pdf['id']}/markup", data={'marks': json.dumps([box, words])})
    assert r.status_code == 201, r.get_json()
    marked = r.get_json()['attachment']
    assert marked['filename'] == 'paper (marked up).pdf' and marked['source_id'] == pdf['id']
    assert marked['mime'] == 'application/pdf'
    data = ana.get(f"/api/attachments/{marked['id']}").data
    # The box is where it was drawn on the turned page; the original is untouched.
    shown = _shown(data, 1)
    assert shown.getpixel((10, 35)) == (255, 0, 0) and shown.getpixel((55, 35)) == (255, 255, 255)
    assert _shown(original, 1).getpixel((10, 35)) == (255, 255, 255)
    assert ana.get(f"/api/attachments/{pdf['id']}").data == original
    # The words are written as words.
    from pypdf import PdfReader
    assert 'see (Fig. 2) 5 µl' in PdfReader(io.BytesIO(data)).pages[0].extract_text()

    # Opened again: the original's pages, with the marks to change; marked again, it replaces the first.
    again = ana.get(f"/api/attachments/{marked['id']}/markup").get_json()
    assert again['source_id'] == pdf['id'] and [m['pg'] for m in again['marks']] == [1, 0]
    assert ana.get(f"/api/attachments/{marked['id']}/pages/0").status_code == 200
    second = ana.post(f"/api/attachments/{marked['id']}/markup", data={'marks': json.dumps([box])}).get_json()['attachment']
    listed = [a['id'] for a in ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments']]
    assert listed == [pdf['id'], second['id']]

    # A damaged PDF that browsers still show (no table of its parts) is mended as it is marked up.
    damaged = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n' \
        b'3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF'
    broken = _attach(ana, page['id'], ('broken.pdf', damaged)).get_json()['attachments'][0]
    mended = ana.post(f"/api/attachments/{broken['id']}/markup", data={'marks': json.dumps([{**box, 'pg': 0}])})
    assert mended.status_code == 201, mended.get_json()
    assert _shown(ana.get(f"/api/attachments/{mended.get_json()['attachment']['id']}").data, 0).getpixel((10, 35)) == (255, 0, 0)

    # A page it does not have, or someone who cannot change the note: refused.
    assert ana.post(f"/api/attachments/{pdf['id']}/markup", data={'marks': json.dumps([{**box, 'pg': 2}])}).status_code == 400
    assert ana.post(f"/api/attachments/{pdf['id']}/markup", data={'marks': json.dumps([{**box, 'pg': '1'}])}).status_code == 400
    assert lead.get(f"/api/attachments/{pdf['id']}/pages/0").status_code == 200
    assert lead.post(f"/api/attachments/{pdf['id']}/markup", data={'marks': json.dumps([box])}).status_code == 403


def test_a_copy_of_a_page_keeps_its_marked_up_photos_marked_from_its_own_originals(as_user):
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Gel')
    photo = _attach(ana, page['id'], ('gel.png', _png_bytes())).get_json()['attachments'][0]
    marked = _mark(ana, photo['id'], [{'t': 'rect', 'c': '#22c55e', 'w': 3, 'p': [1, 1, 20, 20]}]).get_json()['attachment']
    ana.put(f"/api/notes/{page['id']}", json={'content': [{'type': 'text', 'html': f'<p><img data-attachment="{marked["id"]}"></p>'}]})
    copy = ana.post(f"/api/notes/{page['id']}/copy").get_json()['note']
    new_photo, new_marked = copy['attachments']
    assert new_marked['source_id'] == new_photo['id'] and new_photo['id'] != photo['id']
    assert f'data-attachment="{new_marked["id"]}"' in copy['content'][0]['html']
    assert [m['t'] for m in ana.get(f"/api/attachments/{new_marked['id']}/markup").get_json()['marks']] == ['rect']


def test_office_and_text_files_open_in_the_browser(as_user, monkeypatch, world):
    import http.server
    import threading
    calls = []

    class Converter(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            calls.append((self.path, b'filename="results.xlsx"' in body))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'%PDF-1.4 the results')

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Converter)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ana = as_user('ana')
    page = _page(ana, _me(ana)['notebook'], 'Results')
    xlsx = b'PK\x03\x04' + b'\x00' * 40
    sheet, notes_txt, gel = _attach(ana, page['id'], ('results.xlsx', xlsx), ('notes.txt', b'OD 0.6'),
                                    ('gel.png', PNG)).get_json()['attachments']
    # Without the suite's converter an office file only downloads.
    assert (sheet['view'], notes_txt['view'], gel['view']) == (False, True, False)
    assert ana.get(f"/api/attachments/{sheet['id']}?view").headers['Content-Disposition'].startswith('attachment')
    shown = ana.get(f"/api/attachments/{notes_txt['id']}?view")
    assert shown.mimetype == 'text/plain' and shown.data == b'OD 0.6' and 'sandbox' in shown.headers['Content-Security-Policy']
    # A photo asked to be viewed is shown as it always was.
    assert ana.get(f"/api/attachments/{gel['id']}?view").headers['Content-Disposition'].startswith('inline')
    monkeypatch.setenv('CONVERTER_URL', f'http://127.0.0.1:{server.server_port}')
    for _ in range(2):
        pdf = ana.get(f"/api/attachments/{sheet['id']}?view")
        assert pdf.mimetype == 'application/pdf' and pdf.data == b'%PDF-1.4 the results'
        assert pdf.headers['Content-Disposition'] == "inline; filename*=UTF-8''results.xlsx.pdf"
    assert calls == [('/forms/libreoffice/convert', True)], 'converted once, then kept'
    assert ana.get(f"/api/attachments/{sheet['id']}?download").data == xlsx
    server.shutdown()
    monkeypatch.setenv('CONVERTER_URL', 'http://127.0.0.1:9')
    # OpenDocument and RTF files are office files too, shown as a PDF; so is one attached before the
    # notebook knew their endings (kept as plain bytes).
    for name in ('minutes.odt', 'plates.ods', 'talk.odp', 'letter.rtf'):
        f = _attach(ana, page['id'], (name, xlsx + name.encode())).get_json()['attachments'][0]
        assert f['view'] is True and f['kind'] in ('word', 'excel', 'powerpoint'), (name, f)
    import sqlite3
    conn = sqlite3.connect(world['paths']['notebook'])
    conn.execute("UPDATE attachments SET mime = 'application/octet-stream' WHERE id = ?", (f['id'],))
    conn.commit()
    old = next(a for a in ana.get(f"/api/notes/{page['id']}").get_json()['note']['attachments'] if a['id'] == f['id'])
    assert (old['kind'], old['view']) == ('word', True)
    assert ana.get(f"/api/attachments/{f['id']}?view").status_code == 502, 'sent to the converter'
    other = _attach(ana, page['id'], ('other.doc', xlsx + b'x')).get_json()['attachments'][0]
    failed = ana.get(f"/api/attachments/{other['id']}?view")
    assert failed.status_code == 502 and b'Download it' in failed.data


def test_day_pages_are_named_day_first_and_kept_in_date_order(as_user, world):
    import sqlite3
    from app import db
    ana = as_user('ana')
    days = [ana.post('/api/days', json={'date': d}).get_json()['note'] for d in ('2026-09-30', '2026-10-02', '2026-10-15')]
    october = days[-1]['path'][2]['id']
    # Newest first, by date, though 15-10 comes before 02-10 by its letters.
    assert [c['title'] for c in ana.get(f'/api/notes/{october}/children').get_json()['children']] == \
        ['15-10-2026 Thursday', '02-10-2026 Friday']
    year = days[-1]['path'][1]['id']
    assert [c['title'] for c in ana.get(f'/api/notes/{year}/children').get_json()['children']] == ['October 2026', 'September 2026']
    # Pages named the old way are renamed when the notebook starts; a page someone named stays as it is.
    conn = sqlite3.connect(db.path())
    conn.execute("UPDATE notes SET title = '2026-10-15 Thursday' WHERE id = ?", (days[2]['id'],))
    conn.execute("UPDATE notes SET title = '2026-10 October' WHERE id = ?", (october,))
    conn.execute("UPDATE notes SET title = 'Thesis deadline' WHERE id = ?", (days[1]['id'],))
    conn.commit()
    conn.close()
    db.initialize()
    titles = {d['id']: ana.get(f"/api/notes/{d['id']}").get_json()['note']['title'] for d in days}
    assert titles[days[2]['id']] == '15-10-2026 Thursday' and titles[days[1]['id']] == 'Thesis deadline'
    assert ana.get(f'/api/notes/{october}').get_json()['note']['title'] == 'October 2026'


def test_a_page_shows_previews_of_the_notes_under_it(as_user):
    ana = as_user('ana')
    day = ana.post('/api/days', json={'date': '2026-10-15'}).get_json()['note']
    month = day['path'][2]['id']
    long = 'Colony PCR of clones 1 to 8. ' * 30
    ana.put(f"/api/notes/{day['id']}", json={'content': [
        {'type': 'text', 'html': f'<h2>PCR</h2><p>{long}</p><p><img data-attachment="pic1"></p>'}]})
    plain = ana.get(f'/api/notes/{month}/children').get_json()['children'][0]
    assert 'preview' not in plain, 'only when asked for'
    card = ana.get(f'/api/notes/{month}/children?previews=1').get_json()['children'][0]
    assert card['title'] == '15-10-2026 Thursday' and card['picture'] == 'pic1'
    assert card['preview'].startswith('PCR Colony PCR of clones 1 to 8.') and card['preview'].endswith('…')
    assert len(card['preview']) <= 281 and card['child_count'] == 0 and card['updated_by'] == 'ana'
    # A note with no text of its own (the month) shows what is under it: their titles, the first picture.
    year = day['path'][1]['id']
    month_card = ana.get(f'/api/notes/{year}/children?previews=1').get_json()['children'][0]
    assert month_card['child_count'] == 1 and month_card['preview'] == '15-10-2026 Thursday' and month_card['picture'] == 'pic1'


def test_the_about_and_help_pages_are_there_and_point_at_each_other(world):
    client = world['app'].test_client()
    for path, heading in (('/about', 'Lab Notebook'), ('/help', 'How to use the Lab Notebook')):
        r = client.get(path)
        assert r.status_code == 200, path
        assert heading in r.get_data(as_text=True)
    assert '/help' in client.get('/about').get_data(as_text=True)
    assert '/about' in client.get('/help').get_data(as_text=True)


def test_every_page_reaches_the_suite_and_its_other_tools():
    """
    The bar's "Trellis Tools" link must point at the suite, not back at this tool (it once did, which also
    stopped the tool switcher loading, since it looks for the suite beside that link).
    """
    from pathlib import Path
    for page in sorted(Path('app/templates').glob('*.html')):
        html = page.read_text()
        if 'class="tt-bar"' not in html:
            continue
        assert 'class="tt-home" href="{{ links.suite_home }}"' in html, f'{page.name}: home link is not the suite'
        assert 'trellis/modules.js' in html, f'{page.name}: the other tools are not linked'


def test_a_pages_waste_disposal_box_is_kept_as_written(as_user):
    """The box the page keeps at its foot for the chemicals linked on it (notebook.js App.noteDisposal)."""
    ana = as_user('ana')
    day = ana.post('/api/days', json={'date': '2026-11-17'}).get_json()['note']
    box = {'type': 'section', 'title': 'Waste disposal', 'source': {'kind': 'disposal', 'id': '', 'version': None, 'name': ''},
           'blocks': [{'type': 'text', 'html': '<p><a data-stock="GARD-C-0001">GARD-C-0001 Chloroform (CAS 67-66-3)</a>: '
                                               'Halogenated organic waste, yellow can <script>x</script></p>'}]}
    content = [{'type': 'text', 'html': '<p>Extracted with <a data-stock="GARD-C-0001">GARD-C-0001 Chloroform</a></p>'}, box]
    saved = ana.put(f"/api/notes/{day['id']}", json={'content': content, 'base_version': day['version']}).get_json()['note']
    kept = saved['content'][-1]
    assert kept['type'] == 'section' and kept['source']['kind'] == 'disposal' and kept['title'] == 'Waste disposal'
    html = kept['blocks'][0]['html']
    assert 'data-stock="GARD-C-0001"' in html and 'yellow can' in html and '<script>' not in html
    from app import content as content_mod
    assert 'Halogenated organic waste' in content_mod.plain_text(saved['content'])
    assert content_mod.IMPORTED_LABELS['disposal'].startswith('How and where')


def test_steps_and_cells_keep_their_formatting(as_user):
    """Bold, italic, a colour and a marker belong in a step and in a table cell, not only in text.
    Anything outside that subset is dropped, and a step and a cell stay one line."""
    ana = as_user('ana')
    day = ana.post('/api/days', json={'date': '2026-10-20'}).get_json()['note']
    content = [
        {'id': 's1', 'type': 'steps', 'title': 'Do', 'items': [
            {'id': 'i1', 'html': 'Spin at <b>13,000</b> <i>g</i>'},
            # Steps were plain text before they could be formatted: one saved then still reads right.
            {'id': 'i2', 'text': 'Mix well & wait'},
            {'id': 'i3', 'html': '<p onclick="x()">Lyse</p><script>evil()</script>'},
            {'id': 'i4', 'html': 'one<br>two'},
        ]},
        {'id': 'b1', 'type': 'table', 'title': 'T',
         'columns': [{'name': 'Sample', 'kind': 'text'}, {'name': 'OD', 'kind': 'number'}],
         'rows': [{'id': 'r1', 'cells': ['<b>WT</b> <img src=x onerror=y>', '<b>0.61</b>']}]},
    ]
    saved = ana.put(f"/api/notes/{day['id']}",
                    json={'content': content, 'base_version': day['version']}).get_json()['note']
    steps, table = saved['content']
    assert steps['items'][0]['html'] == 'Spin at <b>13,000</b> <i>g</i>'
    assert steps['items'][1]['html'] == 'Mix well &amp; wait', 'an older plain step reads as it was written'
    assert steps['items'][2]['html'] == 'Lyse', 'no scripts, no blocks: a step is one line'
    assert steps['items'][3]['html'] == 'one two', 'a step stays one line'
    assert table['rows'][0]['cells'][0] == '<b>WT</b>', 'a picture is not a cell value'
    assert table['rows'][0]['cells'][1] == '<b>0.61</b>'


def test_a_formatted_cell_is_still_read_as_its_number(as_user):
    """Formatting is not part of what a cell says: the arithmetic and the search see through it."""
    from app import content as content_mod
    from app import sheet
    table = {'columns': [{'name': 'A', 'kind': 'number'}, {'name': 'B', 'kind': 'formula', 'formula': '=A*2'}],
             'rows': [{'id': 'r', 'cells': ['<b>21</b>', '']}]}
    assert sheet.compute(table)[0][1]['value'] == 42
    assert content_mod.cell_text('<b>WT</b> [pGFP](plasmid:p1)') == 'WT pGFP'
    words = content_mod.plain_text([
        {'type': 'steps', 'items': [{'html': 'Spin at <b>13,000</b> g'}]},
        {'type': 'table', 'columns': [{'name': 'Sample', 'kind': 'text'}],
         'rows': [{'cells': ['<mark class="hl-yellow">WT</mark>']}]}])
    assert '13,000' in words and 'WT' in words and '<b>' not in words


def test_a_supplied_protocol_is_brought_up_to_date_unless_the_lab_changed_it(as_user, world, monkeypatch):
    """A protocol supplied with the notebook follows this file when it changes, but only while
    nobody has edited it: a lab's own version of it is theirs and is left alone."""
    from app import sources
    # The supplied list is stood in for here, and put back for the tests that follow.
    monkeypatch.setattr(sources, 'SEEDS', list(sources.SEEDS))
    supplied = lambda blocks: [(sources.MOCLO_PROTOCOL_KEY, 'MoClo Golden Gate assembly',
                                lambda: blocks, 'MoClo Library Tool')]
    ana = as_user('ana')
    found = [p for p in ana.get('/api/protocols').get_json()['protocols']
             if p['title'] == 'MoClo Golden Gate assembly']
    assert found, 'the MoClo protocol is supplied'
    moclo_id = found[0]['id']
    before = ana.get(f'/api/notes/{moclo_id}').get_json()['note']
    assert 'rCutSmart' in content_of(before), 'the supplied protocol follows the lab SOP'

    # Seeding again changes nothing while the protocol is as it was supplied.
    sources.seed_library()
    same = ana.get(f'/api/notes/{moclo_id}').get_json()['note']
    assert same['version'] == before['version'], 'nothing to do, so no new version'

    # A newer supplied protocol reaches a copy nobody has touched.
    monkeypatch.setattr(sources, 'SEEDS', supplied([{'type': 'text', 'html': '<p>A newer MoClo protocol</p>'}]))
    sources.seed_library()
    updated = ana.get(f'/api/notes/{moclo_id}').get_json()['note']
    assert 'A newer MoClo protocol' in content_of(updated) and updated['version'] > before['version']

    # Once a lab changes its copy, a later supplied version leaves it alone.
    _lab_admin(world, 'lead')
    lead = as_user('lead')          # a lab admin may change a protocol supplied with the notebook
    mine = lead.put(f'/api/notes/{moclo_id}',
                    json={'content': [{'type': 'text', 'html': '<p>Our own way</p>'}],
                          'base_version': updated['version']})
    assert mine.status_code == 200, mine.get_json()
    monkeypatch.setattr(sources, 'SEEDS', supplied([{'type': 'text', 'html': '<p>Newer still</p>'}]))
    sources.seed_library()
    kept = ana.get(f'/api/notes/{moclo_id}').get_json()['note']
    assert 'Our own way' in content_of(kept) and 'Newer still' not in content_of(kept)


def content_of(note):
    return json.dumps(note['content'])


def test_a_column_name_keeps_its_formatting_and_the_column_its_width(as_user):
    """A heading can read UV-A with the A underlined, and a column dragged wider stays that wide."""
    ana = as_user('ana')
    note = _page(ana, _me(ana)['notebook'], 'Readings', [
        {'type': 'table',
         'columns': [{'name': 'UV-<u>A</u>', 'kind': 'number', 'width': 180},
                     {'name': 'Note <mark class="hl-blue">check</mark>', 'kind': 'text'}],
         'rows': [{'cells': ['3', 'ok']}]}])
    table = ana.get(f"/api/notes/{note['id']}").get_json()['note']['content'][0]

    # The formatting the notebook keeps for a cell is kept for a heading too.
    assert table['columns'][0]['name'] == 'UV-<u>A</u>'
    assert table['columns'][1]['name'] == 'Note <mark class="hl-blue">check</mark>'
    # A width that was set is kept; one that was never set is left out, so the column works itself out.
    assert table['columns'][0]['width'] == 180
    assert 'width' not in table['columns'][1]


def test_a_column_name_is_searched_by_its_words_not_its_markup(as_user):
    ana = as_user('ana')
    _page(ana, _me(ana)['notebook'], 'Absorbance', [
        {'type': 'table', 'columns': [{'name': 'UV-<u>A</u>', 'kind': 'number'}], 'rows': [{'cells': ['3']}]}])
    found = ana.get('/api/search?q=UV-A').get_json()['notes']
    assert any(n['title'] == 'Absorbance' for n in found)
    # The tags themselves are not words to search for.
    assert not any(n['title'] == 'Absorbance' for n in ana.get('/api/search?q=hl-blue').get_json()['notes'])


def test_a_silly_column_width_is_not_kept(as_user):
    ana = as_user('ana')
    note = _page(ana, _me(ana)['notebook'], 'Wide', [
        {'type': 'table', 'columns': [{'name': 'A', 'width': 99999}, {'name': 'B', 'width': 2}],
         'rows': [{'cells': ['1', '2']}]}])
    columns = ana.get(f"/api/notes/{note['id']}").get_json()['note']['content'][0]['columns']
    assert 'width' not in columns[0] and 'width' not in columns[1]


def _notebook_js():
    from pathlib import Path
    return Path('app/static/js/notebook.js').read_text(encoding='utf-8')


def _modal_source():
    js = _notebook_js()
    start = js.index('function modal(')
    return js[start:js.index('\nfunction ', start + 1)]


def test_a_dialog_closes_on_escape_and_keeps_focus_inside_it():
    """
    Every dialog comes through modal(), and none of them answered Escape; focus also stayed behind in
    the page, so what was typed with a dialog open went into the note underneath it.
    """
    src = _modal_source()
    assert "e.key === 'Escape'" in src, 'Escape must close a dialog'
    assert 'addEventListener(\'keydown\'' in src and 'removeEventListener(\'keydown\'' in src, (
        'the key handler must go when the dialog goes, or closed dialogs keep answering')
    # Only the dialog on top answers Escape, so one opened from another leaves that one open.
    assert ".modal-backdrop')].pop() !== backdrop" in src
    # Focus goes in, round inside, and back out to where it was.
    assert "e.key !== 'Tab'" in src, 'Tab must be kept inside the dialog'
    assert 'returnTo' in src and 'returnTo.focus(' in src, 'focus must go back where it was'
    assert 'dialog.contains(document.activeElement)' in src, (
        "a dialog that focuses its own box (a picker's search) must not have that taken away")


def test_a_dialog_is_named_for_a_screen_reader():
    src = _modal_source()
    assert "'aria-modal': 'true'" in src
    assert "'aria-labelledby': titleId" in src and 'id: titleId' in src


def test_a_tick_in_a_table_can_be_hit_anywhere_in_its_cell():
    """
    Only the 13px box ticked; clicking anywhere else in its cell did nothing, which is easy to miss
    at the bench on a tablet or in gloves.
    """
    js = _notebook_js()
    cell = js[js.index("class: 'cell-check'"):][:700]
    assert 'onclick' in cell and 'box.click()' in cell, 'the whole cell must tick the box'
    assert 'e.target === box' in cell, 'a click on the box itself must not tick it twice'
    assert "box.setAttribute('aria-label'" in js, 'the box must say which column and row it is'


def test_every_way_to_add_something_to_a_page_says_what_it_adds():
    """Five of the insert bar's buttons had a tooltip and five had none."""
    import re
    js = _notebook_js()
    bar = js[js.index("el('div', { class: 'insert-bar' }"):]
    bar = bar[:bar.index('Attach…')]
    labels = re.findall(r"'[^']{0,3}(Text|Table|Steps|Protocol…|MoClo reaction…)'", bar)
    assert set(labels) >= {'Text', 'Table', 'Steps', 'Protocol…', 'MoClo reaction…'}, labels
    for button in re.split(r"el\('button', \{", bar)[1:]:
        head = button[:400]
        assert 'title:' in head, 'an insert button without a tooltip: ' + head[:90]

