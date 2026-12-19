// The Cite button's References box (app/static/js/notebook.js keepReferences): which papers a page cites, in what
// order, and how a reference from Zotero is kept. Run with: node tests/js/references.test.js
// notebook.js runs in a browser: the functions are taken out of it by name and run here on their own.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const src = fs.readFileSync(path.join(__dirname, '../../app/static/js/notebook.js'), 'utf8');

const method = (name) => {
  const start = src.indexOf(`\n  ${name}(`);
  assert(start > 0, name);
  const end = src.indexOf('\n  },\n', start);
  return src.slice(start, end + 4);
};
const isReferencesBox = (b) => !!b && b.type === 'section' && b.source?.kind === 'references';
// eslint-disable-next-line no-new-func
const App = new Function('isReferencesBox', `return {${method('citedKeys')}};`)(isReferencesBox);

const page = { content: [
  { type: 'text', html: '<p>A <span class="cite" data-cite="1-BBBBBBBB">(B 2020)</span> and '
    + '<span class="cite" data-cite="1-AAAAAAAA 1-BBBBBBBB">(A 2019; B 2020)</span></p>' },
  { type: 'section', source: { kind: 'protocol' }, blocks: [{ type: 'text', html: '<span class="cite" data-cite="2-CCCCCCCC">(C)</span>' }] },
  { type: 'steps', items: [{ html: '<span class="cite" data-cite="1-AAAAAAAA">(A 2019)</span>' }, { html: 'plain' }] },
  { type: 'section', source: { kind: 'references' }, blocks: [{ type: 'text', html: '<span class="ref" data-cite="9-ZZZZZZZZ">old</span>' }] },
] };
// In the order first cited, each once, from text, protocols and steps; never from the References box itself.
assert.deepStrictEqual(App.citedKeys(page), ['1-BBBBBBBB', '1-AAAAAAAA', '2-CCCCCCCC']);
assert.deepStrictEqual(App.citedKeys({ content: [] }), []);
console.log('references.test.js: ok');
