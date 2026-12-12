// Active-table arithmetic (app/static/js/sheet.js). Run with: node tests/js/sheet.test.js
const assert = require('assert');
const Sheet = require('../../app/static/js/sheet.js');

const table = (columns, rows, scale = null) => ({
  columns: columns.map((c) => (typeof c === 'string' ? { name: c, kind: c } : c)), rows: rows.map((cells) => ({ cells })), scale,
});
const shown = (t) => Sheet.compute(t).map((row) => row.map((c) => c.display));

// Plain numbers, cell formulas, ranges and functions.
assert.deepStrictEqual(shown(table(['number', 'number'], [['2', '=A1*3'], ['0.5', '=SUM(A1:A2)+ROUND(1.236,2)']])),
  [['2', '6'], ['0.5', '3.74']]);

// Excel's references: A:C whole columns, 2:2 a whole row, $ ignored; a row summed with A1:C1.
const four = (f) => shown(table(['number', 'number', 'number', 'text'], [['1', '2', '3', f], ['4', '5', '6', 'x']]))[0][3];
assert.strictEqual(four('=SUM(A:C)'), '21');
assert.strictEqual(four('=SUM(A1:C1)'), '6');
assert.strictEqual(four('=SUM($A$1:$C$1)'), '6');
assert.strictEqual(four('=SUM(2:2)'), '15');
assert.strictEqual(four('=SUM(A:D)'), '#CYCLE');
assert.strictEqual(four('=A:A*10'), '10');            // one column where one value is wanted: this row's
assert.ok(four('=A1:B1*2').startsWith('#'));
assert.ok(four('=SUM(A1:B)').startsWith('#'));
// Excel's functions and operators.
const cases = {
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
};
for (const [f, want] of Object.entries(cases)) assert.strictEqual(four(f), want, f);
const words = table(['text', 'number'], [['pos', '1'], ['Pos 2', '2'], ['neg', '4']]);
words.rows.push({ cells: ['=COUNTIF(A1:A3,"pos*")', '=SUMIF(A1:A3,"POS",B1:B3)'] });
assert.deepStrictEqual(shown(words)[3], ['2', '1']);

// SLOPE, INTERCEPT, RSQ and FORECAST fit a line as Excel does: x 1-5 in A, y in B, formulas down C
// (slope 0.6, intercept 2.2, R² 0.6). The same cases as tests/test_sheet.py.
const curve = (formulas, ys = ['2', '4', '5', '4', '5']) => shown(table(['number', 'number', 'text'],
  ys.map((y, k) => [String(k + 1), y, formulas[k] || '']))).map((r) => r[2]);
assert.deepStrictEqual(curve(['=SLOPE(B1:B5,A1:A5)', '=INTERCEPT(B1:B5,A1:A5)', '=RSQ(B1:B5,A1:A5)',
  '=FORECAST(6,B1:B5,A1:A5)', '=FORECAST.LINEAR(6,B:B,A:A)']), ['0.6', '2.2', '0.6', '5.8', '5.8']);
assert.strictEqual(curve(['=FORECAST(0.35,A1:A5,B1:B5)'], ['0.05', '0.1', '0.15', '0.2', '0.25'])[0], '7');
assert.ok(curve(['=SLOPE(B1:B5,A1:A4)'])[0].startsWith('#N/A'));
assert.strictEqual(curve(['=SLOPE(B1:B1,A1:A1)'])[0], '#DIV/0');
assert.strictEqual(curve(['=SLOPE(B1:B5,A1:A5)'], ['1', '1', '1', '1', '1'])[0], '0');
assert.strictEqual(curve(['=RSQ(B1:B5,A1:A5)'], ['1', '1', '1', '1', '1'])[0], '#DIV/0');
assert.ok(curve(['=SLOPE(B1:B5)'])[0].startsWith('#VALUE'));
assert.strictEqual(curve(['=SLOPE(B1:B5,A1:A5)'], ['2', '4', '5', '4', ''])[0], '');
assert.strictEqual(curve(['=SLOPE(B1:B5,A1:A5)'], ['2', '4', 'n/a', '6', '8'])[0], '1.4');

// A column's formula is written for its first row and fills down, as in Excel: each row adds up its
// own cells, and a $ keeps a row where it is. A cell's own formula stays as written.
const filled = table([{ kind: 'number' }, { kind: 'number' }, { kind: 'formula', formula: '=SUM(A1:B1)' },
  { kind: 'formula', formula: '=A1/$A$1' }, { kind: 'formula', formula: '=SUM($A1:$B1)*2' }],
[['3', '3', '', '', ''], ['3', '9', '', '', ''], ['6', '4', '=SUM(A1:B1)', '', '']]);
assert.deepStrictEqual(shown(filled).map((r) => r.slice(2)), [['6', '1', '12'], ['12', '1', '24'], ['6', '2', '20']]);

// A column moved: its cells go with it, and every formula still means the same cells.
const moved = table([{ kind: 'number' }, { kind: 'number' }, { kind: 'text' }, { kind: 'formula', formula: '=A*B' }],
  [['2', '3', 'x', ''], ['=SUM(A1:B1)', '=SUM(A:B)+$B$1', '="A1"&C1', '=IF(TRUE,N,0)']], { value: 7, base: 1 });
const before = shown(moved);
assert.ok(Sheet.moveColumn(moved, 0, 2));               // A to the third place: B, C, A, D
assert.deepStrictEqual(moved.columns.map((c) => c.kind), ['number', 'text', 'number', 'formula']);
assert.strictEqual(moved.columns[3].formula, '=C*A');
assert.deepStrictEqual(moved.rows[1].cells.slice(0, 3), ['=SUM(A:A, C:C)+$A$1', '="A1"&B1', '=SUM(A1, C1)']);
const after = shown(moved);
assert.deepStrictEqual(after.map((r) => [r[2], r[0], r[1], r[3]]), before);
assert.strictEqual(Sheet.moveInFormula('<b>=SUM(A1:B1)</b>', (c) => [1, 0][c], 2), '<b>=SUM(A1:B1)</b>');
assert.strictEqual(Sheet.moveInFormula('=LOG10(A1)+A1', (c) => [1, 0][c], 2), '=LOG10(B1)+B1');
assert.ok(!Sheet.moveColumn(moved, 1, 1));

// A column formula names columns alone, meaning the same row; N is the scale.
const mix = table([{ kind: 'text' }, { kind: 'number' }, { kind: 'formula', formula: '=B*N' }],
  [['Buffer', '2', ''], ['Water', '=20-SUM(B1:B1)', '']], { label: 'Reactions', value: 3, base: 1 });
assert.deepStrictEqual(shown(mix), [['Buffer', '2', '6'], ['Water', '18', '54']]);

// A scaled column multiplies what is typed by the scale.
assert.deepStrictEqual(shown(table(['scaled'], [['1.5']], { value: 4, base: 2 })), [['3']]);

// MoClo: volume from size, fmol and concentration; blank until the concentration is in.
const moclo = table([
  { kind: 'text' }, { kind: 'number' }, { kind: 'number' }, { kind: 'fill' },
  { kind: 'formula', formula: '=B*C*660/1000000' }, { kind: 'formula', formula: '=E/D' }, { kind: 'check' }],
[['vector', '5000', '40', '', '', '', null], ['insert', '3500', '80', '100', '', '', null],
  ['Buffer', '', '', '', '', '2', null], ['Water', '', '', '', '', '=20-SUM(F1:F3)', null]]);
let out = shown(moclo);
assert.strictEqual(out[0][4], '132');          // 40 fmol × 5000 bp × 660 / 10⁶
assert.strictEqual(out[0][5], '');             // no concentration yet: nothing to show
assert.strictEqual(out[1][5], '1.85');         // 184.8 ng ÷ 100 ng/µL
assert.strictEqual(out[3][5], '');             // water waits for every volume
moclo.rows[0].cells[3] = '66';
out = shown(moclo);
assert.strictEqual(out[0][5], '2');
assert.strictEqual(out[3][5], '14.15');        // 20 − (2 + 1.848 + 2)

// A blank amount in a row that is in use is still to come: the total waits for it.
const protocol = table([{ kind: 'text' }, { kind: 'number' }],
  [['Buffer', '2'], ['Vector', ''], ['', ''], ['Water', '=20-SUM(B1:B3)']]);
assert.deepStrictEqual(shown(protocol).map((r) => r[1]), ['2', '', '', '']);
protocol.rows[1].cells[1] = '3';
assert.deepStrictEqual(shown(protocol).map((r) => r[1]), ['2', '3', '', '15']);   // the empty row is ignored

// Errors say what is wrong instead of a number.
assert.deepStrictEqual(shown(table(['number'], [['=A1']])), [['#CYCLE']]);
assert.deepStrictEqual(shown(table(['number', 'number'], [['1', '=A1/0']])), [['1', '#DIV/0']]);
assert.deepStrictEqual(shown(table(['number'], [['=Z9']])), [['#REF']]);
assert.ok(shown(table(['number'], [['=1+']]))[0][0].startsWith('#'));

// Ticks count as 1, so they can be counted.
assert.deepStrictEqual(shown(table(['check', 'number'], [[{ by: 'ana' }, '=SUM(A1:A2)'], [null, '']])), [['1', '1'], ['0', '']]);

// A cell may carry formatting (bold, a colour, a marker), which is not part of what it says: the
// number is still a number, and a formula still works out. Kept the same as app/content.py strip_tags.
assert.strictEqual(Sheet.plain('<b>5</b>'), '5');
assert.strictEqual(Sheet.plain('<span class="tc-red">2,5</span>'), '2,5');
assert.strictEqual(Sheet.plain('a &amp; b'), 'a & b');
assert.deepStrictEqual(shown(table(['number', 'number'], [['<b>2</b>', '<i>3</i>']])), [['2', '3']]);
// A column formula reads a formatted cell as its number too.
assert.deepStrictEqual(shown(table(
  [{ name: 'A', kind: 'number' }, { name: 'B', kind: 'formula', formula: '=A*2' }],
  [['<span class="tc-red">4</span>', '']])), [['4', '8']]);
// A formula someone has made bold is still a formula.
assert.deepStrictEqual(shown(table(['number', 'number'], [['3', '<b>=A1*3</b>']])), [['3', '9']]);
// Formatted numbers add up with the rest.
assert.deepStrictEqual(shown(table(['number', 'number'],
  [['<b>2</b>', ''], ['<mark class="hl-yellow">3</mark>', '=SUM(A1:A2)']]))[1][1], '5');

assert.strictEqual(Sheet.show(0.1 + 0.2), '0.3');
assert.strictEqual(Sheet.show(0.004321), '0.0043');
assert.strictEqual(Sheet.colName(27), 'AB');

// A table's charts follow its columns: moved with ◀ ▶, and when one is taken out.
{
  const t = table(['text', 'number', 'number', 'number'], [['a', '1', '2', '3']]);
  t.charts = [{ id: 'c1', kind: 'line', x: 'A', y: ['B', 'D'] }, { id: 'c2', kind: 'bar', x: 'C', y: ['B'] }];
  Sheet.moveColumn(t, 1, 3);                              // B goes to the end: C->B, D->C, B->D
  assert.deepStrictEqual(t.charts.map((c) => [c.x, c.y]), [['A', ['D', 'C']], ['B', ['D']]]);
  Sheet.removeColumn(t, 2);                               // C goes: D->C
  assert.deepStrictEqual(t.charts.map((c) => [c.x, c.y]), [['A', ['C']], ['B', ['C']]]);
  assert.deepStrictEqual(t.rows[0].cells, ['a', '2', '1']);
  Sheet.removeColumn(t, 1);                               // the second chart's x goes, and the chart with it
  assert.deepStrictEqual(t.charts.map((c) => [c.x, c.y]), [['A', ['B']]]);
  Sheet.removeColumn(t, 1);                               // nothing left to plot: no charts at all
  assert.strictEqual(t.charts, undefined);
  // Error bars from another column follow both columns, and go when either does.
  const e = table(['number', 'number', 'number', 'number'], [['1', '2', '0.1', '3']]);
  e.charts = [{ id: 'c1', kind: 'scatter', x: 'A', y: ['B', 'D'], err: { B: 'C', D: 'C' } }];
  Sheet.moveColumn(e, 2, 0);                              // C goes first: C->A, A->B, B->C
  assert.deepStrictEqual(e.charts[0].err, { C: 'A', D: 'A' });
  Sheet.removeColumn(e, 3);                               // D goes, and its error bars with it
  assert.deepStrictEqual(e.charts[0].err, { C: 'A' });
  Sheet.removeColumn(e, 0);                               // the error column goes: no error bars left
  assert.strictEqual(e.charts[0].err, undefined);
  // The column that tells repeats apart follows it, and goes when it does.
  const g = table(['number', 'text', 'number'], [['1', 'wt', '2']]);
  g.charts = [{ id: 'c1', kind: 'line', x: 'A', y: ['C'], combine: true, by: 'B' }];
  Sheet.moveColumn(g, 1, 0);
  assert.strictEqual(g.charts[0].by, 'A');
  Sheet.removeColumn(g, 0);
  assert.strictEqual(g.charts[0].by, undefined);
  const plain = table(['text', 'number'], [['a', '1']]);
  Sheet.moveColumn(plain, 0, 1);
  assert.strictEqual(plain.charts, undefined);            // a table without charts gets none
}

console.log('sheet.js: all checks passed');

// A chart's chosen colours go with their columns: moved, and dropped when the column is taken out.
{
  const t = { columns: [{ name: 'x' }, { name: 'a' }, { name: 'b' }], rows: [{ cells: [1, 2, 3] }],
    charts: [{ id: 'c1', kind: 'line', x: 'A', y: ['B', 'C'], colors: { B: '#111111', C: '#222222' } }] };
  Sheet.moveColumn(t, 1, 2);                              // a and b swap: B is now C
  assert.deepStrictEqual(t.charts[0].colors, { C: '#111111', B: '#222222' });
  Sheet.removeColumn(t, 2);                               // a goes, its colour with it
  assert.deepStrictEqual(t.charts[0].colors, { B: '#222222' });
  Sheet.removeColumn(t, 1);                               // nothing left to plot
  assert.strictEqual(t.charts, undefined);
}
