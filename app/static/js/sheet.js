/**
 * The arithmetic of active tables.
 *
 * A table has columns, each of a kind:
 *   text      words, as typed
 *   number    a number, as typed
 *   scaled    an amount for the table's base (one reaction), shown multiplied
 *             by the scale (the number of reactions set above the table)
 *   formula   worked out from other cells by the column's formula
 *   fill      left blank in a protocol, filled in when it is used
 *   check     ticked off (who and when is recorded by the server)
 *
 * Any cell starting with "=" is a formula of its own, written as in Excel, over the
 * cells of the table: A1 is column A of the first row, A1:C3 a range, A:C whole
 * columns, 2:3 whole rows; $A$1 reads as A1. A column formula may also name a
 * column alone (=B*C) to mean that column in the same row, and a one-column range
 * used where one value is wanted is its cell in the same row, as in Excel. N is
 * the scale's value (the number of reactions); a scaled column multiplies by N
 * divided by the scale's base itself. "Text" in quotes, & joins text, 5% is 0.05.
 * Functions, by Excel's names: SUM, PRODUCT, MIN, MAX, AVERAGE, MEDIAN, COUNT,
 * COUNTA, COUNTBLANK, COUNTIF, SUMIF, AVERAGEIF, SUMPRODUCT, STDEV(.S/.P),
 * VAR(.S/.P), ROUND, ROUNDUP, ROUNDDOWN, TRUNC, INT, MOD, ABS, SQRT, POWER, EXP,
 * LN, LOG, LOG10, PI, IF, IFERROR, AND, OR, NOT, TRUE, FALSE, CONCAT, and for standard
 * curves SLOPE, INTERCEPT, RSQ and FORECAST (FORECAST.LINEAR), all as Excel fits a line.
 *
 * A formula waiting on a cell nobody has filled in yet shows nothing, rather
 * than a number worked out from a blank. A blank number or fill-in cell in a
 * row that has something else in it counts as not filled in yet, so a SUM over
 * it waits too (the water to make up 20 µL waits for every DNA volume); rows
 * left empty altogether are ignored.
 *
 * Works in the browser (window.Sheet) and in Node (require), for the tests.
 */
(function (root) {
  const PENDING = { pending: true };
  class SheetError extends Error {}

  const colIndex = (letters) => {
    let n = 0;
    for (const ch of letters.toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64);
    return n - 1;
  };
  const colName = (index) => {
    let s = '';
    for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) s = String.fromCharCode(65 + ((n - 1) % 26)) + s;
    return s;
  };

  // One piece of a formula: whole rows (2:3), a number, "text", a function's name (it is followed by "(",
  // and may have a dot, as STDEV.S), a cell, column or range (A1, B, A1:C3, A:C), or an operator.
  // A $ (an absolute reference, as Excel writes them) is read and makes no difference here.
  const TOKEN = /(\$?\d+:\$?\d+)|(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)|"((?:[^"]|"")*)"|([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)+|[A-Za-z][A-Za-z0-9]*(?=\s*\())|(\$?)([A-Za-z]+)(\$?)(\d+)?(?::(\$?)([A-Za-z]+)(\$?)(\d+)?)?|(<=|>=|<>|[-+*/^(),;<>=&%])/y;

  function tokenize(src) {
    const tokens = [];
    let pos = 0;
    while (pos < src.length) {
      if (/\s/.test(src[pos])) { pos += 1; continue; }
      TOKEN.lastIndex = pos;
      const m = TOKEN.exec(src);
      if (!m) throw new SheetError(`cannot read "${src.slice(pos).trim()}"`);
      pos = TOKEN.lastIndex;
      if (m[1] !== undefined) {
        const [a, b] = m[1].split(':');
        tokens.push({ t: 'rows', r1: +a.replace('$', '') - 1, r2: +b.replace('$', '') - 1, abs1: a[0] === '$', abs2: b[0] === '$' });
      } else if (m[2] !== undefined) tokens.push({ t: 'num', v: parseFloat(m[2]) });
      else if (m[3] !== undefined) tokens.push({ t: 'str', v: m[3].replace(/""/g, '"') });
      else if (m[4] !== undefined) tokens.push({ t: 'fn', v: m[4].toUpperCase() });
      else if (m[6] !== undefined) {
        if (m[10] !== undefined) {
          if ((m[8] === undefined) !== (m[12] === undefined)) throw new SheetError(`${m[0]}: give both ends a row number, or neither`);
          if (m[8] === undefined) tokens.push({ t: 'cols', c1: colIndex(m[6]), c2: colIndex(m[10]) });
          else tokens.push({ t: 'range', c1: colIndex(m[6]), r1: +m[8] - 1, c2: colIndex(m[10]), r2: +m[12] - 1, abs1: m[7] === '$', abs2: m[11] === '$' });
        } else if (m[8] !== undefined) tokens.push({ t: 'ref', c: colIndex(m[6]), r: +m[8] - 1, abs1: m[7] === '$' });
        else tokens.push({ t: 'name', v: m[6].toUpperCase() });
      } else tokens.push({ t: 'op', v: m[13] === ';' ? ',' : m[13] });
    }
    return tokens;
  }

  const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

  /**
   * One value where one is wanted. A range of one column, used where one value is wanted, is its cell
   * in the row being worked out, as Excel has it (=A:A*2 in row 3 is A3*2); any other range is an error.
   */
  function scalar(v) {
    if (!Array.isArray(v)) return v;
    if (v.here !== undefined) return v.here;
    throw new SheetError('a range needs a function, e.g. SUM');
  }

  function arith(a, b, f) {
    a = scalar(a); b = scalar(b);
    if (a === PENDING || b === PENDING || a === null || b === null) return PENDING;
    if (!isNum(a) || !isNum(b)) throw new SheetError('not a number');
    return f(a, b);
  }

  /**
   * Two values compared, as Excel compares them: numbers as numbers, text without regard to case,
   * a number before any text. A blank is 0 beside a number and "" beside text.
   */
  function compare(a, b, op) {
    a = scalar(a); b = scalar(b);
    if (a === PENDING || b === PENDING) return PENDING;
    if (a === null) a = typeof b === 'string' ? '' : 0;
    if (b === null) b = typeof a === 'string' ? '' : 0;
    let d;
    if (isNum(a) && isNum(b)) d = a === b ? 0 : (a < b ? -1 : 1);
    else if (typeof a === 'string' && typeof b === 'string') {
      const x = a.toLowerCase();
      const y = b.toLowerCase();
      d = x === y ? 0 : (x < y ? -1 : 1);
    } else d = isNum(a) ? -1 : 1;
    return { '<': d < 0, '>': d > 0, '<=': d <= 0, '>=': d >= 0, '=': d === 0, '<>': d !== 0 }[op] ? 1 : 0;
  }

  /** True as IF reads a condition: not 0, not empty. */
  const truthy = (v) => !(v === 0 || v === '' || v === null || Number.isNaN(v));

  // The numbers among some values; null when one is still to be filled in, so the answer waits for it.
  function numbers(list) {
    const xs = [];
    for (const v of list.flat(Infinity)) {
      if (v === PENDING) return null;
      if (isNum(v)) xs.push(v);
    }
    return xs;
  }
  // A function of the numbers given, cells and ranges alike; `none` when there are none.
  const over = (f, none = PENDING) => (list) => {
    const xs = numbers(list);
    if (xs === null) return PENDING;
    return xs.length ? f(xs) : none;
  };
  const total = (xs) => xs.reduce((a, b) => a + b, 0);
  function spread(xs, sample) {
    const n = xs.length - (sample ? 1 : 0);
    if (n <= 0) throw new SheetError('#DIV/0');
    const mean = total(xs) / xs.length;
    return total(xs.map((x) => (x - mean) ** 2)) / n;
  }
  function median(xs) {
    const s = [...xs].sort((a, b) => a - b);
    const mid = Math.floor(s.length / 2);
    return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  }
  // A number argument: waits when it is still to come, an error when it is not a number.
  function num(v) {
    v = scalar(v);
    if (v === PENDING || v === null) return PENDING;
    if (!isNum(v)) throw new SheetError('not a number');
    return v;
  }
  // A function of number arguments, given one by one.
  const math = (f) => (list) => {
    const xs = list.map(num);
    return xs.includes(PENDING) ? PENDING : f(...xs);
  };
  /**
   * Rounded as Excel rounds: halves away from zero, to `digits` places (fewer than none rounds to tens,
   * hundreds...); `how` 'up' is away from zero, 'down' towards it. 1.005 rounds to 1.01, as it reads.
   */
  function excelRound(x, digits = 0, how = 'near') {
    const k = 10 ** Math.trunc(digits);
    const y = Number((Math.abs(x) * k).toPrecision(15));
    const r = how === 'up' ? Math.ceil(y) : (how === 'down' ? Math.floor(y) : Math.floor(y + 0.5));
    return x >= 0 ? r / k : -r / k;
  }
  function positive(x) { if (x <= 0) throw new SheetError('#NUM'); return x; }
  /**
   * The straight line through (x, y) pairs, as Excel's SLOPE, INTERCEPT, RSQ and FORECAST fit it. Pairs
   * are taken position by position; a pair with text or a blank in it is left out, as in Excel, and one
   * still to be filled in makes the whole fit wait. Returns { slope, intercept, sxx, sxy, syy }.
   */
  function fit(knownY, knownX) {
    const ys = [knownY].flat(Infinity);
    const xs = [knownX].flat(Infinity);
    if (ys.length !== xs.length) throw new SheetError('#N/A: the ranges are not the same size');
    const pts = [];
    for (let k = 0; k < ys.length; k++) {
      if (ys[k] === PENDING || xs[k] === PENDING) return PENDING;
      if (isNum(ys[k]) && isNum(xs[k])) pts.push([xs[k], ys[k]]);
    }
    if (pts.length < 2) throw new SheetError('#DIV/0');
    const n = pts.length;
    const mx = pts.reduce((s, p) => s + p[0], 0) / n;
    const my = pts.reduce((s, p) => s + p[1], 0) / n;
    let sxx = 0; let sxy = 0; let syy = 0;
    for (const [x, y] of pts) { sxx += (x - mx) ** 2; sxy += (x - mx) * (y - my); syy += (y - my) ** 2; }
    if (sxx === 0) throw new SheetError('#DIV/0');
    const slope = sxy / sxx;
    return { slope, intercept: my - slope * mx, sxx, sxy, syy };
  }
  const regression = (what) => (list) => {
    if (what === 'forecast') {
      if (list.length !== 3) throw new SheetError('#VALUE: FORECAST takes x, the known y values and the known x values');
      const x = num(list[0]);
      const line = fit(list[1], list[2]);
      if (x === PENDING || line === PENDING) return PENDING;
      return line.intercept + line.slope * x;
    }
    if (list.length !== 2) throw new SheetError('#VALUE: it takes the known y values, then the known x values');
    const line = fit(list[0], list[1]);
    if (line === PENDING) return PENDING;
    if (what === 'slope') return line.slope;
    if (what === 'intercept') return line.intercept;
    if (line.syy === 0) throw new SheetError('#DIV/0');
    return (line.sxy * line.sxy) / (line.sxx * line.syy);
  };

  /** A test as COUNTIF and SUMIF take one: 5, ">5", "<>0", "x", "pos*" (* and ? stand for any letters). */
  function criterion(given) {
    let op = '=';
    let want = given;
    if (typeof given === 'string') {
      const m = /^(<=|>=|<>|<|>|=)?([\s\S]*)$/.exec(given);
      op = m[1] || '=';
      want = literal(m[2]) ?? '';
    }
    if (typeof want === 'string' && (op === '=' || op === '<>') && /[*?]/.test(want)) {
      const re = new RegExp(`^${want.replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '[\\s\\S]*').replace(/\?/g, '[\\s\\S]')}$`, 'i');
      return (v) => (typeof v === 'string' && re.test(v)) === (op === '=');
    }
    return (v) => {
      if (v === PENDING || v === null) v = '';
      if (typeof want === 'number' && typeof v !== 'number') return op === '<>';
      if (typeof want === 'string' && typeof v !== 'string') return op === '<>';
      return compare(v, want, op) === 1;
    };
  }
  function ifs(list, average) {
    const where = [list[0]].flat(Infinity);
    const test = criterion(scalar(list[1]));
    const from = list.length > 2 ? [list[2]].flat(Infinity) : where;
    const xs = [];
    for (let k = 0; k < where.length; k++) {
      if (!test(where[k])) continue;
      if (from[k] === PENDING) return PENDING;
      if (isNum(from[k])) xs.push(from[k]);
    }
    if (!average) return total(xs);
    if (!xs.length) throw new SheetError('#DIV/0');
    return total(xs) / xs.length;
  }

  /**
   * The functions, by Excel's names. Each takes its arguments worked out (a range as the list of its
   * cells); IF and IFERROR are worked out as they are read, so only the branch taken counts.
   */
  const FUNCTIONS = {
    SUM: over(total, 0),
    PRODUCT: over((xs) => xs.reduce((a, b) => a * b, 1), 0),
    MIN: over((xs) => Math.min(...xs)),
    MAX: over((xs) => Math.max(...xs)),
    AVERAGE: over((xs) => total(xs) / xs.length),
    MEDIAN: over(median),
    COUNT: over((xs) => xs.length, 0),
    COUNTA: (list) => list.flat(Infinity).filter((v) => v !== null && v !== '' && v !== PENDING).length,
    COUNTBLANK: (list) => list.flat(Infinity).filter((v) => v === null || v === '' || v === PENDING).length,
    'STDEV.S': over((xs) => Math.sqrt(spread(xs, true))),
    'STDEV.P': over((xs) => Math.sqrt(spread(xs, false))),
    'VAR.S': over((xs) => spread(xs, true)),
    'VAR.P': over((xs) => spread(xs, false)),
    SUMPRODUCT: (list) => {
      const arrays = list.map((a) => [a].flat(Infinity));
      const n = arrays[0] ? arrays[0].length : 0;
      if (arrays.some((a) => a.length !== n)) throw new SheetError('#VALUE: the ranges are not the same size');
      let s = 0;
      for (let k = 0; k < n; k++) {
        let p = 1;
        for (const a of arrays) { if (a[k] === PENDING) return PENDING; p *= isNum(a[k]) ? a[k] : 0; }
        s += p;
      }
      return s;
    },
    COUNTIF: (list) => {
      const test = criterion(scalar(list[1]));
      return [list[0]].flat(Infinity).filter((v) => test(v)).length;
    },
    SUMIF: (list) => ifs(list, false),
    AVERAGEIF: (list) => ifs(list, true),
    ROUND: math((x, d = 0) => excelRound(x, d)),
    ROUNDUP: math((x, d = 0) => excelRound(x, d, 'up')),
    ROUNDDOWN: math((x, d = 0) => excelRound(x, d, 'down')),
    TRUNC: math((x, d = 0) => excelRound(x, d, 'down')),
    INT: math((x) => Math.floor(x)),
    MOD: math((a, b) => { if (b === 0) throw new SheetError('#DIV/0'); return a - b * Math.floor(a / b); }),
    ABS: math((x) => Math.abs(x)),
    SQRT: math((x) => { if (x < 0) throw new SheetError('#NUM'); return Math.sqrt(x); }),
    POWER: math((a, b) => a ** b),
    EXP: math((x) => Math.exp(x)),
    LN: math((x) => Math.log(positive(x))),
    LOG: math((x, base = 10) => Math.log(positive(x)) / Math.log(positive(base))),
    LOG10: math((x) => Math.log10(positive(x))),
    PI: () => Math.PI,
    SLOPE: regression('slope'),
    INTERCEPT: regression('intercept'),
    RSQ: regression('rsq'),
    FORECAST: regression('forecast'),
    'FORECAST.LINEAR': regression('forecast'),
    AND: (list) => { const v = list.flat(Infinity); if (v.includes(PENDING)) return PENDING; const xs = v.filter((x) => x !== null); if (!xs.length) throw new SheetError('#VALUE'); return xs.every(truthy) ? 1 : 0; },
    OR: (list) => { const v = list.flat(Infinity); if (v.includes(PENDING)) return PENDING; const xs = v.filter((x) => x !== null); if (!xs.length) throw new SheetError('#VALUE'); return xs.some(truthy) ? 1 : 0; },
    NOT: (list) => { const v = scalar(list[0]); return v === PENDING ? PENDING : (truthy(v) ? 0 : 1); },
    TRUE: () => 1,
    FALSE: () => 0,
    CONCAT: (list) => { const v = list.flat(Infinity); if (v.includes(PENDING)) return PENDING; return v.map(asText).join(''); },
  };
  const ALIASES = { AVG: 'AVERAGE', STDEV: 'STDEV.S', STDEVP: 'STDEV.P', VAR: 'VAR.S', VARP: 'VAR.P', CONCATENATE: 'CONCAT' };
  const asText = (v) => (v === null ? '' : (typeof v === 'number' ? show(v) : String(v)));

  /**
   * Evaluate one formula (without its "="), reading cells through `get(row, col)`; `row` is the row
   * being worked out, `rows` and `cols` how many the table has (for whole columns and rows).
   */
  function evaluate(src, ctx) {
    const tokens = tokenize(src);
    let i = 0;
    const peek = () => tokens[i];
    const take = (v) => { if (tokens[i] && tokens[i].t === 'op' && tokens[i].v === v) { i += 1; return true; } return false; };
    const close = () => { if (!take(')')) throw new SheetError('missing )'); };
    // Step over one argument without working it out: the branch of an IF not taken.
    function skip() {
      let depth = 0;
      while (i < tokens.length) {
        const v = tokens[i].t === 'op' ? tokens[i].v : null;
        if (depth === 0 && (v === ',' || v === ')')) return;
        if (v === '(') depth += 1;
        if (v === ')') depth -= 1;
        i += 1;
      }
    }
    const block = (r1, r2, c1, c2) => {
      const out = [];
      for (let r = r1; r <= r2; r++) for (let c = c1; c <= c2; c++) out.push(ctx.get(r, c));
      if (c1 === c2 && ctx.row !== undefined && ctx.row >= r1 && ctx.row <= r2) out.here = out[ctx.row - r1];
      return out;
    };
    // A column's formula is written for its first row and moves down with each row, as Excel fills a
    // formula down: in row 3, A1:B1 is A3:B3. A $ before the row number keeps it where it is ($A$1).
    const at = (r, abs) => (abs ? r : r + (ctx.shift || 0));
    const size = (key) => { if (ctx[key] === undefined) throw new SheetError('a whole column or row needs a table'); return ctx[key]; };

    function callIf() {
      const c = scalar(expression());
      if (!take(',')) throw new SheetError('IF needs a value for when it is true');
      if (c === PENDING) { skip(); if (take(',')) skip(); close(); return PENDING; }
      const yes = truthy(c);
      let v = '';
      if (yes) v = expression(); else skip();
      if (take(',')) { if (yes) skip(); else v = expression(); }
      close();
      return v;
    }
    function callIferror() {
      const at = i;
      let v;
      let failed = false;
      try { v = scalar(expression()); } catch (err) {
        if (!(err instanceof SheetError)) throw err;
        failed = true;
        i = at;
        skip();
      }
      if (!take(',')) throw new SheetError('IFERROR needs a value for an error');
      if (failed) v = expression(); else skip();
      close();
      return v;
    }

    function primary() {
      const tok = tokens[i++];
      if (!tok) throw new SheetError('formula ends too soon');
      if (tok.t === 'num' || tok.t === 'str') return tok.v;
      if (tok.t === 'ref') return ctx.get(at(tok.r, tok.abs1), tok.c);
      if (tok.t === 'range') {
        const r1 = at(tok.r1, tok.abs1);
        const r2 = at(tok.r2, tok.abs2);
        return block(Math.min(r1, r2), Math.max(r1, r2), Math.min(tok.c1, tok.c2), Math.max(tok.c1, tok.c2));
      }
      // Whole columns (A:C) and whole rows (2:3), as far as the table goes.
      if (tok.t === 'cols') return block(0, size('rows') - 1, Math.min(tok.c1, tok.c2), Math.max(tok.c1, tok.c2));
      if (tok.t === 'rows') {
        const r1 = at(tok.r1, tok.abs1);
        const r2 = at(tok.r2, tok.abs2);
        return block(Math.min(r1, r2), Math.max(r1, r2), 0, size('cols') - 1);
      }
      if (tok.t === 'fn') {
        if (!take('(')) throw new SheetError(`${tok.v} needs (`);
        const name = ALIASES[tok.v] || tok.v;
        if (name === 'IF') return callIf();
        if (name === 'IFERROR') return callIferror();
        const fn = FUNCTIONS[name];
        if (!fn) throw new SheetError(`no function ${tok.v}`);
        const list = [];
        if (!take(')')) {
          do { list.push(expression()); } while (take(','));
          close();
        }
        return fn(list);
      }
      if (tok.t === 'name') {
        if (tok.v === 'N') return ctx.scale;
        if (tok.v === 'TRUE') return 1;
        if (tok.v === 'FALSE') return 0;
        // A column alone: that column, in the row being worked out.
        if (ctx.row === undefined) throw new SheetError(`${tok.v} needs a row number`);
        return ctx.get(ctx.row, colIndex(tok.v));
      }
      if (tok.t === 'op' && tok.v === '(') {
        const v = expression();
        close();
        return v;
      }
      throw new SheetError(`unexpected ${tok.v}`);
    }
    // A sign goes before a power, as in Excel: -2^2 is 4. A % after a value is a hundredth of it.
    function unary() {
      if (take('-')) return arith(0, unary(), (a, b) => a - b);
      if (take('+')) return unary();
      let v = primary();
      while (take('%')) v = arith(v, 100, (a, b) => a / b);
      return v;
    }
    function power() {
      let v = unary();
      while (take('^')) { const r = unary(); v = arith(v, r, (a, b) => a ** b); }
      return v;
    }
    function term() {
      let v = power();
      while (peek() && peek().t === 'op' && (peek().v === '*' || peek().v === '/')) {
        const op = tokens[i++].v;
        const r = power();
        v = arith(v, r, (a, b) => {
          if (op === '/' && b === 0) throw new SheetError('#DIV/0');
          return op === '*' ? a * b : a / b;
        });
      }
      return v;
    }
    function sum() {
      let v = term();
      while (peek() && peek().t === 'op' && (peek().v === '+' || peek().v === '-')) {
        const op = tokens[i++].v;
        const r = term();
        v = arith(v, r, (a, b) => (op === '+' ? a + b : a - b));
      }
      return v;
    }
    // & joins text: "Tube "&A1.
    function joined() {
      let v = sum();
      while (take('&')) {
        const r = sum();
        const a = scalar(v);
        const b = scalar(r);
        v = a === PENDING || b === PENDING ? PENDING : asText(a) + asText(b);
      }
      return v;
    }
    function expression() {
      let v = joined();
      while (peek() && peek().t === 'op' && ['<', '>', '<=', '>=', '=', '<>'].includes(peek().v)) {
        const op = tokens[i++].v;
        v = compare(v, joined(), op);
      }
      return v;
    }
    const value = expression();
    if (i < tokens.length) throw new SheetError(`unexpected ${tokens[i].v ?? 'text'}`);
    return value;
  }

  /**
   * A cell's value without its formatting: a cell may carry bold, italic and the rest,
   * which are not part of what it says. "<b>5</b>" is the number 5, and a formula stays
   * one however it is dressed. Kept the same as app/content.py strip_tags.
   */
  const plain = (raw) => (typeof raw === 'string'
    ? raw.replace(/<[^>]*>/g, '').replace(/&(lt|gt|amp|quot|#39|nbsp);/g,
      (m, n) => ({ lt: '<', gt: '>', amp: '&', quot: '"', '#39': "'", nbsp: ' ' }[n]))
    : raw);

  const literal = (raw) => {
    const s = String(raw ?? '').trim();
    if (s === '') return null;
    const n = Number(s.replace(',', '.'));
    return Number.isFinite(n) && /^[-+]?(\d|\.\d)/.test(s) ? n : s;
  };

  /**
   * Work out every cell of a table. Returns rows of {value, display, error,
   * formula}: value a number, text, null (empty) or PENDING; display the text
   * to show.
   */
  function compute(table) {
    const columns = table.columns || [];
    const rows = table.rows || [];
    const scale = table.scale ? Number(table.scale.value) || 0 : 1;
    const base = table.scale ? Number(table.scale.base) || 1 : 1;
    const factor = scale / base;
    const memo = new Map();
    const busy = new Set();
    const NUMERIC = new Set(['number', 'scaled', 'fill']);
    const rawAt = (r, c) => plain((rows[r]?.cells || [])[c]);
    const rowUsed = rows.map((row, r) => columns.some((col, c) => col.kind !== 'check'
      && String(rawAt(r, c) ?? '').trim() !== ''));

    // A cell's formula, and how far down it moves: a cell's own formula stays as written, its
    // column's is written for the first row and moves down with each row.
    function cellFormula(r, c) {
      const col = columns[c] || {};
      const raw = rawAt(r, c);
      if (typeof raw === 'string' && raw.trim().startsWith('=')) return { src: raw.trim().slice(1), shift: 0 };
      if ((raw === '' || raw === null || raw === undefined) && col.kind === 'formula' && col.formula) {
        return { src: String(col.formula).trim().replace(/^=/, ''), shift: r };
      }
      return null;
    }

    function get(r, c) {
      if (r < 0 || c < 0 || r >= rows.length || c >= columns.length) throw new SheetError('#REF');
      const key = `${r}:${c}`;
      if (memo.has(key)) {
        const m = memo.get(key);
        if (m.error) throw new SheetError(m.error);
        return m.value;
      }
      if (busy.has(key)) throw new SheetError('#CYCLE');
      busy.add(key);
      let result;
      try {
        const col = columns[c] || {};
        const raw = rawAt(r, c);
        const formula = cellFormula(r, c);
        if (col.kind === 'check') result = { value: raw ? 1 : 0 };
        else if (formula !== null) {
          let v = scalar(evaluate(formula.src, { get, row: r, shift: formula.shift, scale, rows: rows.length, cols: columns.length }));
          if (col.kind === 'scaled' && isNum(v)) v *= factor;
          result = { value: v, formula: true };
        } else {
          let v = literal(raw);
          if (col.kind === 'scaled' && isNum(v)) v *= factor;
          // Still to be filled in: whatever adds it up waits for it.
          if (v === null && NUMERIC.has(col.kind) && rowUsed[r]) v = PENDING;
          result = { value: v };
        }
      } catch (err) {
        result = { value: null, error: err instanceof SheetError ? err.message : String(err) };
      }
      busy.delete(key);
      memo.set(key, result);
      if (result.error) throw new SheetError(result.error);
      return result.value;
    }

    return rows.map((row, r) => columns.map((col, c) => {
      try { get(r, c); } catch (e) { /* recorded in memo */ }
      const m = memo.get(`${r}:${c}`) || { value: null };
      return { ...m, display: m.error ? `#${m.error.replace(/^#/, '')}` : show(m.value) };
    }));
  }

  /** A number as people write it: no float noise, a sensible number of decimals. */
  function show(value) {
    if (value === null || value === undefined || value === PENDING) return '';
    if (typeof value !== 'number') return String(value);
    if (!Number.isFinite(value)) return '#NUM';
    const abs = Math.abs(value);
    if (abs !== 0 && abs < 0.1) return String(Number(value.toPrecision(2)));
    return String(Math.round(value * 100) / 100);
  }

  /**
   * A formula with its columns moved: `where(c)` is where column c is now, of `count` columns. A cell
   * (B2), a column alone (B) and a range (A1:C3, A:C) each follow the columns they named; a range whose
   * columns are no longer side by side is written as the runs that are (A:B, D), which SUM and the rest
   * read the same. Text in quotes, function names, whole rows, N and anything past the table's last
   * column stay as they are. A cell may hold formatting: only the text between its tags is read.
   */
  function moveInFormula(src, where, count) {
    const inTable = (c) => c >= 0 && c < count;
    const runs = (c1, c2) => {
      const placed = [];
      for (let c = Math.min(c1, c2); c <= Math.max(c1, c2); c++) placed.push(inTable(c) ? where(c) : c);
      placed.sort((a, b) => a - b);
      const out = [];
      for (const c of placed) {
        const last = out[out.length - 1];
        if (last && c === last[1] + 1) last[1] = c; else out.push([c, c]);
      }
      return out;
    };
    const text = (s) => {
      let out = '';
      let pos = 0;
      while (pos < s.length) {
        TOKEN.lastIndex = pos;
        const m = TOKEN.exec(s);
        if (!m) { out += s[pos]; pos += 1; continue; }
        pos = TOKEN.lastIndex;
        if (m[6] === undefined) { out += m[0]; continue; }
        const c1 = colIndex(m[6]);
        if (m[10] !== undefined) {
          const c2 = colIndex(m[10]);
          if (!inTable(c1) && !inTable(c2)) { out += m[0]; continue; }
          out += runs(c1, c2).map(([a, b]) => (a === b && m[8] !== undefined && m[8] === m[12]
            ? `${m[5]}${colName(a)}${m[7]}${m[8]}`
            : `${m[5]}${colName(a)}${m[7]}${m[8] ?? ''}:${m[9]}${colName(b)}${m[11]}${m[12] ?? ''}`)).join(', ');
        } else if (['N', 'TRUE', 'FALSE'].includes(m[6].toUpperCase()) && m[8] === undefined) out += m[0];
        else out += inTable(c1) ? `${m[5]}${colName(where(c1))}${m[7]}${m[8] ?? ''}` : m[0];
      }
      return out;
    };
    return String(src).split(/(<[^>]*>)/).map((part, k) => (k % 2 ? part : text(part))).join('');
  }

  /**
   * Move a table's column from one place to another, its cells with it, and every formula in the
   * table rewritten so it still means the same cells. False when there is nothing to move.
   */
  function moveColumn(table, from, to) {
    const count = table.columns.length;
    if (from === to || from < 0 || to < 0 || from >= count || to >= count) return false;
    const order = [...Array(count).keys()];
    order.splice(to, 0, ...order.splice(from, 1));       // order[new place] = old place
    const where = new Array(count);
    order.forEach((old, now) => { where[old] = now; });
    const place = (c) => where[c];
    const isFormula = (v) => typeof v === 'string' && plain(v).trim().startsWith('=');
    table.columns.splice(0, count, ...order.map((c) => table.columns[c]));
    for (const col of table.columns) {
      if (col && col.formula) col.formula = moveInFormula(col.formula, place, count);
    }
    for (const row of table.rows) {
      const cells = row.cells || [];
      row.cells = order.map((c) => (isFormula(cells[c]) ? moveInFormula(cells[c], place, count) : (cells[c] ?? null)));
    }
    chartColumns(table, place);
    return true;
  }

  /**
   * A table's charts after its columns changed: `where(c)` is where column c is now, or -1 when it is
   * gone. A chart whose x column has gone, or with nothing left to plot, goes with it.
   */
  function chartColumns(table, where) {
    if (!Array.isArray(table.charts)) return;
    const moved = (letter) => {
      const now = where(colIndex(letter));
      return now >= 0 ? colName(now) : null;
    };
    table.charts = table.charts.map((chart) => {
      const out = { ...chart, x: moved(chart.x), y: (chart.y || []).map(moved).filter(Boolean) };
      if (chart.colors) {
        // A column's chosen colour goes where the column goes, and with it when it is taken out.
        const colors = Object.fromEntries(Object.entries(chart.colors).map(([l, c]) => [moved(l), c]).filter(([l]) => l && out.y.includes(l)));
        if (Object.keys(colors).length) out.colors = colors; else delete out.colors;
      }
      if (chart.by) {
        // The column that tells repeats apart goes where it goes; taken out, repeats are told apart by x alone.
        const by = moved(chart.by);
        if (by && by !== out.x && !out.y.includes(by)) out.by = by; else delete out.by;
      }
      if (chart.err) {
        // A plotted column's error bars: both it and the column they come from move; either gone, they go.
        const err = Object.fromEntries(Object.entries(chart.err).map(([l, e]) => [moved(l), moved(e)])
          .filter(([l, e]) => l && e && out.y.includes(l)));
        if (Object.keys(err).length) out.err = err; else delete out.err;
      }
      return out;
    }).filter((chart) => chart.x && chart.y.length);
    if (!table.charts.length) delete table.charts;
  }

  /** Take a column out of a table, its cells with it; its charts follow the columns after it. */
  function removeColumn(table, c) {
    if (c < 0 || c >= table.columns.length) return false;
    table.columns.splice(c, 1);
    for (const row of table.rows) (row.cells || []).splice(c, 1);
    chartColumns(table, (k) => (k === c ? -1 : k > c ? k - 1 : k));
    return true;
  }

  const Sheet = { compute, evaluate, show, colName, colIndex, plain, moveColumn, moveInFormula, removeColumn, chartColumns, PENDING };
  if (typeof module !== 'undefined' && module.exports) module.exports = Sheet;
  else root.Sheet = Sheet;
}(typeof window !== 'undefined' ? window : globalThis));
