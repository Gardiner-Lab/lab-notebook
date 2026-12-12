"""
The arithmetic of active tables, as app/static/js/sheet.js does it in the page.

An export prints a table's numbers from the server, so they must come out as
the page shows them: the same formulas, the same waiting for cells still to be
filled in, and the same way of writing a number. See sheet.js for the rules;
tests/test_sheet.py holds the two to the same examples.
"""

import math
import re
from typing import Any, Callable, Dict, List, Optional

from app import content


class _Pending:
    def __repr__(self):
        return 'PENDING'


PENDING = _Pending()


class SheetError(Exception):
    pass


def col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def col_name(index: int) -> str:
    s, n = '', index + 1
    while n > 0:
        s = chr(65 + (n - 1) % 26) + s
        n = (n - 1) // 26
    return s


# One piece of a formula, as sheet.js reads it: whole rows (2:3), a number, "text", a function's name
# (followed by "(", and may have a dot, as STDEV.S), a cell, column or range (A1, B, A1:C3, A:C), or an
# operator. A $ (an absolute reference, as Excel writes them) makes no difference.
_TOKEN = re.compile(r'(\$?\d+:\$?\d+)|(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)|"((?:[^"]|"")*)"'
                    r'|([A-Za-z][A-Za-z0-9]*(?:\.[A-Za-z0-9]+)+|[A-Za-z][A-Za-z0-9]*(?=\s*\())'
                    r'|(\$?)([A-Za-z]+)(\$?)(\d+)?(?::(\$?)([A-Za-z]+)(\$?)(\d+)?)?'
                    r'|(<=|>=|<>|[-+*/^(),;<>=&%])')


def _tokenize(src: str) -> List[dict]:
    tokens, pos = [], 0
    while pos < len(src):
        if src[pos].isspace():
            pos += 1
            continue
        m = _TOKEN.match(src, pos)
        if not m:
            raise SheetError(f'cannot read "{src[pos:].strip()}"')
        pos = m.end()
        g = m.group
        if g(1) is not None:
            a, b = g(1).split(':')
            tokens.append({'t': 'rows', 'r1': int(a.replace('$', '')) - 1, 'r2': int(b.replace('$', '')) - 1,
                           'abs1': a[0] == '$', 'abs2': b[0] == '$'})
        elif g(2) is not None:
            tokens.append({'t': 'num', 'v': float(g(2))})
        elif g(3) is not None:
            tokens.append({'t': 'str', 'v': g(3).replace('""', '"')})
        elif g(4) is not None:
            tokens.append({'t': 'fn', 'v': g(4).upper()})
        elif g(6) is not None:
            if g(10) is not None:
                if (g(8) is None) != (g(12) is None):
                    raise SheetError(f'{g(0)}: give both ends a row number, or neither')
                if g(8) is None:
                    tokens.append({'t': 'cols', 'c1': col_index(g(6)), 'c2': col_index(g(10))})
                else:
                    tokens.append({'t': 'range', 'c1': col_index(g(6)), 'r1': int(g(8)) - 1,
                                   'c2': col_index(g(10)), 'r2': int(g(12)) - 1,
                                   'abs1': g(7) == '$', 'abs2': g(11) == '$'})
            elif g(8) is not None:
                tokens.append({'t': 'ref', 'c': col_index(g(6)), 'r': int(g(8)) - 1, 'abs1': g(7) == '$'})
            else:
                tokens.append({'t': 'name', 'v': g(6).upper()})
        else:
            tokens.append({'t': 'op', 'v': ',' if g(13) == ';' else g(13)})
    return tokens


class _Range(list):
    """The cells of a range; `here` the one in the row being worked out, for a range of one column."""
    here: Any = None
    has_here = False


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _scalar(v):
    """One value where one is wanted: a range of one column is its cell in this row, as in Excel."""
    if not isinstance(v, list):
        return v
    if getattr(v, 'has_here', False):
        return v.here
    raise SheetError('a range needs a function, e.g. SUM')


def _truthy(v: Any) -> bool:
    """True as IF reads a condition: not 0, not empty."""
    if v is None or v == '' or (isinstance(v, (int, float)) and not isinstance(v, bool) and (v == 0 or math.isnan(v))):
        return False
    return True


def _arith(a, b, f):
    a, b = _scalar(a), _scalar(b)
    if a is PENDING or b is PENDING or a is None or b is None:
        return PENDING
    if not _is_num(a) or not _is_num(b):
        raise SheetError('not a number')
    return f(a, b)


def _compare(a, b, op):
    """Compared as Excel compares: numbers as numbers, text without regard to case, a number before text."""
    a, b = _scalar(a), _scalar(b)
    if a is PENDING or b is PENDING:
        return PENDING
    if a is None:
        a = '' if isinstance(b, str) else 0.0
    if b is None:
        b = '' if isinstance(a, str) else 0.0
    if _is_num(a) and _is_num(b):
        d = 0 if a == b else (-1 if a < b else 1)
    elif isinstance(a, str) and isinstance(b, str):
        x, y = a.lower(), b.lower()
        d = 0 if x == y else (-1 if x < y else 1)
    else:
        d = -1 if _is_num(a) else 1
    ok = {'<': d < 0, '>': d > 0, '<=': d <= 0, '>=': d >= 0, '=': d == 0, '<>': d != 0}[op]
    return 1.0 if ok else 0.0


def _pow(a: float, b: float) -> float:
    """a ** b as JavaScript has it: Infinity rather than an error, NaN rather than a complex number."""
    try:
        v = float(a) ** b
    except (ZeroDivisionError, OverflowError):
        return math.inf
    return math.nan if isinstance(v, complex) else v


def _flat(args):
    out = []
    for a in args:
        if isinstance(a, list):
            out.extend(_flat(a))
        else:
            out.append(a)
    return out


def _numbers(args):
    xs = []
    for v in _flat(args):
        if v is PENDING:
            return None
        if _is_num(v):
            xs.append(v)
    return xs


def _over(f, none=PENDING):
    def run(args):
        xs = _numbers(args)
        if xs is None:
            return PENDING
        return f(xs) if xs else none
    return run


def _total(xs):
    s = 0.0
    for x in xs:
        s += x
    return s


def _spread(xs, sample):
    n = len(xs) - (1 if sample else 0)
    if n <= 0:
        raise SheetError('#DIV/0')
    mean = _total(xs) / len(xs)
    return _total([(x - mean) ** 2 for x in xs]) / n


def _median(xs):
    s = sorted(xs)
    mid = len(s) // 2
    return float(s[mid]) if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def _num(v):
    v = _scalar(v)
    if v is PENDING or v is None:
        return PENDING
    if not _is_num(v):
        raise SheetError('not a number')
    return v


def _math(f):
    def run(args):
        xs = [_num(a) for a in args]
        return PENDING if any(x is PENDING for x in xs) else f(*xs)
    return run


def _excel_round(x, digits=0.0, how='near'):
    """As Excel rounds: halves away from zero; 'up' away from zero, 'down' towards it. 1.005 to 1.01."""
    k = 10.0 ** math.trunc(digits)
    y = float(f'{abs(x) * k:.15g}')
    r = math.ceil(y) if how == 'up' else (math.floor(y) if how == 'down' else math.floor(y + 0.5))
    return r / k if x >= 0 else -r / k


def _exp(x):
    try:
        return math.exp(x)
    except OverflowError:
        return math.inf


def _positive(x):
    if x <= 0:
        raise SheetError('#NUM')
    return x


def _mod(a, b):
    if b == 0:
        raise SheetError('#DIV/0')
    return a - b * math.floor(a / b)


def _sqrt(x):
    if x < 0:
        raise SheetError('#NUM')
    return math.sqrt(x)


def _criterion(given):
    """A test as COUNTIF and SUMIF take one: 5, ">5", "<>0", "x", "pos*" (* and ? stand for any letters)."""
    op, want = '=', given
    if isinstance(given, str):
        m = re.match(r'^(<=|>=|<>|<|>|=)?(.*)$', given, re.S)
        op = m.group(1) or '='
        want = _literal(m.group(2))
        if want is None:
            want = ''
    if isinstance(want, str) and op in ('=', '<>') and re.search(r'[*?]', want):
        pattern = re.compile('^' + ''.join('.*' if ch == '*' else '.' if ch == '?' else re.escape(ch) for ch in want) + '$',
                             re.I | re.S)
        return lambda v: (isinstance(v, str) and bool(pattern.match(v))) == (op == '=')

    def test(v):
        if v is PENDING or v is None:
            v = ''
        if _is_num(want) and not _is_num(v):
            return op == '<>'
        if isinstance(want, str) and not isinstance(v, str):
            return op == '<>'
        return _compare(v, want, op) == 1.0
    return test


def _ifs(args, average):
    where = _flat([args[0]])
    test = _criterion(_scalar(args[1]))
    source = _flat([args[2]]) if len(args) > 2 else where
    xs = []
    for k, v in enumerate(where):
        if not test(v):
            continue
        s = source[k] if k < len(source) else None
        if s is PENDING:
            return PENDING
        if _is_num(s):
            xs.append(s)
    if not average:
        return _total(xs)
    if not xs:
        raise SheetError('#DIV/0')
    return _total(xs) / len(xs)


def _sumproduct(args):
    arrays = [_flat([a]) for a in args]
    n = len(arrays[0]) if arrays else 0
    if any(len(a) != n for a in arrays):
        raise SheetError('#VALUE: the ranges are not the same size')
    s = 0.0
    for k in range(n):
        p = 1.0
        for a in arrays:
            if a[k] is PENDING:
                return PENDING
            p *= a[k] if _is_num(a[k]) else 0.0
        s += p
    return s


def _logic(pick):
    def run(args):
        vs = _flat(args)
        if any(v is PENDING for v in vs):
            return PENDING
        xs = [v for v in vs if v is not None]
        if not xs:
            raise SheetError('#VALUE')
        return 1.0 if pick(_truthy(x) for x in xs) else 0.0
    return run


def _not(args):
    v = _scalar(args[0]) if args else None
    return PENDING if v is PENDING else (0.0 if _truthy(v) else 1.0)


def _as_text(v):
    if v is None:
        return ''
    return show(v) if _is_num(v) else str(v)


def _concat(args):
    vs = _flat(args)
    if any(v is PENDING for v in vs):
        return PENDING
    return ''.join(_as_text(v) for v in vs)


def _blank(v):
    return v is None or v == '' or v is PENDING


def _fit(known_y, known_x):
    """The straight line through (x, y) pairs, as Excel's SLOPE, INTERCEPT, RSQ and FORECAST fit it.

    Pairs are taken position by position; a pair with text or a blank in it is left out, as in Excel,
    and one still to be filled in makes the whole fit wait. Returns (slope, intercept, sxx, sxy, syy).
    """
    ys, xs = _flat([known_y]), _flat([known_x])
    if len(ys) != len(xs):
        raise SheetError('#N/A: the ranges are not the same size')
    pts = []
    for y, x in zip(ys, xs):
        if y is PENDING or x is PENDING:
            return PENDING
        if _is_num(y) and _is_num(x):
            pts.append((x, y))
    if len(pts) < 2:
        raise SheetError('#DIV/0')
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    sxy = sum((x - mx) * (y - my) for x, y in pts)
    syy = sum((y - my) ** 2 for _, y in pts)
    if sxx == 0:
        raise SheetError('#DIV/0')
    slope = sxy / sxx
    return slope, my - slope * mx, sxx, sxy, syy


def _regression(what):
    def run(args):
        if what == 'forecast':
            if len(args) != 3:
                raise SheetError('#VALUE: FORECAST takes x, the known y values and the known x values')
            x = _num(args[0])
            line = _fit(args[1], args[2])
            if x is PENDING or line is PENDING:
                return PENDING
            return line[1] + line[0] * x
        if len(args) != 2:
            raise SheetError('#VALUE: it takes the known y values, then the known x values')
        line = _fit(args[0], args[1])
        if line is PENDING:
            return PENDING
        slope, intercept, sxx, sxy, syy = line
        if what == 'slope':
            return slope
        if what == 'intercept':
            return intercept
        if syy == 0:
            raise SheetError('#DIV/0')
        return sxy * sxy / (sxx * syy)
    return run


FUNCTIONS: Dict[str, Callable] = {
    'SUM': _over(_total, 0.0),
    'PRODUCT': _over(lambda xs: math.prod(xs) * 1.0, 0.0),
    'MIN': _over(min), 'MAX': _over(max),
    'AVERAGE': _over(lambda xs: _total(xs) / len(xs)),
    'MEDIAN': _over(_median),
    'COUNT': _over(lambda xs: float(len(xs)), 0.0),
    'COUNTA': lambda args: float(sum(1 for v in _flat(args) if not _blank(v))),
    'COUNTBLANK': lambda args: float(sum(1 for v in _flat(args) if _blank(v))),
    'STDEV.S': _over(lambda xs: math.sqrt(_spread(xs, True))),
    'STDEV.P': _over(lambda xs: math.sqrt(_spread(xs, False))),
    'VAR.S': _over(lambda xs: _spread(xs, True)),
    'VAR.P': _over(lambda xs: _spread(xs, False)),
    'SUMPRODUCT': _sumproduct,
    'COUNTIF': lambda args: float(sum(1 for v in _flat([args[0]]) if _criterion(_scalar(args[1]))(v))),
    'SUMIF': lambda args: _ifs(args, False),
    'AVERAGEIF': lambda args: _ifs(args, True),
    'ROUND': _math(lambda x, d=0.0: _excel_round(x, d)),
    'ROUNDUP': _math(lambda x, d=0.0: _excel_round(x, d, 'up')),
    'ROUNDDOWN': _math(lambda x, d=0.0: _excel_round(x, d, 'down')),
    'TRUNC': _math(lambda x, d=0.0: _excel_round(x, d, 'down')),
    'INT': _math(lambda x: float(math.floor(x))),
    'MOD': _math(_mod),
    'ABS': _math(abs),
    'SQRT': _math(_sqrt),
    'POWER': _math(_pow),
    'EXP': _math(_exp),
    'LN': _math(lambda x: math.log(_positive(x))),
    'LOG': _math(lambda x, base=10.0: math.log(_positive(x)) / math.log(_positive(base))),
    'LOG10': _math(lambda x: math.log10(_positive(x))),
    'PI': lambda args: math.pi,
    'SLOPE': _regression('slope'),
    'INTERCEPT': _regression('intercept'),
    'RSQ': _regression('rsq'),
    'FORECAST': _regression('forecast'),
    'FORECAST.LINEAR': _regression('forecast'),
    'AND': _logic(all), 'OR': _logic(any), 'NOT': _not,
    'TRUE': lambda args: 1.0, 'FALSE': lambda args: 0.0,
    'CONCAT': _concat,
}
ALIASES = {'AVG': 'AVERAGE', 'STDEV': 'STDEV.S', 'STDEVP': 'STDEV.P', 'VAR': 'VAR.S', 'VARP': 'VAR.P',
           'CONCATENATE': 'CONCAT'}


def evaluate(src: str, get: Callable[[int, int], Any], row: Optional[int] = None, scale: float = 1.0,
             rows: Optional[int] = None, cols: Optional[int] = None, shift: int = 0):
    """One formula (without its "="), as sheet.js evaluate works it out."""
    tokens = _tokenize(src)
    i = 0

    def peek():
        return tokens[i] if i < len(tokens) else None

    def take(v):
        nonlocal i
        if i < len(tokens) and tokens[i]['t'] == 'op' and tokens[i]['v'] == v:
            i += 1
            return True
        return False

    def close():
        if not take(')'):
            raise SheetError('missing )')

    def skip():
        """Step over one argument without working it out: the branch of an IF not taken."""
        nonlocal i
        depth = 0
        while i < len(tokens):
            v = tokens[i]['v'] if tokens[i]['t'] == 'op' else None
            if depth == 0 and v in (',', ')'):
                return
            if v == '(':
                depth += 1
            if v == ')':
                depth -= 1
            i += 1

    def block(r1, r2, c1, c2):
        out = _Range(get(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))
        if c1 == c2 and row is not None and r1 <= row <= r2:
            out.here, out.has_here = out[row - r1], True
        return out

    def at(r, absolute):
        """A column's formula moves down with each row, as Excel fills down; $ keeps a row where it is."""
        return r if absolute else r + shift

    def size(n):
        if n is None:
            raise SheetError('a whole column or row needs a table')
        return n

    def call_if():
        c = _scalar(expression())
        if not take(','):
            raise SheetError('IF needs a value for when it is true')
        if c is PENDING:
            skip()
            if take(','):
                skip()
            close()
            return PENDING
        yes = _truthy(c)
        v = ''
        if yes:
            v = expression()
        else:
            skip()
        if take(','):
            if yes:
                skip()
            else:
                v = expression()
        close()
        return v

    def call_iferror():
        nonlocal i
        at, failed, v = i, False, None
        try:
            v = _scalar(expression())
        except (SheetError, OverflowError, ZeroDivisionError, TypeError, ValueError):
            failed = True
            i = at
            skip()
        if not take(','):
            raise SheetError('IFERROR needs a value for an error')
        if failed:
            v = expression()
        else:
            skip()
        close()
        return v

    def primary():
        nonlocal i
        if i >= len(tokens):
            raise SheetError('formula ends too soon')
        tok = tokens[i]
        i += 1
        t = tok['t']
        if t in ('num', 'str'):
            return tok['v']
        if t == 'ref':
            return get(at(tok['r'], tok['abs1']), tok['c'])
        if t == 'range':
            r1, r2 = at(tok['r1'], tok['abs1']), at(tok['r2'], tok['abs2'])
            return block(min(r1, r2), max(r1, r2), min(tok['c1'], tok['c2']), max(tok['c1'], tok['c2']))
        if t == 'cols':
            return block(0, size(rows) - 1, min(tok['c1'], tok['c2']), max(tok['c1'], tok['c2']))
        if t == 'rows':
            r1, r2 = at(tok['r1'], tok['abs1']), at(tok['r2'], tok['abs2'])
            return block(min(r1, r2), max(r1, r2), 0, size(cols) - 1)
        if t == 'fn':
            if not take('('):
                raise SheetError(f"{tok['v']} needs (")
            name = ALIASES.get(tok['v'], tok['v'])
            if name == 'IF':
                return call_if()
            if name == 'IFERROR':
                return call_iferror()
            fn = FUNCTIONS.get(name)
            if fn is None:
                raise SheetError(f"no function {tok['v']}")
            args = []
            if not take(')'):
                while True:
                    args.append(expression())
                    if not take(','):
                        break
                close()
            return fn(args)
        if t == 'name':
            if tok['v'] == 'N':
                return scale
            if tok['v'] == 'TRUE':
                return 1.0
            if tok['v'] == 'FALSE':
                return 0.0
            if row is None:
                raise SheetError(f"{tok['v']} needs a row number")
            return get(row, col_index(tok['v']))
        if t == 'op' and tok['v'] == '(':
            v = expression()
            close()
            return v
        raise SheetError(f"unexpected {tok.get('v', 'text')}")

    def unary():
        if take('-'):
            return _arith(0.0, unary(), lambda a, b: a - b)
        if take('+'):
            return unary()
        v = primary()
        while take('%'):
            v = _arith(v, 100.0, lambda a, b: a / b)
        return v

    def power():
        v = unary()
        while take('^'):
            v = _arith(v, unary(), _pow)
        return v

    def is_op(*ops):
        tok = peek()
        return tok is not None and tok['t'] == 'op' and tok['v'] in ops

    def term():
        nonlocal i
        v = power()
        while is_op('*', '/'):
            op = tokens[i]['v']
            i += 1
            r = power()

            def f(a, b, op=op):
                if op == '/' and b == 0:
                    raise SheetError('#DIV/0')
                return a * b if op == '*' else a / b
            v = _arith(v, r, f)
        return v

    def total():
        nonlocal i
        v = term()
        while is_op('+', '-'):
            op = tokens[i]['v']
            i += 1
            r = term()
            v = _arith(v, r, lambda a, b, op=op: a + b if op == '+' else a - b)
        return v

    def joined():
        v = total()
        while take('&'):
            a, b = _scalar(v), _scalar(total())
            v = PENDING if a is PENDING or b is PENDING else _as_text(a) + _as_text(b)
        return v

    def expression():
        nonlocal i
        v = joined()
        while is_op('<', '>', '<=', '>=', '=', '<>'):
            op = tokens[i]['v']
            i += 1
            v = _compare(v, joined(), op)
        return v

    value = expression()
    if i < len(tokens):
        raise SheetError(f"unexpected {tokens[i].get('v', 'text')}")
    return value


_NUMBERLIKE = re.compile(r'^[-+]?(\d|\.\d)')


def _literal(raw: Any):
    s = str('' if raw is None else raw).strip()
    if s == '':
        return None
    candidate = s.replace(',', '.', 1)
    if _NUMBERLIKE.match(s) and '_' not in candidate:
        try:
            n = float(candidate)
            if math.isfinite(n):
                return n
        except ValueError:
            pass
    return s


def compute(table: dict) -> List[List[dict]]:
    """Every cell of a table: {value, display, error?, formula?}, as the page works it out."""
    columns = table.get('columns') or []
    rows = table.get('rows') or []
    sc = table.get('scale')
    scale = _number(sc.get('value'), 0.0) if sc else 1.0
    base = (_number(sc.get('base'), 1.0) or 1.0) if sc else 1.0
    factor = scale / base
    memo: Dict[tuple, dict] = {}
    busy = set()
    numeric = {'number', 'scaled', 'fill'}

    def cells(r):
        return (rows[r] or {}).get('cells') or []

    def raw_at(r, c):
        """A cell's value. A cell may carry formatting, which is not part of the
        value: "<b>5</b>" is the number 5, and a formula stays one however it looks."""
        cs = cells(r)
        raw = cs[c] if c < len(cs) else None
        return content.strip_tags(raw) if isinstance(raw, str) else raw

    row_used = [any((col or {}).get('kind') != 'check' and str('' if raw_at(r, c) is None else raw_at(r, c)).strip() != ''
                    for c, col in enumerate(columns)) for r in range(len(rows))]

    def cell_formula(r, c):
        col = columns[c] or {}
        raw = raw_at(r, c)
        # A cell's own formula stays as written; its column's moves down with each row (see sheet.js).
        if isinstance(raw, str) and raw.strip().startswith('='):
            return raw.strip()[1:], 0
        if raw in ('', None) and col.get('kind') == 'formula' and col.get('formula'):
            return re.sub(r'^=', '', str(col['formula']).strip()), r
        return None

    def get(r, c):
        if r < 0 or c < 0 or r >= len(rows) or c >= len(columns):
            raise SheetError('#REF')
        key = (r, c)
        if key in memo:
            m = memo[key]
            if m.get('error'):
                raise SheetError(m['error'])
            return m['value']
        if key in busy:
            raise SheetError('#CYCLE')
        busy.add(key)
        try:
            col = columns[c] or {}
            raw = raw_at(r, c)
            formula = cell_formula(r, c)
            if col.get('kind') == 'check':
                result = {'value': 1.0 if raw else 0.0}
            elif formula is not None:
                v = _scalar(evaluate(formula[0], get, row=r, scale=scale, rows=len(rows), cols=len(columns), shift=formula[1]))
                if col.get('kind') == 'scaled' and _is_num(v):
                    v *= factor
                result = {'value': v, 'formula': True}
            else:
                v = _literal(raw)
                if col.get('kind') == 'scaled' and _is_num(v):
                    v *= factor
                if v is None and col.get('kind') in numeric and row_used[r]:
                    v = PENDING
                result = {'value': v}
        except SheetError as err:
            result = {'value': None, 'error': str(err)}
        except (OverflowError, ZeroDivisionError, TypeError, ValueError) as err:
            result = {'value': None, 'error': str(err)}
        busy.discard(key)
        memo[key] = result
        if result.get('error'):
            raise SheetError(result['error'])
        return result['value']

    out = []
    for r in range(len(rows)):
        line = []
        for c in range(len(columns)):
            try:
                get(r, c)
            except SheetError:
                pass
            m = memo.get((r, c), {'value': None})
            display = '#' + m['error'].lstrip('#') if m.get('error') else show(m['value'])
            line.append({**m, 'display': display})
        out.append(line)
    return out


def _number(value: Any, default: float) -> float:
    try:
        n = float(value)
        return n if math.isfinite(n) else default
    except (TypeError, ValueError):
        return default


def js_number(value: float) -> str:
    """A number written as JavaScript's String(number) writes it."""
    if value == 0:
        return '0'
    if not math.isfinite(value):
        return 'NaN' if math.isnan(value) else ('Infinity' if value > 0 else '-Infinity')
    sign = '-' if value < 0 else ''
    digits, exp = _shortest(abs(value))     # value = 0.digits × 10^exp
    k = len(digits)
    if k <= exp <= 21:
        body = digits + '0' * (exp - k)
    elif 0 < exp <= 21:
        body = digits[:exp] + '.' + digits[exp:]
    elif -6 < exp <= 0:
        body = '0.' + '0' * (-exp) + digits
    else:
        e = exp - 1
        body = digits[0] + ('.' + digits[1:] if k > 1 else '') + 'e' + ('+' if e >= 0 else '-') + str(abs(e))
    return sign + body


def _shortest(x: float):
    """The shortest digits that read back as x, and where the decimal point goes."""
    mantissa, _, exponent = f'{x!r}'.partition('e') if 'e' in repr(x) else (repr(x), '', '0')
    whole, _, frac = mantissa.partition('.')
    digits = (whole + frac).lstrip('0')
    lead = len(whole) - (len(whole + frac) - len((whole + frac).lstrip('0')))
    exp = int(exponent) + lead
    digits = digits.rstrip('0') or '0'
    return digits, exp


def show(value: Any) -> str:
    """A number as people write it, as sheet.js shows it."""
    if value is None or value is PENDING:
        return ''
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return str(value)
    if not math.isfinite(value):
        return '#NUM'
    a = abs(value)
    if a != 0 and a < 0.1:
        return js_number(float(f'{value:.2g}'))
    return js_number(math.floor(value * 100 + 0.5) / 100)
