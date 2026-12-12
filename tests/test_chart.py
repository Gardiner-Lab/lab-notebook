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
