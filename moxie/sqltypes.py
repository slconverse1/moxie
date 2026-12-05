"""Column types for `sql(conn):` statements (SQL plan step 2).

Works on the same tokens as sqlcheck. For one statement it gives:
  - problems: type errors, such as a `?` compared with a column of another type;
  - shape: for a SELECT in the typed subset, the row's columns as (name, type, nullable) in order, or None when the
    select list uses something this module does not type. Name errors are reported by sqlcheck, not here.

The typed subset is the one the spec names: SELECT with WHERE, JOIN ... ON, GROUP BY, COUNT/SUM/MIN/MAX, ORDER BY,
LIMIT, OFFSET, and INSERT, UPDATE, DELETE. Inside those, every condition and value is typed: literals, `?` (its moxie
type), columns (their schema type), NULL, + - * / %, ||, the functions in FUNCTIONS, AND, OR, NOT, comparisons, IS NULL,
LIKE, IN, and BETWEEN. A construct this module does not cover gives no problem; it is never guessed at.

A `?` takes its type from the moxie expression at that interpolation; `param_types` gives those in order, and a
None entry means the type is unknown, so nothing is checked for it.
"""
from .sqlcheck import tokens, KEYWORDS

COMPARE = {"=", "<>", "!=", "<", "<=", ">", ">="}
AGGREGATES = {"count", "sum", "min", "max", "avg"}
NUMERIC = {"Int", "Float"}
FUNCTIONS = {"lower", "upper", "trim", "length", "abs", "round", "coalesce"}
# words that end a WHERE or ON condition
CLAUSE_END = {"where", "join", "inner", "left", "outer", "cross", "group", "having", "order", "limit", "offset", "on", "set",
              "values", "returning"}


def _base(t):
    """The type under an Option, and whether it is one. Accepts the checker's ("app", "Option", (T,)) and "Option[T]"."""
    if isinstance(t, tuple) and len(t) == 3 and t[0] == "app" and t[1] == "Option" and t[2]:
        return t[2][0], True
    if isinstance(t, str) and t.startswith("Option[") and t.endswith("]"):
        return t[len("Option["):-1], True
    return t, False


def row_type(shape):
    """The checker's type of a row: a labelled tuple, its nullable columns as Option fields."""
    items = tuple(("app", "Option", (t,)) if nullable else t for _, t, nullable in shape)
    return ("tup", items, tuple(name for name, _, _ in shape))


def statement_kind(sql):
    """'rows' for a statement that returns a stream of rows, 'count' for one that returns the rows changed."""
    toks = tokens(sql)
    head = toks[0][1].lower() if toks and toks[0][0] == "id" else ""
    return "rows" if head in ("select", "with", "values") else "count"


def block_type(sql, shape):
    """The type of an `sql(conn):` block: Result[Stream[row], Error] for rows, Result[Int, Error] for a count."""
    if statement_kind(sql) == "count":
        return ("app", "Result", ("Int", ("named", "Error")))
    row = row_type(shape) if shape is not None else None
    return ("app", "Result", (("app", "Stream", (row,)), ("named", "Error")))


def compatible(col, param):
    """Can a value of moxie type `param` be compared with a column of type `col`?"""
    c, _ = _base(col)
    p, _ = _base(param)
    if p is None or c is None:
        return True
    if c == p:
        return True
    return c in NUMERIC and p in NUMERIC


def _table_refs(toks):
    """(used, aliases): the tables in FROM/JOIN/INTO/UPDATE order, and alias -> table."""
    used, aliases = [], {}
    i = 0
    while i < len(toks):
        k, v = toks[i]
        if k == "id" and v.lower() in ("from", "join", "into", "update") and i + 1 < len(toks) and toks[i + 1][0] == "id":
            name = toks[i + 1][1]
            used.append(name)
            alias = name
            j = i + 2
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() == "as" and j + 1 < len(toks):
                j += 1
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() not in KEYWORDS:
                alias = toks[j][1]
                j += 1
            aliases[alias] = name
            aliases.setdefault(name, name)
            i = j
            continue
        i += 1
    return used, aliases


def _resolve(toks, i, used, aliases, schema):
    """A column reference at token i: (table, column, end) or None. Qualified names are alias.column."""
    if i + 2 < len(toks) and toks[i + 1][1] == "." and toks[i][0] == "id" and toks[i + 2][0] == "id":
        table = aliases.get(toks[i][1])
        col = toks[i + 2][1]
        if table is None or col not in schema.get(table, {}):
            return None
        return table, col, i + 3
    if toks[i][0] != "id" or toks[i][1].lower() in KEYWORDS:
        return None
    col = toks[i][1]
    owners = [t for t in dict.fromkeys(used) if col in schema.get(t, {})]
    if len(owners) != 1:
        return None
    return owners[0], col, i + 1


def _operand(toks, s, e, ctx):
    """How a message names an operand: its column, the `?`, or the text of the value."""
    if e - s == 1 and toks[s][1] == "?":
        return "the `?`"
    if e > s:
        r = _resolve(toks, s, ctx["used"], ctx["aliases"], ctx["schema"])
        if r is not None and r[2] == e:
            return f"`{r[0]}.{r[1]}`"
    return f"the value `{' '.join(v for _, v in toks[s:e])}`"


class _Unknown(Exception):
    """A construct the typed subset does not cover. Raised inside the parser; the caller gives no problem for it."""


def _parse(toks, start, end, ctx, problems, want):
    """Type the tokens toks[start:end]. want='value' returns (type, nullable) of one arithmetic expression. want='condition'
    checks a boolean condition and returns None. Problems are added to `problems`. Raises _Unknown when the tokens use
    anything the typed subset does not cover."""
    pos = start
    schema = ctx["schema"]

    def word(at):
        return toks[at][1].lower() if at < end and toks[at][0] == "id" else None

    def primary():
        nonlocal pos
        if pos >= end:
            raise _Unknown
        k, v = toks[pos]
        if v == "(":
            pos += 1
            r = additive()
            if pos >= end or toks[pos][1] != ")":
                raise _Unknown
            pos += 1
            return r
        if k == "num":
            pos += 1
            return ("Float" if "." in v else "Int", False)
        if k == "str":
            pos += 1
            return ("String", False)
        if v == "?":
            idx = ctx["qmark_index"].get(pos)
            pos += 1
            pt = ctx["param_types"][idx] if idx is not None and idx < len(ctx["param_types"]) else None
            return _base(pt)
        w = word(pos)
        if w == "case":
            pos += 1
            return case_expr()
        if w in AGGREGATES and pos + 1 < end and toks[pos + 1][1] == "(":
            if not ctx.get("aggregates"):
                problems.append(f"{w.upper()} is not allowed in this condition: an aggregate belongs in HAVING or the select list")
            return aggregate(w)
        if w == "null":
            pos += 1
            return (None, True)
        if w in ("true", "false"):
            pos += 1
            return ("Bool", False)
        if w in FUNCTIONS and pos + 1 < end and toks[pos + 1][1] == "(":
            pos += 2
            args = []
            if pos < end and toks[pos][1] == ")":
                pos += 1
            else:
                while True:
                    args.append(additive())
                    if pos < end and toks[pos][1] == ",":
                        pos += 1
                        continue
                    if pos < end and toks[pos][1] == ")":
                        pos += 1
                        break
                    raise _Unknown
            return call(w, args)
        if k == "id":
            r = _resolve(toks, pos, ctx["used"], ctx["aliases"], schema)
            if r is None or r[2] > end:
                raise _Unknown
            pos = r[2]
            col = schema[r[0]][r[1]]
            return col.type, col.nullable or r[0] in ctx.get("nullable_tables", ())
        raise _Unknown

    def concat():
        nonlocal pos
        left = primary()
        while pos < end and toks[pos][1] == "||":
            pos += 1
            right = primary()
            left = ("String", left[1] or right[1])      # || always gives text; NULL on either side gives NULL
        return left

    def multiplicative():
        nonlocal pos
        left = concat()
        while pos < end and toks[pos][1] in ("*", "/", "%"):
            op = toks[pos][1]
            pos += 1
            left = combine(op, left, concat())
        return left

    def additive():
        nonlocal pos
        left = multiplicative()
        while pos < end and toks[pos][1] in ("+", "-"):
            op = toks[pos][1]
            pos += 1
            left = combine(op, left, multiplicative())
        return left

    def call(name, args):
        if name in ("lower", "upper", "trim", "length"):
            if len(args) != 1:
                problems.append(f"{name.upper()} takes one argument")
                return None, True
            t, n = args[0]
            if t is not None and t != "String":
                problems.append(f"{name.upper()} needs text, and its argument is {t}")
            return ("Int" if name == "length" else "String"), n
        if name == "abs":
            if len(args) != 1:
                problems.append("ABS takes one argument")
                return None, True
            t, n = args[0]
            if t is not None and t not in NUMERIC:
                problems.append(f"ABS needs a number, and its argument is {t}")
            return (t if t in NUMERIC else None), n
        if name == "round":
            if len(args) not in (1, 2):
                problems.append("ROUND takes one or two arguments")
                return None, True
            for t, _ in args:
                if t is not None and t not in NUMERIC:
                    problems.append(f"ROUND needs numbers, and one of its arguments is {t}")
            return "Float", any(n for _, n in args)
        # coalesce
        known = [t for t, _ in args if t is not None]
        rt = known[0] if known else None
        for t in known:
            if not compatible(rt, t):
                problems.append(f"COALESCE needs values of one type, and it has both {rt} and {t}")
                break
        return rt, all(n for _, n in args)

    def combine(op, left, right):
        (lt, ln), (rt, rn) = left, right
        for t in (lt, rt):
            if t is not None and t not in NUMERIC:
                problems.append(f"`{op}` needs numbers, and one of its operands is {t}")
                return None, ln or rn
        if lt is None or rt is None:
            return None, ln or rn
        return ("Float" if "Float" in (lt, rt) else "Int"), ln or rn

    def aggregate(fn):
        nonlocal pos
        pos += 2
        if fn == "count" and pos < end and toks[pos][1] == "*":
            pos += 1
            if pos >= end or toks[pos][1] != ")":
                raise _Unknown
            pos += 1
            return "Int", False
        t, _ = additive()
        if pos >= end or toks[pos][1] != ")":
            raise _Unknown
        pos += 1
        if fn == "count":
            return "Int", False
        if fn in ("sum", "avg") and t is not None and t not in NUMERIC:
            problems.append(f"{fn.upper()} needs a number, and its argument is {t}")
            return None, True
        if fn == "avg":
            return "Float", True
        return t, True                             # SUM, MIN and MAX are NULL on an empty group

    def case_expr():
        nonlocal pos
        subject = None
        if pos < end and word(pos) != "when":
            ss = pos
            subject = additive()
            subject_desc = _operand(toks, ss, pos, ctx)
        values = []
        while word(pos) == "when":
            pos += 1
            if subject is not None:
                rs = pos
                cond = additive()
                check_pair((subject_desc, subject[0]), (_operand(toks, rs, pos, ctx), cond[0]))
            else:
                boolean()
            if word(pos) != "then":
                raise _Unknown
            pos += 1
            values.append(additive())
        if not values:
            raise _Unknown
        has_else = False
        if word(pos) == "else":
            pos += 1
            values.append(additive())
            has_else = True
        if word(pos) != "end":
            raise _Unknown
        pos += 1
        known = [t for t, _ in values if t is not None]
        if known and all(t in NUMERIC for t in known):
            rt = "Float" if "Float" in known else "Int"
        else:
            rt = known[0] if known else None
            for t in known:
                if not compatible(rt, t):
                    problems.append(f"CASE results must have one type, and they have both {rt} and {t}")
                    break
        return rt, (not has_else) or any(n for _, n in values)

    def check_pair(a, b):
        (ad, at), (bd, bt) = a, b
        if at is not None and bt is not None and not compatible(at, bt):
            problems.append(f"{ad} is {at} but {bd} is {bt}; compare values of one type")

    def comparison():
        nonlocal pos
        ls = pos
        left = additive()
        lhs = (_operand(toks, ls, pos, ctx), left[0])
        if pos >= end:
            raise _Unknown
        if word(pos) == "is":
            pos += 1
            if word(pos) == "not":
                pos += 1
            if word(pos) != "null":
                raise _Unknown
            pos += 1
            return
        negated = word(pos) == "not"
        if negated:
            pos += 1
        if pos < end and toks[pos][1] in COMPARE:
            if negated:
                raise _Unknown
            pos += 1
            rs = pos
            right = additive()
            check_pair(lhs, (_operand(toks, rs, pos, ctx), right[0]))
            return
        w = word(pos)
        if w == "like":
            pos += 1
            rs = pos
            right = additive()
            if (left[0] is not None and left[0] != "String") or (right[0] is not None and right[0] != "String"):
                problems.append(f"LIKE needs text, but {lhs[0]} is {left[0]} and {_operand(toks, rs, pos, ctx)} is {right[0]}")
            return
        if w == "in":
            pos += 1
            if pos >= end or toks[pos][1] != "(":
                raise _Unknown
            pos += 1
            while True:
                rs = pos
                item = additive()
                check_pair(lhs, (_operand(toks, rs, pos, ctx), item[0]))
                if pos < end and toks[pos][1] == ",":
                    pos += 1
                    continue
                break
            if pos >= end or toks[pos][1] != ")":
                raise _Unknown
            pos += 1
            return
        if w == "between":
            pos += 1
            rs = pos
            lo = additive()
            check_pair(lhs, (_operand(toks, rs, pos, ctx), lo[0]))
            if word(pos) != "and":
                raise _Unknown
            pos += 1
            rs = pos
            hi = additive()
            check_pair(lhs, (_operand(toks, rs, pos, ctx), hi[0]))
            return
        raise _Unknown

    def bfactor():
        nonlocal pos
        if pos >= end:
            raise _Unknown
        if word(pos) == "not":
            pos += 1
            bfactor()
            return
        if toks[pos][1] == "(":
            save = pos
            try:
                pos += 1
                boolean()
                if pos >= end or toks[pos][1] != ")":
                    raise _Unknown
                pos += 1
                return
            except _Unknown:
                pos = save                       # a parenthesised value, such as (a + 1) > 2
        comparison()

    def bterm():
        nonlocal pos
        bfactor()
        while word(pos) == "and":
            pos += 1
            bfactor()

    def boolean():
        nonlocal pos
        bterm()
        while word(pos) == "or":
            pos += 1
            bterm()

    if want == "value":
        result = additive()
    else:
        boolean()
        result = None
    if pos != end:
        raise _Unknown
    return result


def _value_type(toks, start, end, ctx, problems):
    """(type, nullable) of a value, or (None, False) when the typed subset does not cover it. Problems are added only when
    the whole value is covered."""
    found = []
    try:
        t = _parse(toks, start, end, ctx, found, "value")
    except _Unknown:
        return None, False
    problems.extend(found)
    return t


def _condition_problems(toks, start, end, ctx, problems):
    found = []
    try:
        _parse(toks, start, end, ctx, found, "condition")
    except _Unknown:
        return
    problems.extend(found)


def _clause_spans(toks):
    """(start, end, is_having) of each WHERE, ON, and HAVING condition: from after the keyword to the next clause word."""
    spans = []
    for i, (k, v) in enumerate(toks):
        if k == "id" and v.lower() in ("where", "on", "having"):
            s = i + 1
            e = s
            while e < len(toks) and not (toks[e][0] == "id" and toks[e][1].lower() in CLAUSE_END):
                e += 1
            spans.append((s, e, v.lower() == "having"))
    return spans


def _nullable_tables(toks):
    """The tables joined with LEFT [OUTER] JOIN: their columns may be NULL in a row."""
    out = set()
    for i, (k, v) in enumerate(toks):
        if k == "id" and v.lower() == "join" and i >= 1 and i + 1 < len(toks) and toks[i + 1][0] == "id":
            prev = toks[i - 1][1].lower()
            if prev == "left" or (prev == "outer" and i >= 2 and toks[i - 2][1].lower() == "left"):
                out.add(toks[i + 1][1])
    return out


def _limit_checks(toks, ctx, problems):
    """LIMIT and OFFSET take a whole number: an Int literal or a `?` of type Int."""
    for i, (k, v) in enumerate(toks):
        if k != "id" or v.lower() not in ("limit", "offset") or i + 1 >= len(toks):
            continue
        tk = toks[i + 1]
        if tk[1] == "?":
            idx = ctx["qmark_index"].get(i + 1)
            pt = ctx["param_types"][idx] if idx is not None and idx < len(ctx["param_types"]) else None
            if pt is not None and _base(pt)[0] != "Int":
                problems.append(f"{v.upper()} needs an Int, and the `?` is {pt}")
        elif tk[0] == "num" and "." in tk[1]:
            problems.append(f"{v.upper()} needs a whole number, and {tk[1]} is a Float")
        elif tk[0] == "str":
            problems.append(f"{v.upper()} needs an Int, and the value is text")


def _close(toks, i):
    """The index of the `)` that closes the `(` at i (or the end of the tokens if it is never closed)."""
    depth = 0
    for j in range(i, len(toks)):
        if toks[j][1] == "(":
            depth += 1
        elif toks[j][1] == ")":
            depth -= 1
            if depth == 0:
                return j
    return len(toks)


def _column_value(toks, start, end, table, name, col, ctx, problems):
    """An expression assigned to a column: its type must fit the column, and it may be NULL only where the column is nullable."""
    t, may_be_null = _value_type(toks, start, end, ctx, problems)
    text = " ".join(v for _, v in toks[start:end])
    if t is not None and not compatible(col.type, t):
        problems.append(f"the value `{text}` is {t} but `{table}.{name}` is {col.type}; assign a value of the column's type")
    if may_be_null and not col.nullable and not col.primary:
        problems.append(f"`{table}.{name}` is NOT NULL, but the value `{text}` may be NULL")


def _select_items(toks):
    """The tokens of each select item between SELECT and FROM, split at top-level commas."""
    try:
        start = next(i for i, (k, v) in enumerate(toks) if k == "id" and v.lower() == "select") + 1
        end = next(i for i in range(start, len(toks)) if toks[i][0] == "id" and toks[i][1].lower() == "from")
    except StopIteration:
        return None
    items, cur, depth = [], [], 0
    for t in toks[start:end]:
        if t[1] == "(":
            depth += 1
        elif t[1] == ")":
            depth -= 1
        if t[1] == "," and depth == 0:
            items.append(cur)
            cur = []
        else:
            cur.append(t)
    items.append(cur)
    if items and items[0] and items[0][0][1].lower() == "distinct":
        items[0] = items[0][1:]
    return items


def _shape(toks, ctx):
    """The row's columns (name, type, nullable), with the problems found in the select list: (shape or None, problems).
    None when the select list is not in the typed subset."""
    used, aliases, schema = ctx["used"], ctx["aliases"], ctx["schema"]
    items = _select_items(toks)
    if items is None:
        return None
    shape, problems = [], []
    for item in items:
        alias = None
        if len(item) >= 3 and item[-2][1].lower() == "as" and item[-1][0] == "id":
            alias = item[-1][1]
            item = item[:-2]
        elif len(item) >= 2 and item[-1][0] == "id" and item[-2][0] == "id" and item[-1][1].lower() not in KEYWORDS:
            alias = item[-1][1]
            item = item[:-1]
        if len(item) == 1 and item[0][1] == "*":
            for t in dict.fromkeys(used):
                for c, col in schema.get(t, {}).items():
                    shape.append((c, col.type, col.nullable or t in ctx.get("nullable_tables", ())))
            continue
        if len(item) >= 3 and item[0][1].lower() in AGGREGATES and item[1][1] == "(" and item[-1][1] == ")":
            fn = item[0][1].lower()
            arg = item[2:-1]
            if fn == "count" and len(arg) == 1 and arg[0][1] == "*":
                shape.append((alias or fn, "Int", False))
                continue
            if not arg:
                return None
            t, _ = _value_type(arg, 0, len(arg), ctx, problems)
            if fn == "count":
                shape.append((alias or fn, "Int", False))
                continue
            if fn == "avg":
                if t is not None and t not in NUMERIC:
                    problems.append(f"AVG needs a number, and its argument is {t}")
                    return None, problems
                shape.append((alias or fn, "Float", True))
                continue
            if t is None:
                return None
            if fn == "sum" and t not in NUMERIC:
                problems.append(f"SUM needs a number, and its argument is {t}")
                return None, problems
            shape.append((alias or fn, t, True))
            continue
        r = _resolve(item, 0, used, aliases, schema) if item else None
        if r is not None and r[2] == len(item):
            col = schema[r[0]][r[1]]
            shape.append((alias or r[1], col.type, col.nullable or r[0] in ctx.get("nullable_tables", ())))
            continue
        if alias is None or not item:
            return None
        t, n = _value_type(item, 0, len(item), ctx, problems)
        if t is None:
            return None
        shape.append((alias, t, n))
    names = [n for n, _, _ in shape]
    for n in sorted(set(names)):
        if names.count(n) > 1:
            problems.append(f"two columns of the result are both named `{n}`: give one an AS alias")
    return (shape if not problems else None), problems


def _insert_checks(toks, schema, param_types, qmark_index, problems):
    """`INSERT INTO t (c, ...) VALUES (v, ...)`: each value fits its column, a NULL goes only to a nullable column, and every
    NOT NULL column with no DEFAULT is given a value. Without a column list, the values are the table's columns in order."""
    words = [v.lower() if k == "id" else v for k, v in toks]
    if "into" not in words or words.index("into") + 1 >= len(toks):
        return
    into = words.index("into")
    table = toks[into + 1][1]
    if table not in schema:
        return
    cols_def = schema[table]
    ctx = {"used": [table], "aliases": {table: table}, "schema": schema, "param_types": param_types, "qmark_index": qmark_index}
    i = into + 2
    names = None
    if i < len(toks) and toks[i][1] == "(":
        close = _close(toks, i)
        names = [v for _, v in toks[i + 1:close] if v != ","]
        i = close + 1
    if "values" not in words[i:]:
        return
    vals_at = words.index("values", i)
    if vals_at + 1 >= len(toks) or toks[vals_at + 1][1] != "(":
        return
    close = _close(toks, vals_at + 1)
    values, cur, depth = [], [], 0
    for idx in range(vals_at + 2, close):
        v = toks[idx][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        if v == "," and depth == 0:
            values.append(cur)
            cur = []
        else:
            cur.append(idx)
    if cur:
        values.append(cur)
    if names is None:
        names = list(cols_def)
    if len(names) != len(values):
        problems.append(f"the INSERT gives {len(values)} value{'s' if len(values) != 1 else ''} for {len(names)} column"
                        f"{'s' if len(names) != 1 else ''}")
        return
    for name, idxs in zip(names, values):
        col = cols_def.get(name)
        if col is None:
            continue                              # sqlcheck reports an unknown column
        if len(idxs) == 1 and toks[idxs[0]][1] == "?":
            pidx = qmark_index.get(idxs[0])
            pt = param_types[pidx] if pidx is not None and pidx < len(param_types) else None
            if not compatible(col.type, pt):
                problems.append(f"the `?` is {pt} but `{table}.{name}` is {col.type}; insert a value of the column's type")
        elif len(idxs) == 1 and words[idxs[0]] == "null":
            if not col.nullable and not col.primary:
                problems.append(f"NULL is given for `{table}.{name}`, which is NOT NULL")
        else:
            _column_value(toks, idxs[0], idxs[-1] + 1, table, name, col, ctx, problems)
    given = set(names)
    for name, col in cols_def.items():
        if col.required and name not in given:
            problems.append(f"`{table}.{name}` is NOT NULL with no DEFAULT, so the INSERT must give it a value")


def _update_checks(toks, schema, problems, param_types=(), qmark_index=None):
    """`UPDATE t SET c = value`: each value fits its column, and NULL goes only to a nullable column or a primary key."""
    words = [v.lower() if k == "id" else v for k, v in toks]
    if "update" not in words or "set" not in words or words.index("update") + 1 >= len(toks):
        return
    table = toks[words.index("update") + 1][1]
    if table not in schema:
        return
    start = words.index("set") + 1
    end = words.index("where", start) if "where" in words[start:] else len(toks)
    parts, cur, depth = [], [], 0
    for idx in range(start, end):
        v = toks[idx][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        if v == "," and depth == 0:
            parts.append(cur)
            cur = []
        else:
            cur.append(idx)
    if cur:
        parts.append(cur)
    qmark_index = qmark_index or {}
    ctx = {"used": [table], "aliases": {table: table}, "schema": schema, "param_types": list(param_types),
           "qmark_index": qmark_index}
    for a in parts:
        if len(a) < 3 or toks[a[0]][0] != "id" or toks[a[1]][1] != "=":
            continue
        name = toks[a[0]][1]
        col = schema[table].get(name)
        if col is None:
            continue
        if len(a) == 3 and words[a[2]] == "null":
            if not col.nullable and not col.primary:
                problems.append(f"NULL is given for `{table}.{name}`, which is NOT NULL")
        elif len(a) == 3 and toks[a[2]][1] == "?":
            pidx = qmark_index.get(a[2])
            pt = ctx["param_types"][pidx] if pidx is not None and pidx < len(ctx["param_types"]) else None
            if not compatible(col.type, pt):
                problems.append(f"`{table}.{name}` is {col.type} but the `?` is {pt}; assign a value of the column's type")
        else:
            _column_value(toks, a[2], a[-1] + 1, table, name, col, ctx, problems)


def analyze(sql, schema, param_types=None):
    """(problems, shape) for one statement. Unknown tables or columns give no problems here (sqlcheck reports them)."""
    toks = tokens(sql)
    if not toks:
        return [], None
    first = toks[0][1].lower() if toks[0][0] == "id" else ""
    used, aliases = _table_refs(toks)
    if not used or any(t not in schema for t in used):
        return [], None
    qmark_index = {}
    n = 0
    for i, (k, v) in enumerate(toks):
        if v == "?":
            qmark_index[i] = n
            n += 1
    params = param_types or []
    ctx = {"used": used, "aliases": aliases, "schema": schema, "param_types": params, "qmark_index": qmark_index,
           "nullable_tables": _nullable_tables(toks)}
    problems = []
    for s, e, is_having in _clause_spans(toks):
        _condition_problems(toks, s, e, dict(ctx, aggregates=is_having), problems)
    _limit_checks(toks, ctx, problems)
    if first == "insert":
        _insert_checks(toks, schema, params, qmark_index, problems)
    if first == "update":
        _update_checks(toks, schema, problems, params, qmark_index)
    shape = None
    if first == "select":
        res = _shape(toks, ctx)
        if res is not None:
            shape, extra = res
            problems.extend(extra)
    return problems, shape
