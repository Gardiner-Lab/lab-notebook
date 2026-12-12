"""Charts drawn from a table's columns (app/chart.py), kept with the table (content.clean_charts)."""

import io
from xml.etree import ElementTree

from app import chart, content


def _table(columns, rows, scale=None, charts=None):
    out = {'columns': [c if isinstance(c, dict) else {'name': c[0], 'kind': c[1]} for c in columns],
           'rows': [{'cells': cells} for cells in rows], 'scale': scale}
    if charts is not None:
        out['charts'] = charts
    return out


def _chart(kind='line', x='A', y=('B',), **more):
    return {'id': 'c1', 'kind': kind, 'x': x, 'y': list(y), 'title': '', 'xLabel': '', 'yLabel': '', **more}


GROWTH = _table([('Time', 'number'), ('OD600', 'number'), ('Dilution', 'number'), ('Corrected', 'formula')],
                [['0', '0.05', '2', ''], ['2', '0.12', '2', ''], ['1', '0.08', '2', ''], ['3', '', '2', '']])
GROWTH['columns'][3]['formula'] = '=B1*C1'


def _points(table, ch):
    return [[(x, y) for x, y, _ in s['points']] for s in chart.series(table, ch)['series']]


def test_a_chart_plots_the_tables_worked_out_values_and_skips_what_is_not_filled_in():
    data = chart.series(GROWTH, _chart(y=('B', 'D')))
    assert data['x'] == {'name': 'Time', 'numeric': True}
    assert [s['name'] for s in data['series']] == ['OD600', 'Corrected']
    # A line is drawn in order along the bottom; the row at time 3 has no OD yet and is left out.
    assert _points(GROWTH, _chart(y=('B', 'D'))) == [[(0, 0.05), (1, 0.08), (2, 0.12)], [(0, 0.1), (1, 0.16), (2, 0.24)]]
    # Points keep the table's order.
    assert _points(GROWTH, _chart('scatter'))[0] == [(0, 0.05), (2, 0.12), (1, 0.08)]


def test_scaled_columns_plot_their_amounts_and_units_name_the_axis():
    t = _table([('Component', 'text'), {'name': 'Per reaction', 'kind': 'scaled', 'unit': 'µL'}],
               [['Buffer', '2'], ['Enzyme', '0.5']], scale={'label': 'Reactions', 'value': 4, 'base': 1})
    data = chart.series(t, _chart('bar'))
    assert data['x']['numeric'] is False and data['categories'] == ['Buffer', 'Enzyme']
    assert data['series'][0]['name'] == 'Per reaction (µL)'
    assert [(x, y) for x, y, _ in data['series'][0]['points']] == [(0, 8), (1, 2)]


def test_words_along_the_bottom_are_places_in_the_tables_order():
    t = _table([('Line', 'text'), ('Height', 'number')],
               [['<b>wt</b>', '10'], ['[GL-S-0001](seed:GL-S-0001)', '7'], ['', '3']])
    data = chart.series(t, _chart('line'))
    assert data['x']['numeric'] is False
    # Formatting dropped, a link read as its label, a row with no name skipped.
    assert data['categories'] == ['wt', 'GL-S-0001']
    assert [(x, y) for x, y, _ in data['series'][0]['points']] == [(0, 10), (1, 7)]


def test_the_drawing_is_svg_with_its_text_escaped():
    # Cells and names are kept as markup: what was typed as <script> is kept as &lt;script&gt;.
    t = _table([('Sample &lt;x&gt;', 'text'), ('Value &amp; more', 'number')], [['a&lt;script&gt;', '1'], ['b', '-2']])
    picture, points = chart.svg(t, _chart('bar', title='Mine <b>'))
    assert points == 2
    ElementTree.fromstring(picture)                      # well-formed
    assert '<script' not in picture and 'a&lt;script&gt;' in picture and 'Mine &lt;b&gt;' in picture
    # Hovering a point says what it is.
    assert 'Value &amp; more: -2 at Sample &lt;x&gt; b (row 2)' in picture


def test_kinds_draw_their_marks():
    line, _ = chart.svg(GROWTH, _chart('line', y=('B', 'D')))
    assert line.count('<polyline') == 2 and 'OD600' in line      # two series: a legend
    scatter, _ = chart.svg(GROWTH, _chart('scatter'))
    assert '<polyline' not in scatter and scatter.count('<circle') == 3
    bars, _ = chart.svg(GROWTH, _chart('bar'))
    assert bars.count('<rect') == 1 + 3                           # the frame, and a bar per row


def test_nothing_to_plot_says_so():
    t = _table([('Time', 'number'), ('OD', 'fill')], [['0', ''], ['1', '']])
    picture, points = chart.svg(t, _chart())
    assert points == 0 and 'Nothing to plot yet' in picture
    ElementTree.fromstring(picture)


def test_one_value_or_all_the_same_still_has_an_axis():
    t = _table([('Time', 'number'), ('OD', 'number')], [['5', '2'], ['5', '2']])
    picture, points = chart.svg(t, _chart('scatter'))
    assert points == 2
    ElementTree.fromstring(picture)


def test_nice_ticks():
    assert chart.nice_ticks(0, 0.24)[2] == [0, 0.05, 0.1, 0.15000000000000002, 0.2, 0.25]
    assert chart.nice_ticks(-3, 17)[:2] == (-5, 20)
    assert chart.tick_label(0.15000000000000002, 0.05) == '0.15'
    assert chart.tick_label(2500000, 500000) == '2.5e+06'
    # A step of 2.5 is written with its half: 7.5, not 8.
    assert [chart.tick_label(t, 2.5) for t in chart.nice_ticks(0, 12)[2]] == ['0', '2.5', '5', '7.5', '10', '12.5']
    assert [chart.tick_label(t, 2) for t in (0, 2, 4)] == ['0', '2', '4']


def test_charts_are_kept_with_the_table_only_as_they_should_be():
    columns = 3
    kept = content.clean_charts([
        {'id': 'ok', 'kind': 'bar', 'x': 'a', 'y': ['B', 'C', 'B', 'A', 'Z'], 'title': 'T' * 500, 'extra': 1},
        {'id': 'no-y', 'kind': 'line', 'x': 'A', 'y': ['A']},
        {'id': 'bad x', 'kind': 'pie', 'x': 'D', 'y': ['B']},
        'not a chart',
        {'id': '<x>', 'kind': 'pie', 'x': 'C', 'y': ['B']},
    ], columns)
    assert kept[0] == {'id': 'ok', 'kind': 'bar', 'x': 'A', 'y': ['B', 'C'], 'title': 'T' * 120, 'xLabel': '', 'yLabel': ''}
    assert len(kept) == 2 and kept[1]['kind'] == 'line' and kept[1]['id'] != '<x>'
    assert len(content.clean_charts([_chart()] * 9, 2)) == content.MAX_CHARTS


def _page(client, title, content):
    notebook = client.get('/api/me').get_json()['notebook']
    r = client.post('/api/notes', json={'parent_id': notebook, 'title': title, 'content': content})
    assert r.status_code == 201, r.get_json()
    return r.get_json()['note']


def test_a_saved_table_keeps_its_charts(as_user):
    ana = as_user('ana')
    table = {'type': 'table', 'title': 'Growth', **_table([('Time', 'number'), ('OD', 'number')], [['0', '1']],
                                                          charts=[_chart(), {'kind': 'line', 'x': 'A', 'y': []}])}
    page = _page(ana, 'Growth curve', [table])
    saved = ana.get(f'/api/notes/{page["id"]}').get_json()['note']['content'][0]
    assert saved['charts'] == [_chart()]
    # A table without charts stays as it was.
    page = _page(ana, 'Plain', [{'type': 'table', **_table([('A', 'text')], [['x']])}])
    assert 'charts' not in ana.get(f'/api/notes/{page["id"]}').get_json()['note']['content'][0]


def test_the_page_asks_for_a_drawing(as_user, world):
    ana = as_user('ana')
    r = ana.post('/api/chart', json={'table': GROWTH, 'chart': _chart(y=('B', 'D'))})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()['points'] == 6 and r.get_json()['svg'].startswith('<svg')
    assert ana.post('/api/chart', json={'table': GROWTH, 'chart': {'x': 'A', 'y': []}}).status_code == 400
    assert ana.post('/api/chart', json={'table': 'junk', 'chart': None}).status_code == 400
    assert world['app'].test_client().post('/api/chart', json={'table': GROWTH, 'chart': _chart()}).status_code == 401


# --- charts in the exports ----------------------------------------------------------------------

def _charted_table():
    return {'id': 't1', 'type': 'table', 'title': 'Growth',
            'columns': [{'name': 'Day', 'kind': 'number'}, {'name': 'OD', 'kind': 'number'}, {'name': 'Note', 'kind': 'text'}],
            'rows': [{'cells': [d, d * 0.3, '']} for d in range(5)],
            'charts': [{'id': 'c1', 'kind': 'line', 'x': 'A', 'y': ['B'], 'title': 'Growth curve'},
                       {'id': 'c2', 'kind': 'bar', 'x': 'C', 'y': ['B']}]}


def test_a_tables_charts_are_drawn_for_the_exports_leaving_out_those_with_nothing_to_plot():
    pictures = chart.of_table(_charted_table())
    assert len(pictures) == 1          # the bar chart's x column is empty in every row
    assert pictures[0].startswith('<svg') and 'Growth curve' in pictures[0]
    assert chart.of_table({'columns': [], 'rows': []}) == []


def test_a_chart_becomes_a_png_for_word_at_twice_its_size():
    from PIL import Image
    data = chart.png(chart.of_table(_charted_table())[0])
    image = Image.open(io.BytesIO(data))
    assert image.format == 'PNG'
    assert image.size == (chart.WIDTH * 2, chart.HEIGHT * 2)


# --- colours chosen for a chart's columns -------------------------------------------------------

def test_a_charts_colours_are_kept_by_column_letter_and_only_good_ones():
    kept = content.clean_charts([{'id': 'c1', 'kind': 'line', 'x': 'A', 'y': ['B', 'C'],
                                  'colors': {'B': '#AA0000', 'C': 'red', 'D': '#00aa00', 'A': '#0000aa'}}], 4)
    assert kept[0]['colors'] == {'B': '#aa0000'}     # lower case; a name, an unplotted or the x column dropped
    plain = content.clean_charts([{'id': 'c1', 'x': 'A', 'y': ['B'], 'colors': {'B': '#zzzzzz'}}], 2)
    assert 'colors' not in plain[0]


def test_a_chosen_colour_draws_its_column_and_the_others_keep_the_palette():
    table = _table([('Day', 'number'), ('WT', 'number'), ('Mutant', 'number')], [[0, 1, 2], [1, 2, 3]])
    picture = chart.svg(table, _chart(y=('B', 'C'), colors={'C': '#123456'}))[0]
    assert '#123456' in picture                     # the mutant's line and markers
    assert chart.PALETTE[0] in picture               # wild type as ever
    assert chart.PALETTE[1] not in picture           # the colour the mutant would have had
    bars = chart.svg(table, _chart(kind='bar', y=('B',), colors={'B': '#654321'}))[0]
    assert 'fill="#654321"' in bars


# --- colour sets (app/palettes.py) ----------------------------------------------------------------

def test_every_set_gives_as_many_colours_as_columns_and_good_ones():
    import re as _re
    from app import palettes
    for name in palettes.SCHEMES:
        for n in range(1, content.MAX_SERIES + 1):
            got = palettes.colours(name, n)
            assert len(got) == n and all(_re.fullmatch(r'#[0-9a-f]{6}', c) for c in got), (name, n)


def test_a_sequential_set_runs_light_to_dark_without_its_palest_and_a_diverging_one_skips_its_middle():
    from app import palettes
    blues = palettes.SCHEMES['Blues']['colors']
    got = palettes.colours('Blues', 3)
    assert got[0] == blues[3] and got[-1] == blues[-1]          # the three palest left out
    assert len(set(palettes.colours('Blues', 6))) == 6
    rdbu = palettes.SCHEMES['RdBu']['colors']
    two = palettes.colours('RdBu', 2)
    assert two == [rdbu[0], rdbu[-1]]
    assert not set(palettes.colours('RdBu', 8)) & {rdbu[4], rdbu[5], rdbu[6]}


def test_a_charts_set_is_kept_if_known_and_colours_its_columns_under_any_chosen_one():
    kept = content.clean_charts([{'id': 'c1', 'x': 'A', 'y': ['B'], 'palette': 'Dark2'}], 2)
    assert kept[0]['palette'] == 'Dark2'
    for odd in ('trellis', 'Rainbow', 5):
        assert 'palette' not in content.clean_charts([{'id': 'c1', 'x': 'A', 'y': ['B'], 'palette': odd}], 2)[0]
    table = _table([('Day', 'number'), ('WT', 'number'), ('Mutant', 'number')], [[0, 1, 2], [1, 2, 3]])
    picture = chart.svg(table, _chart(y=('B', 'C'), palette='Dark2', colors={'C': '#123456'}))[0]
    assert '#1b9e77' in picture and '#123456' in picture        # Dark2's first; the mutant's own colour
    assert '#d95f02' not in picture and chart.PALETTE[0] not in picture


def test_the_editor_gets_the_sets_in_order_the_usual_one_first():
    from app import palettes
    sets = palettes.table(content.MAX_SERIES)
    assert [s['name'] for s in sets][:2] == ['trellis', 'Dark2']
    assert sets[0]['colours'][2] == palettes.TRELLIS[:2]


# --- a person's own colour sets ---------------------------------------------------------------------

def test_a_person_keeps_changes_and_removes_colour_sets_of_their_own(world):
    import pytest
    from app import palettes, people
    ana, ben = people.Person(username='ana'), people.Person(username='ben')
    kept = palettes.save(ana, '  Lab   posters ', ['#AA0000', '#00aa00', '#0000aa'])
    assert kept['name'] == 'Lab posters' and kept['colors'] == ['#aa0000', '#00aa00', '#0000aa']
    assert palettes.mine(ben) == []                                   # one's own, not the lab's
    again = palettes.save(ana, 'Lab posters', ['#111111', '#222222'])  # the same name replaces it
    assert again['id'] == kept['id'] and [s['colors'] for s in palettes.mine(ana)] == [['#111111', '#222222']]
    other = palettes.save(ana, 'Talks', ['#333333', '#444444'])
    palettes.save(ana, 'Lab posters', ['#555555', '#666666'], other['id'])   # renamed over the first: one left
    assert [(s['name'], s['colors']) for s in palettes.mine(ana)] == [('Lab posters', ['#555555', '#666666'])]
    for bad in (['#111111'], ['red', '#222222'], ['#111111'] * 9):
        with pytest.raises(ValueError):
            palettes.save(ana, 'Bad', bad)
    with pytest.raises(ValueError):
        palettes.save(ana, '  ', ['#111111', '#222222'])
    with pytest.raises(LookupError):
        palettes.remove(ben, other['id'])                              # not ben's to remove
    palettes.remove(ana, other['id'])
    assert palettes.mine(ana) == []


def test_a_chart_given_ones_own_set_keeps_its_colours_in_turn():
    kept = content.clean_charts([{'id': 'c1', 'x': 'A', 'y': ['B', 'C', 'D'], 'palette': 'Dark2',
                                  'scheme': ['#AA0000', '#00aa00']}], 4)[0]
    assert kept['scheme'] == ['#aa0000', '#00aa00'] and 'palette' not in kept
    assert 'scheme' not in content.clean_charts([{'id': 'c1', 'x': 'A', 'y': ['B'], 'scheme': ['nope']}], 2)[0]
    table = _table([('Day', 'number'), ('a', 'number'), ('b', 'number'), ('c', 'number')], [[0, 1, 2, 3]])
    shown = [chart.colour_of(kept, k) for k in range(3)]
    assert shown == ['#aa0000', '#00aa00', '#aa0000']                  # taken in turn
    assert '#00aa00' in chart.svg(table, kept)[0]


def test_the_editor_asks_for_the_sets_and_keeps_ones_own_through_the_api(as_user):
    ana = as_user('ana')
    got = ana.get('/notebook/api/chart/palettes').get_json()
    assert got['sets'][0]['name'] == 'trellis' and got['mine'] == []
    made = ana.post('/notebook/api/chart/palettes', json={'name': 'Mine', 'colors': ['#123456', '#654321']})
    assert made.status_code == 201
    set_id = made.get_json()['set']['id']
    assert ana.post('/notebook/api/chart/palettes', json={'name': 'Bad', 'colors': ['#123456']}).status_code == 400
    assert as_user('ben').delete(f'/notebook/api/chart/palettes/{set_id}').status_code == 404
    assert ana.delete(f'/notebook/api/chart/palettes/{set_id}').get_json()['mine'] == []


def test_a_set_shared_with_the_lab_is_offered_to_those_in_it_and_changed_only_by_its_owner(as_user):
    ana, ben, zoe = as_user('ana'), as_user('ben'), as_user('zoe')
    made = ana.post('/notebook/api/chart/palettes', json={'name': 'Lab posters', 'colors': ['#123456', '#654321'], 'shared': True})
    set_id = made.get_json()['set']['id']
    assert made.get_json()['set']['shared'] is True
    ana.post('/notebook/api/chart/palettes', json={'name': 'Private', 'colors': ['#111111', '#222222']})
    seen = ben.get('/notebook/api/chart/palettes').get_json()
    assert [(s['name'], s['owner']) for s in seen['lab']] == [('Lab posters', 'ana')]   # not ana's private one
    assert seen['mine'] == []
    assert zoe.get('/notebook/api/chart/palettes').get_json()['lab'] == []              # another lab
    assert ana.get('/notebook/api/chart/palettes').get_json()['lab'] == []              # not offered back to ana
    # Only ana changes or removes it.
    assert ben.put(f'/notebook/api/chart/palettes/{set_id}', json={'name': 'Mine now', 'colors': ['#000000', '#ffffff']}).status_code == 404
    assert ben.delete(f'/notebook/api/chart/palettes/{set_id}').status_code == 404
    # Changing it without saying keeps it shared; ana can stop sharing it.
    ana.put(f'/notebook/api/chart/palettes/{set_id}', json={'name': 'Lab posters', 'colors': ['#123456', '#abcdef']})
    assert ben.get('/notebook/api/chart/palettes').get_json()['lab'][0]['colors'] == ['#123456', '#abcdef']
    ana.put(f'/notebook/api/chart/palettes/{set_id}', json={'name': 'Lab posters', 'colors': ['#123456', '#abcdef'], 'shared': False})
    assert ben.get('/notebook/api/chart/palettes').get_json()['lab'] == []


def test_someone_in_no_lab_cannot_share_a_set(world):
    import pytest
    from app import palettes, people
    loner = people.Person(username='loner')
    with pytest.raises(ValueError):
        palettes.save(loner, 'Mine', ['#111111', '#222222'], shared=True)
    assert palettes.save(loner, 'Mine', ['#111111', '#222222'])['shared'] is False
