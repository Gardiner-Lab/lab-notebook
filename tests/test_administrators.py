"""
An administrator of the suite manages accounts and access, on the suite's dashboard. In the
notebook they have no rights of their own: they see their own work, what is shared with them,
and what their role in each of their labs gives them, as anyone else does.
"""

import sqlite3


def _me(client):
    r = client.get('/api/me')
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def _page(client, parent, title='Page', content=None):
    r = client.post('/api/notes', json={'parent_id': parent, 'title': title, 'content': content})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['note']


def _labs(world):
    """
    Gardiner Lab (1): ana and ben members, 'lead' its lab admin, 'adm' an administrator of the
    suite who is a member, 'adml' an administrator who is a lab lead. Other Lab (2): zoe a member,
    olead its lab admin. 'boss' is an administrator of the suite in no lab.
    """
    moclo = sqlite3.connect(world['paths']['moclo'])
    moclo.executemany('INSERT INTO users VALUES (?, ?, 1)', [('adm', 'adm'), ('adml', 'adml')])
    moclo.commit()
    moclo.close()
    conn = sqlite3.connect(world['paths']['suite'])
    conn.executescript("""
        CREATE TABLE lab_members (username TEXT, lab_id INTEGER, role TEXT, lab_admin INTEGER DEFAULT 0,
                                  joined_at TEXT, PRIMARY KEY (username, lab_id));
        INSERT INTO lab_members (username, lab_id, role, lab_admin, joined_at) VALUES
            ('ana', 1, 'member', 0, '1'), ('ben', 1, 'member', 0, '2'), ('lead', 1, 'lab_lead', 1, '3'),
            ('adm', 1, 'member', 0, '4'), ('adml', 1, 'lab_lead', 0, '5'),
            ('zoe', 2, 'member', 0, '6'), ('olead', 2, 'lab_lead', 1, '7');
    """)
    conn.commit()
    conn.close()


def _work(as_user):
    """Ana's day and protocol (Gardiner Lab), zoe's day and protocol (Other Lab), and ana's project."""
    ana, zoe = as_user('ana'), as_user('zoe')
    library = _me(ana)['library']
    out = {
        'ana_day': ana.post('/api/days', json={'date': '2026-10-15'}).get_json()['note'],
        'zoe_day': zoe.post('/api/days', json={'date': '2026-10-15'}).get_json()['note'],
        'ana_proto': ana.post('/api/notes', json={'parent_id': library, 'title': 'Gardiner miniprep',
                                                  'type': 'protocol'}).get_json()['note'],
        'zoe_proto': zoe.post('/api/notes', json={'parent_id': library, 'title': 'Other lab PCR',
                                                  'type': 'protocol'}).get_json()['note'],
    }
    out['ana_page'] = _page(ana, out['ana_day']['id'], 'Westerns', [{'type': 'text', 'html': '<p>secret blot</p>'}])
    gone = _page(ana, out['ana_day']['id'], 'Gel')
    ana.delete(f"/api/notes/{gone['id']}")
    out['ana_deleted'] = gone
    r = ana.post('/api/projects', json={'title': 'Petunia CRISPR', 'members': ['ben']})
    assert r.status_code == 201, r.get_json()
    out['project'] = r.get_json()['project']
    return out


def test_an_administrator_in_no_lab_sees_only_their_own(as_user, world):
    _labs(world)
    w = _work(as_user)
    boss = as_user('boss')

    me = _me(boss)
    assert me['person']['role'] == 'member' and me['person']['is_admin'] is True
    assert me['others'] == [] and me['can_share_notebook'] is False
    # Their own notebook works as anyone's does.
    mine = boss.post('/api/days', json={'date': '2026-10-15'})
    assert mine.status_code == 201 and boss.get(f"/api/notes/{mine.get_json()['note']['id']}").status_code == 200

    # No one else's notebooks, pages, protocols or projects: not to read, change, delete or share.
    for key in ('ana_day', 'zoe_day', 'ana_page', 'ana_proto', 'zoe_proto'):
        assert boss.get(f"/api/notes/{w[key]['id']}").status_code == 403, key
        assert boss.put(f"/api/notes/{w[key]['id']}", json={'title': 'Mine now'}).status_code == 403, key
        assert boss.delete(f"/api/notes/{w[key]['id']}").status_code == 403, key
        assert boss.get(f"/api/notes/{w[key]['id']}/revisions").status_code == 403, key
    assert boss.post(f"/api/notes/{w['ana_day']['id']}/shares",
                     json={'target_type': 'person', 'target': 'boss'}).status_code == 403
    assert boss.post(f"/api/notes/{w['ana_day']['id']}/export", json={'format': 'pdf'}).status_code == 403
    titles = {p['title'] for p in boss.get('/api/protocols').get_json()['protocols']}
    assert not titles & {'Gardiner miniprep', 'Other lab PCR'}
    assert boss.get('/api/search?q=secret').get_json()['notes'] == []

    # Nor what others deleted.
    assert boss.get('/api/deleted').get_json()['deleted'] == []
    assert boss.get(f"/api/deleted/{w['ana_deleted']['id']}").status_code == 403
    assert boss.post(f"/api/deleted/{w['ana_deleted']['id']}/restore").status_code == 403

    # Nor projects they are not a member of.
    pid = w['project']['id']
    assert boss.get('/api/projects').get_json()['projects'] == []
    assert boss.get(f'/api/projects/{pid}').status_code == 403
    assert boss.put(f'/api/projects/{pid}', json={'title': 'Mine'}).status_code == 403
    assert boss.post(f'/api/projects/{pid}/members', json={'username': 'boss'}).status_code == 403
    assert boss.delete(f'/api/projects/{pid}/members/ben').status_code == 403
    assert boss.delete(f'/api/projects/{pid}').status_code == 403

    # Nor plasmids in the editor that are not theirs to see.
    assert boss.get('/api/plasmids').get_json()['plasmids'] == []

    # Nor protocols supplied with the notebook, to change: that is for a lab admin.
    moclo = next(p for p in boss.get('/api/protocols').get_json()['protocols'] if p['title'].startswith('MoClo'))
    assert boss.put(f"/api/notes/{moclo['id']}", json={'title': 'Changed'}).status_code == 403


def test_an_administrator_who_is_a_member_of_a_lab_has_a_members_rights_there(as_user, world):
    _labs(world)
    w = _work(as_user)
    adm = as_user('adm')

    assert _me(adm)['person']['role'] == 'member' and _me(adm)['others'] == []
    # Another member's notebook: closed, in their own lab as in another.
    assert adm.get(f"/api/notes/{w['ana_day']['id']}").status_code == 403
    assert adm.get(f"/api/notes/{w['zoe_day']['id']}").status_code == 403
    # Their lab's protocols: used, as any member does; changed only by the author and their lead.
    seen = adm.get(f"/api/notes/{w['ana_proto']['id']}")
    assert seen.status_code == 200 and seen.get_json()['note']['can_edit'] is False
    assert adm.put(f"/api/notes/{w['ana_proto']['id']}", json={'title': 'x'}).status_code == 403
    # Another lab's: not unless shared.
    assert adm.get(f"/api/notes/{w['zoe_proto']['id']}").status_code == 403
    titles = {p['title'] for p in adm.get('/api/protocols').get_json()['protocols']}
    assert 'Gardiner miniprep' in titles and 'Other lab PCR' not in titles
    # What is shared with them, they see.
    as_user('ana').post(f"/api/notes/{w['ana_page']['id']}/shares", json={'target_type': 'person', 'target': 'adm'})
    assert adm.get(f"/api/notes/{w['ana_page']['id']}").status_code == 200
    assert adm.get('/api/deleted').get_json()['deleted'] == []


def test_an_administrator_who_leads_a_lab_has_a_lab_leads_rights_there_only(as_user, world):
    _labs(world)
    w = _work(as_user)
    adml = as_user('adml')

    me = _me(adml)
    assert me['person']['role'] == 'lab_lead' and me['can_share_notebook'] is True
    assert {n['owner'] for n in me['others']} >= {'ana'} and 'zoe' not in {n['owner'] for n in me['others']}
    # Reads the lab's members' notebooks, as a lab lead does, but does not write in them ...
    seen = adml.get(f"/api/notes/{w['ana_day']['id']}")
    assert seen.status_code == 200 and seen.get_json()['note']['can_edit'] is False
    assert adml.put(f"/api/notes/{w['ana_day']['id']}", json={'content': []}).status_code == 403
    # ... nor the lab admin's (a lab lead does not), nor another lab's.
    lead_day = as_user('lead').post('/api/days', json={'date': '2026-10-15'}).get_json()['note']
    assert adml.get(f"/api/notes/{lead_day['id']}").status_code == 403
    assert adml.get(f"/api/notes/{w['zoe_day']['id']}").status_code == 403
    assert adml.get(f"/api/notes/{w['zoe_proto']['id']}").status_code == 403
    # Changes the lab's protocols as their lead.
    assert adml.put(f"/api/notes/{w['ana_proto']['id']}", json={'title': 'Miniprep v2'}).status_code == 200
    # Still not someone else's deleted pages, nor a project they are not in.
    assert adml.post(f"/api/deleted/{w['ana_deleted']['id']}/restore").status_code == 403
    assert adml.get(f"/api/projects/{w['project']['id']}").status_code == 403


def test_a_lab_admin_looks_after_the_protocols_supplied_with_the_notebook(as_user, world):
    _labs(world)
    ana, lead, olead = as_user('ana'), as_user('lead'), as_user('olead')
    moclo = next(p for p in ana.get('/api/protocols').get_json()['protocols'] if p['title'].startswith('MoClo'))
    assert ana.put(f"/api/notes/{moclo['id']}", json={'title': 'x'}).status_code == 403
    assert as_user('adml').put(f"/api/notes/{moclo['id']}", json={'title': 'x'}).status_code == 403   # a lab lead
    assert lead.put(f"/api/notes/{moclo['id']}", json={'title': 'MoClo Golden Gate assembly'}).status_code == 200
    assert olead.get(f"/api/notes/{moclo['id']}").get_json()['note']['can_edit'] is True


def test_a_project_whose_owner_has_left_is_managed_by_a_lab_admin_of_their_lab(as_user, world):
    _labs(world)
    w = _work(as_user)
    pid = w['project']['id']
    lead, olead, boss, adml = as_user('lead'), as_user('olead'), as_user('boss'), as_user('adml')

    # While ana, who set it up, is still here: not even her lab's lab admin manages it.
    assert lead.get('/api/projects').get_json()['projects'] == []
    assert lead.get(f'/api/projects/{pid}').status_code == 403
    assert lead.put(f'/api/projects/{pid}', json={'title': 'Mine'}).status_code == 403
    assert lead.delete(f'/api/projects/{pid}/members/ben').status_code == 403

    conn = sqlite3.connect(world['paths']['suite'])
    conn.executescript("CREATE TABLE archived (username TEXT PRIMARY KEY, archived_at TEXT, archived_by TEXT);"
                       "INSERT INTO archived VALUES ('ana', '2026-12-01T10:00:00Z', 'lead');")
    conn.commit()
    conn.close()

    # Another lab's lab admin, an administrator in no lab and a lab lead of her lab: still nothing.
    for other in (olead, boss, adml):
        assert other.get('/api/projects').get_json()['projects'] == []
        assert other.get(f'/api/projects/{pid}').status_code == 403
        assert other.put(f'/api/projects/{pid}', json={'title': 'Mine'}).status_code == 403
        assert other.post(f'/api/projects/{pid}/members', json={'username': 'zoe'}).status_code == 403
        assert other.delete(f'/api/projects/{pid}/members/ben').status_code == 403
        assert other.delete(f'/api/projects/{pid}').status_code == 403

    # Her lab's lab admin: finds it, sees it, renames it, invites and takes people off, deletes it.
    listed = lead.get('/api/projects').get_json()['projects']
    assert [p['id'] for p in listed] == [pid] and listed[0]['member'] is False
    seen = lead.get(f'/api/projects/{pid}')
    assert seen.status_code == 200 and seen.get_json()['project']['can_manage'] is True
    assert lead.put(f'/api/projects/{pid}', json={'title': 'Petunia CRISPR (handed over)'}).status_code == 200
    r = lead.post(f'/api/projects/{pid}/members', json={'username': 'zoe'})
    assert r.status_code == 201 and 'zoe' in r.get_json()['project']['members']
    r = lead.delete(f'/api/projects/{pid}/members/ben')
    assert r.status_code == 200 and 'ben' not in r.get_json()['project']['members']
    assert lead.delete(f'/api/projects/{pid}/members/ana').status_code == 400   # whoever set it up stays on it
    assert lead.delete(f'/api/projects/{pid}').status_code in (200, 204)
    assert lead.get(f'/api/projects/{pid}').status_code == 404
