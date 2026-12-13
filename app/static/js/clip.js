// Tables copied from a spreadsheet (Excel, Google Sheets, LibreOffice), Word or a web page, pasted into
// the notebook: the copied cells as rows of text, and a table block made from them. The page uses it as
// window.Clip; Node's tests require it.
(function (root) {
  const Sheet = typeof module !== 'undefined' && module.exports ? require('./sheet.js') : root.Sheet;
  const newId = () => Math.random().toString(16).slice(2, 14);

  const Clip = {
    // As many as the server keeps of a table (app/content.py).
    MAX_ROWS: 500,
    MAX_COLUMNS: 40,

    /** The copied table, or null when what was copied is not one. */
    grid(data) {
      const text = data.getData('text/plain') || '';
      const html = data.getData('text/html') || '';
      // A bulleted or numbered list copied from Word or a web page puts a tab after each bullet: that
      // is a list, not a table of two columns, unless the copy says itself that it is a table.
      if (text.includes('\t') && !/<table/i.test(html) && this.lists(text)) return null;
      if (text.includes('\t')) return this.tsv(text);
      return /<table/i.test(html) ? this.html(html) : null;
    },

    // A list item's marker at the start of a line: a bullet, or a number or letter with . or ).
    // The marker kinds Word uses for its levels (•, then o, then ▪ or §) give the level when the copied
    // text has lost its indentation.
    BULLETS: { '•': 0, '●': 0, '∙': 0, '·': 0, '-': 0, '–': 0, '—': 0, '*': 0, '‣': 0, '⁃': 0,
               'o': 1, '◦': 1, '○': 1, '▪': 2, '▫': 2, '■': 2, '□': 2, '§': 2 },

    /** One line as a list item, {level, ordered, text}, or null when it is not one. */
    listItem(line) {
      const m = /^([ \t ]*)(\S+?)(\t|[  ]+)(.*)$/.exec(line);
      if (!m) return null;
      const [, indent, marker, gap, text] = m;
      const tabbed = gap.includes('\t');
      let level;
      let ordered = false;
      if (marker in this.BULLETS) {
        // "o" and the rarer bullets count only before a tab: "o well" is a sentence.
        if (!tabbed && !/^[•●∙·\-–—*‣⁃]$/.test(marker)) return null;
        level = this.BULLETS[marker];
      } else if (/^\d{1,3}[.)]$/.test(marker) || /^\(\d{1,3}\)$/.test(marker)) {
        ordered = true; level = 0;
      } else if (tabbed && (/^[a-z][.)]$/i.test(marker) || /^[ivx]{1,5}[.)]$/i.test(marker))) {
        ordered = true; level = /^[ivx]{1,5}[.)]$/.test(marker) && marker.length > 2 ? 2 : 1;
      } else return null;
      if (!text.trim()) return null;
      // Indentation, when the copy kept it, says the level: a tab or four spaces a step.
      const steps = (indent.match(/\t/g) || []).length + Math.floor(indent.replace(/\t/g, '').length / 4);
      return { level: steps || level, ordered, text: text.trim() };
    },

    /**
     * Copied text holding a list, as blocks in order: {type: 'text', text} for ordinary lines and
     * {type: 'list', ordered, items: [{level, text}]} for a run of list items. Null when it holds no
     * list, or when it is a table after all: a line with a tab that is not a list item.
     */
    lists(text) {
      const lines = String(text).replace(/\r\n?/g, '\n').split('\n');
      while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
      const blocks = [];
      let found = 0;
      for (const line of lines) {
        const item = line.trim() ? this.listItem(line) : null;
        if (!item) {
          if (line.includes('\t')) return null;       // a row of cells
          blocks.push({ type: 'text', text: line });
          continue;
        }
        found++;
        const last = blocks[blocks.length - 1];
        if (last && last.type === 'list' && (last.ordered === item.ordered || item.level > 0)) last.items.push(item);
        else blocks.push({ type: 'list', ordered: item.ordered, items: [item] });
      }
      // One "- " line alone is as likely a sentence as a list; a tab after the marker is a list.
      if (!found || (found < 2 && !/\t/.test(text))) return null;
      return blocks;
    },

    /** A table, or else lines of text taken as one column (to paste down a table's column). */
    gridOrLines(data) {
      const text = data.getData('text/plain') || '';
      return this.grid(data) || (text.trim().includes('\n') ? this.tsv(text) : null);
    },

    /** Tab-separated rows, as spreadsheets copy them: a cell holding a tab, a line break or a quote is in quotes. */
    tsv(text) {
      text = text.replace(/\r\n?/g, '\n');
      const rows = [];
      let row = [];
      let cell = '';
      let quoted = false;
      for (let i = 0; i < text.length; i++) {
        const ch = text[i];
        if (quoted) {
          if (ch !== '"') cell += ch;
          else if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false;
        } else if (ch === '"' && cell === '') quoted = true;
        else if (ch === '\t') { row.push(cell); cell = ''; } else if (ch === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; } else cell += ch;
      }
      if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
      return this.square(rows);
    },

    /** The first table in copied HTML, a cell spanning columns taking them all (its text in the first). */
    html(html) {
      const table = new DOMParser().parseFromString(html, 'text/html').querySelector('table');
      if (!table) return null;
      const rows = [...table.rows].map((tr) => [...tr.cells].flatMap((td) => [
        td.innerText ?? td.textContent, ...Array(Math.max(0, (td.colSpan || 1) - 1)).fill('')]));
      return this.square(rows.map((r) => r.map((v) => (v || '').replace(/\s+/g, ' ').trim())));
    },

    /**
     * Rows all as wide as the widest, without the empty lines at the end; no more than a table holds,
     * marked cut when there was more.
     */
    square(rows) {
      while (rows.length && rows[rows.length - 1].every((v) => v === '')) rows.pop();
      const width = Math.max(0, ...rows.map((r) => r.length));
      if (!rows.length || !width) return null;
      const grid = rows.slice(0, this.MAX_ROWS).map((r) => [...r, ...Array(width - r.length).fill('')].slice(0, this.MAX_COLUMNS));
      if (rows.length > this.MAX_ROWS || width > this.MAX_COLUMNS) grid.cut = true;
      return grid;
    },

    /** Rows as tab-separated text, as spreadsheets read it: a cell holding a tab, a line break or a quote goes in quotes. */
    tsvOf(grid) {
      const cell = (v) => (/[\t\r\n"]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
      return grid.map((row) => row.map((v) => cell(String(v ?? ''))).join('\t')).join('\r\n');
    },

    /**
     * Rows as an HTML table, for pasting into Word, Excel or a page. With `whole` (a table block) the
     * table itself goes with it, columns, formulas and all, so pasted into a notebook it comes back as
     * the same table and not only as the words it shows.
     */
    tableHtml(grid, whole = null, { names = false } = {}) {
      const attr = whole ? ` data-notebook-table="${encodeURIComponent(JSON.stringify(whole))}"` : '';
      const rows = grid.map((row, r) => `<tr>${row.map((v) => {
        const tag = names && r === 0 ? 'th' : 'td';
        return `<${tag}>${this.escape(v ?? '')}</${tag}>`;
      }).join('')}</tr>`);
      return `<table${attr}>${rows.join('')}</table>`;
    },

    /**
     * The table a notebook copied, from the HTML on the clipboard, as a new table: new ids, nothing
     * ticked (it is to be done again where it goes), at most as large as a table may be. `clean` makes
     * a cell's markup safe. Null when the clipboard holds no such table.
     */
    copiedTable(html, clean = (v) => this.escape(v)) {
      const m = /data-notebook-table="([^"]*)"/.exec(String(html || ''));
      if (!m) return null;
      let t;
      try { t = JSON.parse(decodeURIComponent(m[1].replace(/&amp;/g, '&'))); } catch { return null; }
      return this.tableFrom(t, clean);
    },

    /** A copied table as a new one (see copiedTable). */
    tableFrom(t, clean = (v) => this.escape(v)) {
      if (!t || !Array.isArray(t.columns) || !Array.isArray(t.rows) || !t.columns.length) return null;
      const KINDS = ['text', 'number', 'scaled', 'fill', 'check', 'formula'];
      const text = (v) => (typeof v === 'string' ? v : (typeof v === 'number' ? String(v) : ''));
      const columns = t.columns.slice(0, this.MAX_COLUMNS).map((col) => {
        col = col && typeof col === 'object' ? col : {};
        const out = { name: clean(text(col.name)), kind: KINDS.includes(col.kind) ? col.kind : 'text',
          unit: text(col.unit).slice(0, 30), formula: text(col.formula).slice(0, 500) };
        if (Number.isFinite(col.width) && col.width >= 40 && col.width <= 2000) out.width = Math.round(col.width);
        return out;
      });
      const rows = t.rows.slice(0, this.MAX_ROWS).map((row) => {
        const given = row && Array.isArray(row.cells) ? row.cells : [];
        return { id: newId(), cells: columns.map((col, c) => (col.kind === 'check' ? null : clean(text(given[c])))) };
      });
      const sc = t.scale && typeof t.scale === 'object' ? t.scale : null;
      const scale = sc ? { label: text(sc.label).slice(0, 60) || 'Reactions',
        value: Number.isFinite(+sc.value) ? +sc.value : 1, base: Number.isFinite(+sc.base) && +sc.base ? +sc.base : 1 } : null;
      const out = { id: newId(), type: 'table', title: text(t.title).slice(0, 200), scale, columns, rows };
      if (t.rows.length > this.MAX_ROWS || t.columns.length > this.MAX_COLUMNS) out.cut = true;
      // Its charts come too, each a chart of its own (a new id), so a table pasted twice has two sets; the
      // server keeps only what a chart may be (content.clean_charts).
      if (Array.isArray(t.charts)) {
        const charts = t.charts.filter((c) => c && typeof c === 'object' && !Array.isArray(c)).slice(0, 4).map((c) => ({ ...c, id: newId() }));
        if (charts.length) out.charts = charts;
      }
      return out;
    },

    /**
     * A notebook box as HTML for the clipboard: what it shows, for Word or a page, with the box itself
     * along, so pasted into a notebook it comes back as the same box.
     */
    blockHtml(block, shown) {
      return `<div data-notebook-block="${encodeURIComponent(JSON.stringify(block))}">${shown}</div>`;
    },

    /**
     * The box a notebook copied, from the HTML on the clipboard, as a new box: new ids, nothing ticked
     * (it is to be done again where it goes). `clean.block` makes text's markup safe, `clean.inline` a
     * step's, a task's or a cell's. Null when the clipboard holds no such box.
     */
    copiedBlock(html, clean = {}) {
      const m = /data-notebook-block="([^"]*)"/.exec(String(html || ''));
      if (!m) return null;
      let b;
      try { b = JSON.parse(decodeURIComponent(m[1].replace(/&amp;/g, '&'))); } catch { return null; }
      return this.freshBlock(b, { block: clean.block || ((v) => this.escape(v)), inline: clean.inline || ((v) => this.escape(v)) });
    },

    BLOCK_TYPES: ['text', 'table', 'steps', 'tasks', 'section', 'gel'],

    freshBlock(b, clean, nested = false) {
      if (!b || typeof b !== 'object' || Array.isArray(b) || !this.BLOCK_TYPES.includes(b.type)) return null;
      const text = (v, n = 300) => (typeof v === 'string' ? v : (typeof v === 'number' ? String(v) : '')).slice(0, n);
      const items = (list) => (Array.isArray(list) ? list : []).filter((i) => i && typeof i === 'object');
      const id = newId();
      switch (b.type) {
        case 'text': return { id, type: 'text', html: clean.block(text(b.html, 200000)) };
        case 'table': return this.tableFrom(b, clean.inline);
        case 'steps': return { id, type: 'steps', title: text(b.title),
          items: items(b.items).map((i) => ({ id: newId(), html: clean.inline(typeof i.html === 'string' ? i.html : this.escape(text(i.text, 2000))) })) };
        case 'tasks': return { id, type: 'tasks', title: text(b.title),
          items: items(b.items).map((i) => ({ id: newId(), html: clean.inline(text(i.html, 8000)), priority: text(i.priority, 20) || 'normal' })) };
        case 'gel': return { id, type: 'gel', title: text(b.title), attachment: text(b.attachment, 48), order: b.order === 'clicks' ? 'clicks' : 'rows',
          lanes: items(b.lanes).map((l) => ({ id: newId(), x: +l.x || 0, y: +l.y || 0, label: text(l.label, 100), note: text(l.note, 1000) })) };
        case 'section': {
          // A protocol put into a page goes in as one box: not into another one (the server keeps sections one deep).
          if (nested) return null;
          const src = b.source && typeof b.source === 'object' ? b.source : {};
          return { id, type: 'section', title: text(b.title),
            source: { kind: text(src.kind, 40), id: text(src.id, 80), version: Number.isInteger(src.version) ? src.version : null, name: text(src.name) },
            blocks: items(b.blocks).map((x) => this.freshBlock(x, clean, true)).filter(Boolean) };
        }
        default: return null;
      }
    },

    /** The photos and files a box shows: a gel's photo, and pictures in its text, steps, tasks or cells. */
    attachmentsIn(block) {
      const json = JSON.stringify(block);
      const found = new Set();
      for (const m of json.matchAll(/data-attachment=\\"([0-9a-f]{12,48})\\"/g)) found.add(m[1]);
      for (const m of json.matchAll(/"attachment":"([0-9a-f]{12,48})"/g)) found.add(m[1]);
      return [...found];
    },

    /** The box with its photos and files pointed at their copies ({old id: new id}). */
    withAttachments(block, copied) {
      let json = JSON.stringify(block);
      for (const [from, to] of Object.entries(copied || {})) {
        if (/^[0-9a-f]{12,48}$/.test(from) && /^[0-9a-f]{12,48}$/.test(to)) json = json.split(from).join(to);
      }
      return JSON.parse(json);
    },

    // A cell is kept as markup (app/content.py INLINE_TAGS), so copied words go in as words.
    escape: (v) => String(v).replace(/[&<>"]/g, (ch) => `&#${ch.charCodeAt(0)};`),

    number: (v) => v.trim() !== '' && Number.isFinite(Number(v.trim().replace(',', '.'))),
    ticked: (v) => /^(true|yes|ja|waar|x|✓|✔|1|done)$/i.test(v.trim()),

    /**
     * A table block from copied rows. A first row of names over the rest (none of them a number) names
     * the columns; a column of numbers only is a number column, so formulas can use it.
     */
    table(grid) {
      const named = grid.length > 1 && grid[0].every((v) => v.trim() && !this.number(v));
      const body = named ? grid.slice(1) : grid;
      const columns = grid[0].map((v, c) => ({
        name: named ? v.trim() : `Column ${Sheet.colName(c)}`,
        kind: body.some((row) => this.number(row[c])) && body.every((row) => !row[c].trim() || this.number(row[c])) ? 'number' : 'text',
        unit: '', formula: '',
      }));
      return { id: newId(), type: 'table', title: '', scale: null, columns,
        rows: body.map((row) => ({ id: newId(), cells: row.map((v) => this.escape(v.trim())) })) };
    },
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = Clip;
  else root.Clip = Clip;
}(typeof window !== 'undefined' ? window : globalThis));
