// Tables copied from a spreadsheet (app/static/js/clip.js). Run with: node tests/js/clip.test.js
const assert = require('assert');
const Clip = require('../../app/static/js/clip.js');

const data = (plain, html = '') => ({ getData: (type) => (type === 'text/plain' ? plain : type === 'text/html' ? html : '') });

// Excel copies rows of tab-separated cells, a line break after the last; a cell with a line break,
// a tab or a quote in it is put in quotes.
assert.deepStrictEqual(Clip.grid(data('Sample\tOD600\r\nA\t0,61\r\n"B ""2""\nrepeat"\t0.58\r\n')),
  [['Sample', 'OD600'], ['A', '0,61'], ['B "2"\nrepeat', '0.58']]);
// Short rows are filled out, and empty rows at the end dropped.
assert.deepStrictEqual(Clip.tsv('a\tb\tc\nd\n\t\n'), [['a', 'b', 'c'], ['d', '', '']]);
// Plain text without tabs is not a table, but lines go down a column of one.
assert.strictEqual(Clip.grid(data('just a sentence\nand another')), null);
assert.deepStrictEqual(Clip.gridOrLines(data('12\n15\n')), [['12'], ['15']]);
assert.strictEqual(Clip.gridOrLines(data('one value')), null);

// A first row of names over numbers names the columns; columns of numbers only (decimal commas too)
// are number columns, so formulas work on them.
const t = Clip.table([['Sample', 'OD600', 'Note'], ['A', '0,61', 'ok'], ['B', '0.58', '']]);
assert.deepStrictEqual(t.columns.map((c) => [c.name, c.kind]), [['Sample', 'text'], ['OD600', 'number'], ['Note', 'text']]);
assert.deepStrictEqual(t.rows.map((r) => r.cells), [['A', '0,61', 'ok'], ['B', '0.58', '']]);
assert.strictEqual(t.type, 'table');
// Without such a row, every row is kept and the columns are lettered.
const plain = Clip.table([['1', '2'], ['3', '4']]);
assert.deepStrictEqual(plain.columns.map((c) => [c.name, c.kind]), [['Column A', 'number'], ['Column B', 'number']]);
assert.strictEqual(plain.rows.length, 2);

// Ticks pasted into a tick-off column.
assert.ok(['TRUE', 'yes', 'x', '✓'].every(Clip.ticked) && !['', 'no', 'FALSE'].some(Clip.ticked));

// No more than a table holds (the server keeps 500 rows of 40 columns), marked as cut.
const big = Clip.tsv(Array.from({ length: 600 }, () => Array(45).fill('1').join('\t')).join('\n'));
assert.ok(big.cut && big.length === 500 && big[0].length === 40);
assert.ok(!Clip.tsv('a\tb').cut);

// A bulleted or numbered list copied from Word or a web page has a tab after each bullet: a list,
// not a table of two columns.
const wordBullets = '•\tExtract DNA\r\no\tGrind leaves\r\no\tAdd buffer\r\n•\tRun PCR\r\n';
assert.strictEqual(Clip.grid(data(wordBullets)), null, 'bullets are not a table');
assert.deepStrictEqual(Clip.lists(wordBullets), [{ type: 'list', ordered: false, items: [
  { level: 0, ordered: false, text: 'Extract DNA' }, { level: 1, ordered: false, text: 'Grind leaves' },
  { level: 1, ordered: false, text: 'Add buffer' }, { level: 0, ordered: false, text: 'Run PCR' }] }]);
const numbered = '1.\tSow seeds\n2.\tWater\n3.\tWait two weeks\n';
assert.strictEqual(Clip.grid(data(numbered)), null, 'a numbered list is not a table');
assert.strictEqual(Clip.lists(numbered)[0].ordered, true);
assert.deepStrictEqual(Clip.lists(numbered)[0].items.map((i) => i.text), ['Sow seeds', 'Water', 'Wait two weeks']);
// Text around the list stays text.
const mixed = 'Plan for Monday:\n•\tbuy tips\n•\tbook the confocal\nThanks';
assert.deepStrictEqual(Clip.lists(mixed).map((b) => b.type), ['text', 'list', 'text']);
assert.strictEqual(Clip.grid(data(mixed)), null);
// Dashes and numbers with a space, as typed in an email.
assert.strictEqual(Clip.lists('- one\n- two').length, 1);
assert.strictEqual(Clip.lists('1. one\n2. two')[0].ordered, true);
// Indentation kept in the copy gives the level.
assert.deepStrictEqual(Clip.lists('- top\n\t- under').length && Clip.lists('- top\n\t- under')[0].items.map((i) => i.level), [0, 1]);
// Still tables: real cells, a table in the copied HTML, a line of cells beside a bullet line.
assert.deepStrictEqual(Clip.grid(data('Sample\tOD600\nA\t0.61')), [['Sample', 'OD600'], ['A', '0.61']]);
assert.ok(Clip.grid(data('•\ta\n•\tb', '<table><tr><td>•</td><td>a</td></tr><tr><td>•</td><td>b</td></tr></table>')),
  'a copy that says it is a table is one');
assert.ok(Clip.grid(data('•\ta\nx\ty')), 'a row of cells among bullets makes it a table');
// Not lists: a sentence, one dashed line, "o" without a tab.
assert.strictEqual(Clip.lists('just a sentence'), null);
assert.strictEqual(Clip.lists('- only one'), null);
assert.strictEqual(Clip.lists('o well\no dear'), null);

// A cell is kept as markup, so copied words go in as words: a copied "<" or "&" stays what it was
// and cannot bring tags of its own into the table.
const risky = Clip.table([['Note'], ['a < b & "c"'], ['<b>bold</b>']]);
assert.strictEqual(risky.rows[0].cells[0], 'a &#60; b &#38; &#34;c&#34;');
assert.strictEqual(risky.rows[1].cells[0], '&#60;b&#62;bold&#60;/b&#62;');
// The column is still read as text or numbers from what was copied, not from the escaping.
assert.deepStrictEqual(Clip.table([['n'], ['1'], ['2']]).columns[0].kind, 'number');

// Cells copied out: tab-separated for spreadsheets, a cell with a tab, a line break or a quote in quotes,
// which the paste side reads back the same.
const out = [['Name', 'Vol (µL)'], ['a\tb', 'say "hi"'], ['x', '2']];
assert.strictEqual(Clip.tsvOf(out), 'Name\tVol (µL)\r\n"a\tb"\t"say ""hi"""\r\nx\t2');
assert.deepStrictEqual(Clip.tsv(Clip.tsvOf(out)), out);
// A whole table copied goes with its columns and formulas, and comes back as a new table, nothing ticked.
const whole = { id: 'b1', type: 'table', title: 'PCR', scale: { label: 'Reactions', value: 4, base: 1 },
  columns: [{ name: 'Reagent', kind: 'text' }, { name: 'Vol', kind: 'scaled', unit: 'µL' },
    { name: 'Total', kind: 'formula', formula: '=B*N' }, { name: 'Added', kind: 'check' }, { name: 'x', kind: 'evil' }],
  rows: [{ id: 'r1', cells: ['Buffer <b>x</b>', '2', '', { by: 'ana', at: 'then' }, 7] }] };
const html = Clip.tableHtml([['Reagent', 'Vol'], ['Buffer x', '8']], whole, { names: true });
assert.ok(html.startsWith('<table data-notebook-table="') && html.includes('<th>Reagent</th>') && html.includes('<td>8</td>'));
const back = Clip.copiedTable(`<html><body><!--StartFragment-->${html}<!--EndFragment--></body></html>`, (v) => v);
assert.notStrictEqual(back.id, 'b1');
assert.notStrictEqual(back.rows[0].id, 'r1');
assert.deepStrictEqual(back.columns.map((c) => c.kind), ['text', 'scaled', 'formula', 'check', 'text']);
assert.strictEqual(back.columns[2].formula, '=B*N');
assert.deepStrictEqual(back.scale, { label: 'Reactions', value: 4, base: 1 });
assert.deepStrictEqual(back.rows[0].cells, ['Buffer <b>x</b>', '2', '', null, '7']);
assert.strictEqual(Clip.copiedTable(html).rows[0].cells[0], 'Buffer &#60;b&#62;x&#60;/b&#62;', 'markup is made safe by default');
// Its charts come too, each with an id of its own, so the same table pasted twice has charts of its own.
const charted = Clip.copiedTable(Clip.tableHtml([['a']], { ...whole, charts: [{ id: 'c1', kind: 'line', x: 'A', y: ['B'], fit: 'linear' }, 'junk'] }));
assert.strictEqual(charted.charts.length, 1);
assert.notStrictEqual(charted.charts[0].id, 'c1');
assert.strictEqual(charted.charts[0].fit, 'linear');
assert.strictEqual(back.charts, undefined);
assert.strictEqual(Clip.copiedTable('<table><tr><td>1</td></tr></table>'), null);
assert.strictEqual(Clip.copiedTable('<table data-notebook-table="%7Bnot json"></table>'), null);

// Any box copied with Copy comes back as the same box: new ids, nothing ticked, markup made safe.
const steps = { id: 's1', type: 'steps', title: 'Spin', items: [{ id: 'i1', html: 'Spin <b>5</b> min', by: 'ann', at: 'x' }, { id: 'i2', text: 'a < b' }] };
const sb = Clip.copiedBlock(Clip.blockHtml(steps, '<ol><li>Spin</li></ol>'), { inline: (v) => v });
assert.strictEqual(sb.type, 'steps');
assert.notStrictEqual(sb.id, 's1');
assert.deepStrictEqual(sb.items.map((i) => i.html), ['Spin <b>5</b> min', 'a &#60; b']);
assert.ok(sb.items.every((i) => !i.by && !i.at && !['i1', 'i2'].includes(i.id)), 'nothing ticked, new ids');
assert.strictEqual(Clip.copiedBlock(Clip.blockHtml({ id: 't', type: 'text', html: '<script>x</script>' }, '')).html,
  '&#60;script&#62;x&#60;/script&#62;', 'markup is made safe by default');
// A protocol comes with its boxes, a table in it as a copied table, and no section inside a section.
const section = { id: 'p', type: 'section', title: 'PCR', source: { kind: 'protocol', id: 'abc', version: 3, name: 'PCR' },
  blocks: [{ id: 'x', type: 'text', html: '<p>Mix</p>' }, { ...whole, id: 'tb', type: 'table' }, { id: 'n', type: 'section', blocks: [] }, { type: 'junk' }] };
const back2 = Clip.copiedBlock(Clip.blockHtml(section, ''), { block: (v) => v, inline: (v) => v });
assert.deepStrictEqual(back2.source, { kind: 'protocol', id: 'abc', version: 3, name: 'PCR' });
assert.deepStrictEqual(back2.blocks.map((b) => b.type), ['text', 'table']);
assert.strictEqual(back2.blocks[1].rows[0].cells[3], null, 'ticks in a table are cleared');
// A gel's photo and pictures in text are found, and pointed at their copies.
const gel = { id: 'g', type: 'section', title: '', source: {}, blocks: [
  { id: 'g1', type: 'gel', title: 'Gel', attachment: 'aaaaaaaaaaaa', order: 'rows', lanes: [{ id: 'l', x: 0.1, y: 0.2, label: '1', note: '' }] },
  { id: 'g2', type: 'text', html: '<p><img data-attachment="bbbbbbbbbbbb"></p>' }] };
const g2 = Clip.copiedBlock(Clip.blockHtml(gel, ''), { block: (v) => v, inline: (v) => v });
assert.deepStrictEqual(Clip.attachmentsIn(g2).sort(), ['aaaaaaaaaaaa', 'bbbbbbbbbbbb']);
const moved = Clip.withAttachments(g2, { aaaaaaaaaaaa: 'cccccccccccc', bbbbbbbbbbbb: 'dddddddddddd', evil: 'x' });
assert.strictEqual(moved.blocks[0].attachment, 'cccccccccccc');
assert.ok(moved.blocks[1].html.includes('dddddddddddd'));
assert.strictEqual(Clip.copiedBlock('<div data-notebook-block="%7Bnope"></div>'), null);
assert.strictEqual(Clip.copiedBlock(Clip.blockHtml({ type: 'script' }, '')), null);

console.log('clip: all passed');
