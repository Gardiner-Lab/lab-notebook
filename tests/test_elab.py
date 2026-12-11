"""Protocols chosen from eLabJournal, copied into the lab's library: only when asked, and never twice."""

import pytest

from app import elab

LB_STEPS = [
    {'protStepID': 1, 'name': 'Materials', 'order': 1, 'duration': 0,
     'contents': '<TABLE><TBODY><TR><TD style="BORDER: none">- Tryptone</TD><TD>&nbsp;</TD></TR>'
                 '<TR><TD>- NaCl</TD><TD>58.44 g mol<SUP>-1</SUP></TD></TR></TBODY></TABLE>'},
    {'protStepID': 2, 'name': 'Step 1', 'order': 3, 'duration': 0,
     'contents': 'Prepare {{var:id(755)}} of LB medium by adding:<br><ul><li>{{var:id(52)}} Tryptone</li></ul>'},
    {'protStepID': 3, 'name': 'Step 2', 'order': 4, 'duration': 0,
     'contents': 'Add dH<sub>2</sub>O until the total volume of {var755}<br>'},
    {'protStepID': 4, 'name': 'Experiment Settings', 'order': 2, 'duration': 0,
     'contents': 'Volume: {{var:id(51)}}'},
    {'protStepID': 5, 'name': 'Step 3', 'order': 5, 'duration': 0,
     'contents': 'Autoclave; see <a href="javascript:Protocol.openProtocol(\'Antibiotics \',84)">Antibiotics</a> '
                 '<img src="/members/protocol/handlers/getProtImage.ashx?protFileID=1"><script>x()</script><br>'},
]
LB_VARS = [
    {'varID': 51, 'name': 'VolLB', 'description': 'Amount of LB', 'varType': 'combobox', 'unit': 'L', 'contents': '1\n2\n5'},
    {'varID': 52, 'name': 'MassTryp', 'description': 'Tryptone', 'varType': 'formula', 'unit': 'g', 'contents': 'var755*10'},
    {'varID': 755, 'name': 'VolLB_copy', 'description': 'Volume', 'varType': 'formula', 'unit': 'L', 'contents': 'var51'},
]


class FakeElab:
    def __init__(self):
        self.version = 1
        self.calls = []

    def __call__(self, url, token, path):
        self.calls.append(path)
        listed = [
            {'protID': 29, 'protVersionID': 4, 'version': self.version, 'name': 'LB medium', 'description': 'For E. coli',
             'category': 'Media', 'numSteps': 5, 'deleted': False, 'appViewURL': 'https://uu.elabjournal.com/p/29'},
            {'protID': 84, 'protVersionID': 9, 'version': 1, 'name': 'Antibiotics', 'description': '',
             'category': 'Antibiotics', 'numSteps': 1, 'deleted': False},
            {'protID': 99, 'protVersionID': 10, 'version': 1, 'name': 'Gone', 'category': '', 'numSteps': 0, 'deleted': True},
        ]
        if path == 'protocols':
            return listed
        if path.startswith('protocols/version/4'):
            return {**listed[0], 'steps': LB_STEPS, 'vars': LB_VARS}
        if path.startswith('protocols/version/9'):
            return {**listed[1], 'steps': [{'name': 'Step 1', 'order': 1, 'contents': 'Ampicillin 100 µg/mL'}], 'vars': []}
        raise AssertionError(path)


@pytest.fixture()
def fake(monkeypatch):
    f = FakeElab()
    monkeypatch.setattr(elab, '_fetch', f)
    monkeypatch.setattr(elab, 'connection', lambda person: ('https://uu.elabjournal.com', 'token'))
    return f


def _note(client, note_id):
    return client.get(f'/api/notes/{note_id}').get_json()['note']


def test_listing_imports_nothing(as_user, fake):
    ana = as_user('ana')
    r = ana.get('/api/elab/protocols')
    assert r.status_code == 200
    data = r.get_json()
    assert data['connected'] and [p['name'] for p in data['protocols']] == ['Antibiotics', 'LB medium']
    assert all(p['note'] is None for p in data['protocols'])
    assert not [p for p in ana.get('/api/protocols').get_json().get('protocols', []) if p.get('title') == 'LB medium']


def test_a_chosen_protocol_becomes_a_library_protocol(as_user, fake):
    ana = as_user('ana')
    r = ana.post('/api/elab/import', json={'ids': [84, 29]})
    assert r.status_code == 201, r.get_json()
    out = r.get_json()
    assert (out['added'], out['updated']) == (2, 0)
    lb = _note(ana, out['notes']['29'])
    antibiotics = out['notes']['84']
    assert lb['type'] == 'protocol' and lb['space'] == 'library'
    assert [p['title'] for p in lb['path']][-3:] == ['eLabJournal', 'Media', 'LB medium']

    kinds = [b['type'] for b in lb['content']]
    # intro, Materials (heading + its table), settings step as a step, Step 1 (a list), Steps 2-3 as steps, variables
    assert kinds == ['text', 'text', 'steps', 'text', 'steps', 'text', 'table'], kinds
    intro, materials, settings, step1, simple, note, variables = lb['content']
    assert 'For E. coli' in intro['html'] and 'https://uu.elabjournal.com/p/29' in intro['html']
    # A headerless two-column table (eLab's layout) is lines of text, not a table.
    assert '<h3>Materials</h3><p>- Tryptone</p><p>- NaCl — 58.44 g mol<sup>-1</sup></p>' in materials['html']
    assert settings['items'][0]['html'].startswith('<b>Experiment Settings:</b> Volume: <strong>1 L</strong>')
    assert '<strong>1 L</strong> of LB medium' in step1['html'] and '<strong>10 g</strong> Tryptone' in step1['html']
    texts = [i['html'] for i in simple['items']]
    assert texts[0] == 'Add dH<sub>2</sub>O until the total volume of <strong>1 L</strong>'
    assert f'data-note="{antibiotics}"' in texts[1] and 'in eLabJournal' in texts[1] and 'x()' not in texts[1]
    assert [r['cells'][0] for r in variables['rows']] == ['VolLB', 'MassTryp', 'VolLB_copy']
    assert variables['rows'][1]['cells'][4] == 'VolLB_copy × 10'


def test_importing_again_updates_the_same_copy(as_user, fake):
    ana = as_user('ana')
    first = ana.post('/api/elab/import', json={'ids': [29]}).get_json()
    again = ana.post('/api/elab/import', json={'ids': [29]}).get_json()
    assert again['notes'] == first['notes'] and (again['added'], again['updated']) == (0, 0)
    fake.version = 2
    third = ana.post('/api/elab/import', json={'ids': [29]}).get_json()
    assert third['notes'] == first['notes'] and third['updated'] == 1
    lb = _note(ana, first['notes']['29'])
    assert 'version 2' in lb['content'][0]['html']
    listed = {p['id']: p for p in ana.get('/api/elab/protocols').get_json()['protocols']}
    assert listed[29]['note'] == first['notes']['29'] and listed[84]['note'] is None
    # One eLabJournal folder and one Media folder, however often.
    assert [p['title'] for p in lb['path']][-3:] == ['eLabJournal', 'Media', 'LB medium']


def test_without_a_connection_nothing_is_offered(as_user, monkeypatch):
    monkeypatch.setattr(elab, 'connection', lambda person: None)
    ana = as_user('ana')
    assert ana.get('/api/elab/protocols').get_json() == {'connected': False, 'protocols': []}
    r = ana.post('/api/elab/import', json={'ids': [29]})
    assert r.status_code == 400 and 'Lab Stocks' in r.get_json()['error']


def test_a_failure_in_elab_changes_nothing(as_user, fake, monkeypatch):
    def broken(url, token, path):
        if path.startswith('protocols/version'):
            raise elab.ElabError('eLabJournal could not be reached: timed out')
        return fake(url, token, path)
    monkeypatch.setattr(elab, '_fetch', broken)
    ana = as_user('ana')
    r = ana.post('/api/elab/import', json={'ids': [29]})
    assert r.status_code == 400 and 'could not be reached' in r.get_json()['error']
    assert all(p['note'] is None for p in ana.get('/api/elab/protocols').get_json()['protocols'])


def test_variables_are_worked_out_safely():
    values = elab.variable_values([
        {'varID': 1, 'varType': 'combobox', 'contents': '2\n4'},
        {'varID': 2, 'varType': 'formula', 'contents': '(var1 + 1) * 2 ^ 2'},
        {'varID': 3, 'varType': 'formula', 'contents': '__import__("os").system("x")'},
        {'varID': 4, 'varType': 'formula', 'contents': 'var4 + 1'},
        {'varID': 5, 'varType': 'formula', 'contents': 'var1 / 0'},
    ])
    assert values[1] == (2.0, '2') and values[2] == (12.0, '12')
    assert values[3] == (None, '') and values[4] == (None, '') and values[5] == (None, '')
