"""The server's table arithmetic (app/sheet.py) gives what the page's (sheet.js) shows: the same cases as tests/js/sheet.test.js."""

from app import sheet


def table(columns, rows, scale=None):
    return {'columns': [{'name': c, 'kind': c} if isinstance(c, str) else c for c in columns],
            'rows': [{'cells': cells} for cells in rows], 'scale': scale}


def shown(t):
    return [[c['display'] for c in row] for row in sheet.compute(t)]


def test_numbers_formulas_ranges_and_functions():
    assert shown(table(['number', 'number'], [['2', '=A1*3'], ['0.5', '=SUM(A1:A2)+ROUND(1.236,2)']])) == \
        [['2', '6'], ['0.5', '3.74']]



def _four(f):
    return shown(table(['number', 'number', 'number', 'text'], [['1', '2', '3', f], ['4', '5', '6', 'x']]))[0][3]


def test_excel_references():
    """A:C whole columns, 2:2 a whole row, $ ignored; a row summed with A1:C1."""
    assert _four('=SUM(A:C)') == '21'
    assert _four('=SUM(A1:C1)') == '6'
    assert _four('=SUM($A$1:$C$1)') == '6'
    assert _four('=SUM(2:2)') == '15'
    assert _four('=SUM(A:D)') == '#CYCLE'
    assert _four('=A:A*10') == '10'
    assert _four('=A1:B1*2').startswith('#')
    assert _four('=SUM(A1:B)').startswith('#')


EXCEL_CASES = {
    '=-2^2': '4', '=2^3^2': '64', '=50%*4': '2', '=ROUND(2.5,0)': '3', '=ROUND(-2.5,0)': '-3', '=ROUND(1.005,2)': '1.01',
    '=ROUNDUP(1.21,1)': '1.3', '=ROUNDDOWN(-1.29,1)': '-1.2', '=INT(-1.5)': '-2', '=TRUNC(-1.5)': '-1', '=MOD(-3,2)': '1',
    '=SQRT(16)': '4', '=POWER(2,10)': '1024', '=LOG10(1000)': '3', '=LOG(8,2)': '3', '=ROUND(PI(),2)': '3.14',
    '=COUNT(A1:C2)': '6', '=COUNTA(A1:C2,D2)': '7', '=COUNTBLANK(A1:C2)': '0', '=MEDIAN(A1:C2)': '3.5', '=PRODUCT(A1:C1)': '6',
    '=STDEV(A1:C2)': '1.87', '=STDEV.P(A1:C2)': '1.71', '=VAR(A1:C1)': '1',
    '=COUNTIF(A1:C2,">3")': '3', '=SUMIF(A1:C2,"<=2")': '3', '=SUMIF(A1:A2,4,B1:B2)': '5', '=AVERAGEIF(A:C,"&lt;&gt;5")': '3.2',
    '=SUMPRODUCT(A1:C1,A2:C2)': '32', '=IF(A1>0,"yes","no")': 'yes', '=IF(A1="","empty","full")': 'full',
    '=IF(A1=0,0,10/0)': '#DIV/0', '=IF(A1=1,7,10/0)': '7', '=IFERROR(10/0,"none")': 'none', '=IFERROR(B1*2,0)': '4',
    '=AND(A1>0,B1>0)': '1', '=OR(A1>5,B1>5)': '0', '=NOT(0)': '1', '="Tube "&A1': 'Tube 1', '=CONCATENATE("a",B1,"b")': 'a2b',
    '=COUNTIF(A1:C1,"&lt;&gt;2")': '2', '=AVG(A1:C1)': '2', '=nosuch(1)': '#no function NOSUCH',
}


def test_excel_functions_and_operators():
    """The same cases as tests/js/sheet.test.js: the page and the exports agree."""
    for f, want in EXCEL_CASES.items():
        assert _four(f) == want, f
    words = table(['text', 'number'], [['pos', '1'], ['Pos 2', '2'], ['neg', '4'],
                                       ['=COUNTIF(A1:A3,"pos*")', '=SUMIF(A1:A3,"POS",B1:B3)']])
    assert shown(words)[3] == ['2', '1']


def _curve(formulas, ys=('2', '4', '5', '4', '5')):
    """x 1-5 in A, y in B, formulas down C: the fit of y on x is slope 0.6, intercept 2.2, R² 0.6."""
    rows = [[str(k + 1), ys[k], formulas[k] if k < len(formulas) else ''] for k in range(5)]
    return [r[2] for r in shown(table(['number', 'number', 'text'], rows))]


def test_standard_curve_functions():
    """SLOPE, INTERCEPT, RSQ and FORECAST fit a line as Excel does: the same cases as tests/js/sheet.test.js."""
    assert _curve(['=SLOPE(B1:B5,A1:A5)', '=INTERCEPT(B1:B5,A1:A5)', '=RSQ(B1:B5,A1:A5)',
                   '=FORECAST(6,B1:B5,A1:A5)', '=FORECAST.LINEAR(6,B:B,A:A)']) == ['0.6', '2.2', '0.6', '5.8', '5.8']
    # A Bradford curve read backwards: the concentration (A) of an unknown absorbance, from the standards.
    assert _curve(['=FORECAST(0.35,A1:A5,B1:B5)'], ('0.05', '0.1', '0.15', '0.2', '0.25'))[0] == '7'
    # Ranges of different sizes, one point, x all the same, y all the same (no R²), wrong arguments.
    assert _curve(['=SLOPE(B1:B5,A1:A4)'])[0].startswith('#N/A')
    assert _curve(['=SLOPE(B1:B1,A1:A1)'])[0] == '#DIV/0'
    assert _curve(['=SLOPE(B1:B5,A1:A5)'], ('1', '1', '1', '1', '1'))[0] == '0'
    assert _curve(['=RSQ(B1:B5,A1:A5)'], ('1', '1', '1', '1', '1'))[0] == '#DIV/0'
    assert _curve(['=SLOPE(B1:B5)'])[0].startswith('#VALUE')
    # A y still to be filled in makes the fit wait; text in a pair leaves that pair out, as in Excel.
    assert _curve(['=SLOPE(B1:B5,A1:A5)'], ('2', '4', '5', '4', ''))[0] == ''
    assert _curve(['=SLOPE(B1:B5,A1:A5)'], ('2', '4', 'n/a', '6', '8'))[0] == '1.4'


def test_a_column_formula_fills_down():
    """Written for the first row, as in Excel: each row its own cells; $ keeps a row; a cell's own formula stays."""
    filled = table([{'kind': 'number'}, {'kind': 'number'}, {'kind': 'formula', 'formula': '=SUM(A1:B1)'},
                    {'kind': 'formula', 'formula': '=A1/$A$1'}, {'kind': 'formula', 'formula': '=SUM($A1:$B1)*2'}],
                   [['3', '3', '', '', ''], ['3', '9', '', '', ''], ['6', '4', '=SUM(A1:B1)', '', '']])
    assert [r[2:] for r in shown(filled)] == [['6', '1', '12'], ['12', '1', '24'], ['6', '2', '20']]


def test_column_formulas_and_scaling():
    mix = table([{'kind': 'text'}, {'kind': 'number'}, {'kind': 'formula', 'formula': '=B*N'}],
                [['Buffer', '2', ''], ['Water', '=20-SUM(B1:B1)', '']], {'label': 'Reactions', 'value': 3, 'base': 1})
    assert shown(mix) == [['Buffer', '2', '6'], ['Water', '18', '54']]
    assert shown(table(['scaled'], [['1.5']], {'value': 4, 'base': 2})) == [['3']]


def test_moclo_volumes_wait_for_concentrations():
    moclo = table([{'kind': 'text'}, {'kind': 'number'}, {'kind': 'number'}, {'kind': 'fill'},
                   {'kind': 'formula', 'formula': '=B*C*660/1000000'}, {'kind': 'formula', 'formula': '=E/D'},
                   {'kind': 'check'}],
                  [['vector', '5000', '40', '', '', '', None], ['insert', '3500', '80', '100', '', '', None],
                   ['Buffer', '', '', '', '', '2', None], ['Water', '', '', '', '', '=20-SUM(F1:F3)', None]])
    out = shown(moclo)
    assert out[0][4] == '132' and out[0][5] == '' and out[1][5] == '1.85' and out[3][5] == ''
    moclo['rows'][0]['cells'][3] = '66'
    out = shown(moclo)
    assert out[0][5] == '2' and out[3][5] == '14.15'


def test_a_blank_amount_in_a_row_in_use_is_still_to_come():
    protocol = table([{'kind': 'text'}, {'kind': 'number'}], [['Buffer', '2'], ['Vector', ''], ['', ''], ['Water', '=20-SUM(B1:B3)']])
    assert [r[1] for r in shown(protocol)] == ['2', '', '', '']
    protocol['rows'][1]['cells'][1] = '3'
    assert [r[1] for r in shown(protocol)] == ['2', '3', '', '15']


def test_errors_and_ticks():
    assert shown(table(['number'], [['=A1']])) == [['#CYCLE']]
    assert shown(table(['number', 'number'], [['1', '=A1/0']])) == [['1', '#DIV/0']]
    assert shown(table(['number'], [['=Z9']])) == [['#REF']]
    assert shown(table(['number'], [['=1+']]))[0][0].startswith('#')
    assert shown(table(['check', 'number'], [[{'by': 'ana'}, '=SUM(A1:A2)'], [None, '']])) == [['1', '1'], ['0', '']]


def test_numbers_are_written_as_the_page_writes_them():
    assert sheet.show(0.1 + 0.2) == '0.3'
    assert sheet.show(0.004321) == '0.0043'
    assert sheet.col_name(27) == 'AB'
    assert [sheet.js_number(x) for x in (132.0, 1e-7, 1.5e16, 1e21, -0.5, 0.000001)] == \
        ['132', '1e-7', '15000000000000000', '1e+21', '-0.5', '0.000001']
    assert shown(table(['number'], [['=2^0.5*2^0.5'], ['=(0-8)^0.5'], ['=0^-1']])) == [['2'], ['#NUM'], ['#NUM']]
