"""Charts drawn from a table's columns (app/chart.py) by R (app/rplot.py), kept with the table (content.clean_charts)."""

import io
import os
import re
import tempfile
from xml.etree import ElementTree

import pytest

from app import chart, content, rplot

pytestmark = pytest.mark.skipif(not rplot.available(), reason='R is not installed (the image and CI have it)')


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


def _hover(picture):
    """The hover targets over a drawing's points or bars: what each says."""
    group = re.search(r'<g class="chart-hover"[^>]*>(.*?)</g></svg>$', picture, re.S)
    return re.findall(r'<title>(.*?)</title>', group.group(1)) if group else []


def test_kinds_draw_their_marks_each_with_its_value_on_hover():
    script, points = chart.code(GROWTH, _chart('line', y=('B', 'D')))
    assert points == 6 and 'geom_line(' in script and 'geom_point(' in script and 'legend.position = "top"' in script
    line, _ = chart.svg(GROWTH, _chart('line', y=('B', 'D')))
    assert 'OD600' in line and len(_hover(line)) == 6               # two series: a legend
    assert 'OD600: 0.12 at Time 2 (row 2)' in _hover(line)
    scatter_code, _ = chart.code(GROWTH, _chart('scatter'))
    assert 'geom_line(' not in scatter_code and 'legend.position = "none"' in scatter_code
    bars, _ = chart.svg(GROWTH, _chart('bar'))
    assert len(_hover(bars)) == 3 and bars.count('<rect x=') >= 3     # a bar per row, each with its value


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
    picture = chart.svg(table, _chart(y=('B', 'C'), colors={'C': '#123456'}))[0].lower()   # R writes #ABCDEF
    assert '#123456' in picture                     # the mutant's line and markers
    assert chart.PALETTE[0] in picture               # wild type as ever
    assert chart.PALETTE[1] not in picture           # the colour the mutant would have had
    bars = chart.svg(table, _chart(kind='bar', y=('B',), colors={'B': '#654321'}))[0].lower()
    assert 'fill: #654321' in bars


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
    picture = chart.svg(table, _chart(y=('B', 'C'), palette='Dark2', colors={'C': '#123456'}))[0].lower()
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
    assert '#00aa00' in chart.svg(table, kept)[0].lower()


def test_the_editor_asks_for_the_sets_and_keeps_ones_own_through_the_api(as_user):
    ana = as_user('ana')
    got = ana.get('/api/chart/palettes').get_json()
    assert got['sets'][0]['name'] == 'trellis' and got['mine'] == []
    made = ana.post('/api/chart/palettes', json={'name': 'Mine', 'colors': ['#123456', '#654321']})
    assert made.status_code == 201
    set_id = made.get_json()['set']['id']
    assert ana.post('/api/chart/palettes', json={'name': 'Bad', 'colors': ['#123456']}).status_code == 400
    assert as_user('ben').delete(f'/api/chart/palettes/{set_id}').status_code == 404
    assert ana.delete(f'/api/chart/palettes/{set_id}').get_json()['mine'] == []


def test_a_set_shared_with_the_lab_is_offered_to_those_in_it_and_changed_only_by_its_owner(as_user):
    ana, ben, zoe = as_user('ana'), as_user('ben'), as_user('zoe')
    made = ana.post('/api/chart/palettes', json={'name': 'Lab posters', 'colors': ['#123456', '#654321'], 'shared': True})
    set_id = made.get_json()['set']['id']
    assert made.get_json()['set']['shared'] is True
    ana.post('/api/chart/palettes', json={'name': 'Private', 'colors': ['#111111', '#222222']})
    seen = ben.get('/api/chart/palettes').get_json()
    assert [(s['name'], s['owner']) for s in seen['lab']] == [('Lab posters', 'ana')]   # not ana's private one
    assert seen['mine'] == []
    assert zoe.get('/api/chart/palettes').get_json()['lab'] == []              # another lab
    assert ana.get('/api/chart/palettes').get_json()['lab'] == []              # not offered back to ana
    # Only ana changes or removes it.
    assert ben.put(f'/api/chart/palettes/{set_id}', json={'name': 'Mine now', 'colors': ['#000000', '#ffffff']}).status_code == 404
    assert ben.delete(f'/api/chart/palettes/{set_id}').status_code == 404
    # Changing it without saying keeps it shared; ana can stop sharing it.
    ana.put(f'/api/chart/palettes/{set_id}', json={'name': 'Lab posters', 'colors': ['#123456', '#abcdef']})
    assert ben.get('/api/chart/palettes').get_json()['lab'][0]['colors'] == ['#123456', '#abcdef']
    ana.put(f'/api/chart/palettes/{set_id}', json={'name': 'Lab posters', 'colors': ['#123456', '#abcdef'], 'shared': False})
    assert ben.get('/api/chart/palettes').get_json()['lab'] == []


def test_someone_in_no_lab_cannot_share_a_set(world):
    import pytest
    from app import palettes, people
    loner = people.Person(username='loner')
    with pytest.raises(ValueError):
        palettes.save(loner, 'Mine', ['#111111', '#222222'], shared=True)
    assert palettes.save(loner, 'Mine', ['#111111', '#222222'])['shared'] is False


# --- the analysis, by R -------------------------------------------------------------------------

REPEATS = _table([('Hour', 'number'), ('OD', 'number'), ('SD', 'number')],
                 [['0', '0.1', '0.01'], ['0', '0.3', '0.02'], ['1', '0.4', '0.01'], ['1', '0.6', '0.03'], ['2', '0.8', '']])


def test_combined_repeats_are_their_mean_with_the_sd_or_se():
    out = chart.run(REPEATS, _chart('scatter', combine=True, spread='sd'))['output']
    # Hour 0: mean 0.2, SD 0.1414; hour 2 has one row, so no SD.
    assert re.search(r'OD 0 0\.2 0\.1414\d* 2 1, 2', out) and re.search(r'OD 2 0\.8 +NA 1 +5', out), out
    se = chart.run(REPEATS, _chart('scatter', combine=True, spread='se'))['output']
    assert re.search(r'OD 0 0\.2 0\.1 2 1, 2', se), se
    hover = _hover(chart.svg(REPEATS, _chart('scatter', combine=True))[0])
    assert 'OD: 0.2 ± 0.1414 at Hour 0 (row 1, 2), mean of 2' in hover and len(hover) == 3


def test_a_fitted_line_is_the_same_as_slope_and_intercept_in_a_table():
    t = _table([('x', 'number'), ('y', 'number')], [[str(k + 1), y] for k, y in enumerate(['2', '4', '5', '4', '5'])])
    script, _ = chart.code(t, _chart('scatter', fit='linear'))
    assert 'lm(y ~ x' in script and 'geom_smooth(' in script
    out = chart.run(t, _chart('scatter', fit='linear'))['output']
    assert re.search(r'y +2\.2 +0\.6 +0\.6 +5', out), out                 # intercept, slope, R², n: as SLOPE etc.
    assert 'y = 2.2 + 0.6 × x, R² = 0.600' in chart.svg(t, _chart('scatter', fit='linear'))[0]   # the equation under the chart


def test_log_axes_leave_out_what_they_cannot_show_and_fit_through_logarithms():
    t = _table([('Hour', 'number'), ('OD', 'number')], [['0', '0'], ['1', '0.1'], ['2', '0.2'], ['3', '0.4']])
    script, _ = chart.code(t, _chart('line', fit='linear', logY=True))
    assert 'lm(log10(y) ~ x' in script and 'scale_y_log10()' in script
    out = chart.run(t, _chart('line', fit='linear', logY=True))['output']
    assert 'Left out 1 value(s) of 0 or less' in out
    assert re.search(r'OD +-1\.30103 +0\.30103', out), out                         # doubling each hour
    assert len(_hover(chart.svg(t, _chart('line', logY=True))[0])) == 3


def test_error_bars_come_from_the_column_chosen_for_them():
    script, _ = chart.code(REPEATS, _chart('scatter', err={'B': 'C'}))
    assert 'err = abs(data$SD)' in script and 'geom_errorbar(' in script
    assert 'OD: 0.3 ± 0.02 at Hour 0 (row 2)' in _hover(chart.svg(REPEATS, _chart('scatter', err={'B': 'C'}))[0])


def test_the_analysis_is_kept_only_as_it_may_be():
    kept = content.clean_charts([{'id': 'c1', 'kind': 'line', 'x': 'A', 'y': ['B', 'C'], 'err': {'B': 'D', 'C': 'C', 'Z': 'B'},
                                  'fit': 'linear', 'logX': True, 'logY': 'yes', 'spread': 'se'}], 4)[0]
    assert kept['err'] == {'B': 'D'} and kept['fit'] == 'linear' and kept['logX'] is True
    assert 'logY' not in kept and 'combine' not in kept and 'spread' not in kept
    combined = content.clean_charts([{'id': 'c1', 'kind': 'bar', 'x': 'A', 'y': ['B'], 'err': {'B': 'C'}, 'combine': True,
                                      'spread': 'nope', 'fit': 'linear', 'logX': True, 'logY': True}], 3)[0]
    # Repeats combined bring their own error bars; bars take no fitted line nor a log scale along the bottom.
    assert combined['combine'] is True and combined['spread'] == 'sd' and combined['logY'] is True
    assert not {'err', 'fit', 'logX'} & set(combined)


def test_nothing_typed_into_a_table_runs_as_r():
    folder = tempfile.mkdtemp()
    sneaky = f'"); file.create("{folder}/pwned"); ("\\n`\u2028'
    t = _table([('Sample', 'text'), (sneaky, 'number')], [[sneaky, '1'], ['b', '2']])
    picture = chart.run(t, _chart('bar', title=sneaky, xLabel=sneaky))['svg']
    ElementTree.fromstring(picture)
    assert not os.path.exists(f'{folder}/pwned')
    assert rplot.r_string('a"b\\c\nd') == '"a\\"b\\\\c\\nd"'


def test_the_script_runs_as_shown_and_the_same_script_is_drawn_once():
    script, _ = chart.code(GROWTH, _chart())
    assert script.startswith('# Chart') and 'library(ggplot2)' in script and 'ggsave("chart.svg"' in script
    made = chart.r_files(GROWTH, _chart())
    first = rplot.run(made['script'], made['files'])
    assert rplot.run(made['script'], made['files']) is first
    with pytest.raises(rplot.RError):
        rplot.run(made['script'], {'../elsewhere.csv': ''})       # a chart reads only its own table


def test_the_table_is_a_data_frame_with_names_r_can_use():
    t = _table([('Time (h)', 'number'), ('OD600', 'number'), ('', 'text'), ('row', 'number'), ('2nd', 'number'),
                ('Mixed', 'number'), ('Added', 'check')],
               [['0', '0.05', 'wt', '1', '2', '3', None], ['', '', '', '', '', '', None], ['1', '', 'mut', '', '', 'n/a', None]])
    t['title'] = 'OD600 <b>repeats</b>'
    data = chart.frame(t)
    assert data['file'] == 'od600-repeats.csv'
    assert data['names'] == ['Time_h', 'OD600', 'C', 'row_2', 'E_2nd', 'Mixed', 'Added']
    # A row per row with something in it (its number kept), empty cells empty (NA in R), ticks TRUE or FALSE.
    assert data['csv'].splitlines() == ['row,Time_h,OD600,C,row_2,E_2nd,Mixed,Added',
                                        '1,0,0.05,wt,1,2,3,FALSE', '3,1,,mut,,,n/a,FALSE']
    assert data['numeric'] == [True, True, False, True, True, False, False]
    # A column with words in it is read as numbers where it is plotted.
    script, _ = chart.code(t, _chart('scatter', x='A', y=('F',)))
    assert 'data <- read.csv("od600-repeats.csv", na.strings = "")' in script
    assert 'x = data$Time_h, y = suppressWarnings(as.numeric(data$Mixed))' in script
    assert chart.run(t, _chart('scatter', x='A', y=('F',)))['svg'].count('<title>') == 1


# --- each chart's R code, on a page of its own ----------------------------------------------------

def _children(client, note_id):
    return client.get(f'/api/notes/{note_id}/children').get_json()['children']


def test_each_chart_has_its_r_code_on_a_page_under_its_own_that_follows_it(as_user):
    ana = as_user('ana')
    table = {'type': 'table', 'title': 'Growth', **REPEATS, 'charts': [_chart('scatter', combine=True, title='OD over time')]}
    page = _page(ana, 'Growth curve', [table])
    note = ana.get(f'/api/notes/{page["id"]}').get_json()['note']
    code_id = note['chart_pages']['c1']
    code = ana.get(f'/api/notes/{code_id}').get_json()['note']
    assert code['title'] == 'R code: OD over time' and not code['can_edit'] and not code['can_delete']
    assert code['chart_code'] == {'page': page['id'], 'chart': 'c1'}
    html = ''.join(b.get('html', '') for b in code['content'])
    assert '<pre><code># Chart "OD over time" of the table "Growth"' in html
    assert 'data &lt;- read.csv("growth.csv", na.strings = "")' in html
    # The data frame, as R reads it.
    frame = next(b for b in code['content'] if b['type'] == 'table')
    assert frame['title'] == 'data: growth.csv' and [c['name'] for c in frame['columns']] == ['row', 'Hour', 'OD', 'SD']
    assert frame['rows'][1]['cells'] == ['2', '0', '0.3', '0.02']
    assert '0.1414' in html                                                 # what R printed
    # It cannot be changed itself.
    assert ana.put(f'/api/notes/{code_id}', json={'title': 'x', 'content': []}).status_code == 403
    # It follows the table: a value changed, the chart changed; and it goes with its chart.
    content_now = note['content']
    content_now[0]['rows'][4]['cells'][1] = '0.9'
    r = ana.put(f'/api/notes/{page["id"]}', json={'content': content_now, 'base_version': note['version']})
    assert r.status_code == 200, r.get_json()
    frame = next(b for b in ana.get(f'/api/notes/{code_id}').get_json()['note']['content'] if b['type'] == 'table')
    assert frame['rows'][4]['cells'] == ['5', '2', '0.9', '']
    saved = r.get_json()['note']
    saved['content'][0].pop('charts')
    r = ana.put(f'/api/notes/{page["id"]}', json={'content': saved['content'], 'base_version': saved['version']})
    assert r.get_json()['note']['chart_pages'] == {}
    assert ana.get(f'/api/notes/{code_id}').status_code == 404


def test_a_chart_downloads_for_rstudio_as_its_table_and_code(as_user):
    import zipfile
    ana = as_user('ana')
    table = {'type': 'table', 'title': 'Growth', **REPEATS, 'charts': [_chart('scatter', combine=True, title='OD over time')]}
    page = _page(ana, 'Growth curve', [table])
    r = ana.get(f'/api/notes/{page["id"]}/charts/c1/r.zip')
    assert r.status_code == 200 and r.mimetype == 'application/zip'
    assert 'od-over-time-r.zip' in r.headers['Content-Disposition']
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == ['chart.R', 'growth.csv']
    assert 'read.csv("growth.csv"' in z.read('chart.R').decode()
    assert z.read('growth.csv').decode().splitlines()[0] == 'row,Hour,OD,SD'
    assert ana.get(f'/api/notes/{page["id"]}/charts/nope/r.zip').status_code == 404
    assert as_user('ben').get(f'/api/notes/{page["id"]}/charts/c1/r.zip').status_code in (403, 404)


# --- repeats told apart by a column of their own ----------------------------------------------------

GENOTYPES = _table([('Hour', 'number'), ('Genotype', 'text'), ('OD', 'number'), ('Rep', 'number')],
                   [[h, g, od, rep] for h, g, od, rep in [
                       ['0', 'wt', '0.10', '1'], ['0', 'wt', '0.12', '2'], ['0', 'mut', '0.10', '1'], ['0', 'mut', '0.08', '2'],
                       ['1', 'wt', '0.20', '1'], ['1', 'wt', '0.24', '2'], ['1', 'mut', '0.13', '1'], ['1', 'mut', '0.15', '2'],
                       ['2', '', '0.5', '1']]])


def test_repeats_are_told_apart_by_the_column_chosen_each_of_its_values_a_series():
    ch = _chart('line', y=('C',), combine=True, by='B')
    data = chart.series(GENOTYPES, ch)
    assert [s['name'] for s in data['series']] == ['wt', 'mut', '(blank)'] and data['by'] == 'Genotype'
    script, _ = chart.code(GENOTYPES, ch)
    assert 'group = data$Genotype' in script and 'values$series <- values$group' in script
    assert 'y = "OD"' in script and 'legend.position = "top"' in script      # the side axis is still OD
    out = chart.run(GENOTYPES, ch)['output']
    # wt at hour 0: mean 0.11 of rows 1, 2; mut at hour 1: 0.14 of rows 7, 8.
    assert re.search(r'wt 0 0\.11 0\.01414\d* 2 +1, 2', out) and re.search(r'mut 1 0\.14 0\.01414\d* 2 +7, 8', out), out
    hover = _hover(chart.svg(GENOTYPES, ch)[0])
    assert len(hover) == 5 and 'wt: 0.22 ± 0.02828 at Hour 1 (row 5, 6), mean of 2' in hover
    # Two plotted columns: each column and genotype a series of its own.
    two = chart.series(GENOTYPES, _chart('line', y=('C', 'D'), combine=True, by='B'))
    assert [s['name'] for s in two['series']][:3] == ['OD · wt', 'OD · mut', 'OD · (blank)']
    assert len(chart.svg(GENOTYPES, _chart('bar', y=('C',), combine=True, by='B'))[0]) > 0
    # Without combining, a column chosen does nothing; and it must be another column than those already used.
    assert chart.series(GENOTYPES, _chart('line', y=('C',), by='B'))['by'] is None
    kept = content.clean_charts([{'id': 'c', 'x': 'A', 'y': ['C'], 'combine': True, 'by': 'b'},
                                 {'id': 'd', 'x': 'A', 'y': ['C'], 'combine': True, 'by': 'A'},
                                 {'id': 'e', 'x': 'A', 'y': ['C'], 'by': 'B'}], 4)
    assert kept[0]['by'] == 'B' and 'by' not in kept[1] and 'by' not in kept[2]
