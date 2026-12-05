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
from .sqlcheck import tokens, KEYWORDS, Column, copy_schema, JSON_FUNCTIONS, MATH_FUNCTIONS, WINDOW_FUNCTIONS

COMPARE = {"=", "<>", "!=", "<", "<=", ">", ">="}
AGGREGATES = {"count", "sum", "min", "max", "avg", "group_concat"}
NUMERIC = {"Int", "Float"}
FUNCTIONS = {"lower", "upper", "trim", "ltrim", "rtrim", "length", "abs", "round", "coalesce", "ifnull", "nullif", "iif",
             "substr", "substring", "replace", "instr", "hex", "typeof", "quote", "unicode", "char", "soundex", "likely",
             "unlikely", "changes", "total_changes", "last_insert_rowid", "random", "sqlite_version", "date", "time",
             "datetime", "strftime", "julianday", "unixepoch", "printf", "format", "glob"} | JSON_FUNCTIONS | MATH_FUNCTIONS
# the argument counts of each scalar function (min, max; None for no maximum), and of the scalar MIN and MAX
ARITY = {"lower": (1, 1), "upper": (1, 1), "trim": (1, 2), "ltrim": (1, 2), "rtrim": (1, 2), "length": (1, 1),
         "abs": (1, 1), "round": (1, 2), "coalesce": (1, None), "ifnull": (2, 2), "nullif": (2, 2), "iif": (3, 3),
         "substr": (2, 3), "substring": (2, 3), "replace": (3, 3), "instr": (2, 2), "hex": (1, 1), "typeof": (1, 1),
         "quote": (1, 1), "unicode": (1, 1), "char": (0, None), "soundex": (1, 1), "likely": (1, 1), "unlikely": (1, 1),
         "changes": (0, 0), "total_changes": (0, 0), "last_insert_rowid": (0, 0), "random": (0, 0),
         "sqlite_version": (0, 0), "date": (0, None), "time": (0, None), "datetime": (0, None), "strftime": (1, None),
         "julianday": (0, None), "unixepoch": (0, None), "printf": (1, None), "format": (1, None), "glob": (2, 2),
         "min": (2, None), "max": (2, None),
         "json": (1, 1), "json_array": (0, None), "json_object": (0, None), "json_extract": (2, None),
         "json_type": (1, 2), "json_valid": (1, 1), "json_quote": (1, 1), "json_array_length": (1, 2),
         "json_insert": (3, None), "json_replace": (3, None), "json_set": (3, None), "json_remove": (1, None),
         "json_patch": (2, 2),
         "acos": (1, 1), "acosh": (1, 1), "asin": (1, 1), "asinh": (1, 1), "atan": (1, 1), "atan2": (2, 2),
         "atanh": (1, 1), "ceil": (1, 1), "ceiling": (1, 1), "cos": (1, 1), "cosh": (1, 1), "degrees": (1, 1),
         "exp": (1, 1), "floor": (1, 1), "ln": (1, 1), "log": (1, 2), "log10": (1, 1), "log2": (1, 1), "mod": (2, 2),
         "pi": (0, 0), "pow": (2, 2), "power": (2, 2), "radians": (1, 1), "sin": (1, 1), "sinh": (1, 1),
         "sqrt": (1, 1), "tan": (1, 1), "tanh": (1, 1), "trunc": (1, 1)}
# CAST's target types: the SQLite type name -> the moxie type
CAST_TYPES = {"integer": "Int", "int": "Int", "bigint": "Int", "smallint": "Int", "tinyint": "Int",
              "real": "Float", "float": "Float", "double": "Float",
              "text": "String", "varchar": "String", "char": "String", "clob": "String", "boolean": "Bool"}
# words that end a WHERE or ON condition
CLAUSE_END = {"where", "join", "inner", "left", "outer", "cross", "group", "having", "order", "limit", "offset", "on", "set", "returning",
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


def _with_parts(toks):
    """(ctes, main, problems) of a WITH statement: each CTE as (name, column names or None, body tokens), and the main
    statement's tokens. Problems name a syntax the subset does not take (WITH RECURSIVE, or a malformed CTE)."""
    ctes, problems, i = [], [], 1
    if i < len(toks) and toks[i][0] == "id" and toks[i][1].lower() == "recursive":
        return [], [], ["WITH RECURSIVE is not in the accepted SQL subset: a CTE may not refer to itself"]
    while True:
        if i + 1 >= len(toks) or toks[i][0] != "id":
            return ctes, [], ["a WITH clause needs a name and an AS (SELECT ...) for each CTE"]
        name = toks[i][1]
        i += 1
        cols = None
        if i < len(toks) and toks[i][1] == "(":
            close = _close(toks, i)
            cols = [v for k, v in toks[i + 1:close] if k == "id"]
            i = close + 1
        if not (i < len(toks) and toks[i][0] == "id" and toks[i][1].lower() == "as"):
            return ctes, [], [f"the CTE `{name}` needs AS (SELECT ...)"]
        i += 1
        # the MATERIALIZED hints (SQLite 3.35) change how the database runs the CTE, not what it returns
        if i < len(toks) and toks[i][0] == "id" and toks[i][1].lower() == "not":
            i += 1
        if i < len(toks) and toks[i][0] == "id" and toks[i][1].lower() == "materialized":
            i += 1
        if not (i < len(toks) and toks[i][1] == "("):
            return ctes, [], [f"the CTE `{name}` needs AS (SELECT ...)"]
        close = _close(toks, i)
        body = toks[i + 1:close]
        if not body or not (body[0][0] == "id" and body[0][1].lower() == "select"):
            return ctes, [], [f"the CTE `{name}` must be a SELECT"]
        ctes.append((name, cols, body))
        i = close + 1
        if i < len(toks) and toks[i][1] == ",":
            i += 1
            continue
        break
    return ctes, toks[i:], problems


def _main(toks):
    """The tokens of the main statement: all of them, or those after a WITH clause."""
    if toks and toks[0][0] == "id" and toks[0][1].lower() == "with":
        _, main, problems = _with_parts(toks)
        if main and not problems:
            return main
    return toks


def _returning_at(toks):
    """The index of a top-level RETURNING clause, or None."""
    depth = 0
    for i, (k, v) in enumerate(toks):
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif depth == 0 and k == "id" and v.lower() == "returning":
            return i
    return None


def _split_items(run):
    """The token runs between top-level commas."""
    items, cur, depth = [], [], 0
    for t in run:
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
    return items


def _text(run):
    return " ".join(v for _, v in run)


def cte_columns(name, shape, cols, schema, problems):
    """The columns a CTE gives the statements after it: its SELECT's shape, renamed by its column list. When the SELECT
    is not typed, its columns are unknown: any column name is accepted and its type is None."""
    if shape is None:
        names = cols if cols is not None else sorted({c for t in schema.values() for c in t})
        return {n: Column(None, True) for n in names}
    if cols is not None:
        if len(cols) != len(shape):
            problems.append(f"WITH {name}(...) names {len(cols)} columns, but its SELECT has {len(shape)}")
            return {n: Column(None, True) for n in cols}
        names = cols
    else:
        names = [n for n, _, _ in shape]
    return {n: Column(t, nul) for n, (_, t, nul) in zip(names, shape)}


def _analyze_with(toks, schema, param_types, outer):
    """A WITH statement: each CTE is typed in turn (it can use the CTEs before it), then the main statement."""
    ctes, main, problems = _with_parts(toks)
    if problems:
        return problems, None
    env = copy_schema(schema)
    params = list(param_types) if param_types is not None else None
    pos = 0
    for name, cols, body in ctes:
        count = sum(1 for _, v in body if v == "?")
        part = None if params is None else params[pos:pos + count]
        pos += count
        p, shape = analyze(_text(body), env, part, outer)
        problems.extend(p)
        env[name] = cte_columns(name, shape, cols, schema, problems)
    count = sum(1 for _, v in main if v == "?")
    part = None if params is None else params[pos:pos + count]
    p, shape = analyze(_text(main), env, part, outer)
    problems.extend(p)
    return problems, shape


def statement_kind(sql):
    """'rows' for a statement that returns a stream of rows (a SELECT, or an INSERT, UPDATE, or DELETE with RETURNING),
    'count' for one that returns the rows changed."""
    toks = _main(tokens(sql))
    head = toks[0][1].lower() if toks and toks[0][0] == "id" else ""
    if head in ("select", "values"):
        return "rows"
    if head in ("insert", "update", "delete") and _returning_at(toks) is not None:
        return "rows"
    return "count"


def writes(sql):
    """Whether the main statement changes the database (INSERT, UPDATE, or DELETE)."""
    toks = _main(tokens(sql))
    return bool(toks) and toks[0][0] == "id" and toks[0][1].lower() in ("insert", "update", "delete")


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


def _subquery_spans(toks):
    """The token indices inside a parenthesised SELECT: a subquery has its own tables and clauses."""
    spans = set()
    for i in range(len(toks) - 1):
        if toks[i][1] == "(" and toks[i + 1][0] == "id" and toks[i + 1][1].lower() in ("select", "with"):
            spans.update(range(i, _close(toks, i) + 1))
    return spans


def _table_refs(toks):
    """(used, aliases): the tables in FROM/JOIN/INTO/UPDATE order, and alias -> table. A subquery's tables are not included."""
    used, aliases = [], {}
    inside = _subquery_spans(toks)
    i = 0
    while i < len(toks):
        k, v = toks[i]
        if i in inside:
            i += 1
            continue
        if k == "id" and v.lower() == "into" and _insert_select_at(toks) is not None:
            i = _insert_select_at(toks)            # the target is not in the SELECT's scope, as in SQLite
            continue
        if k == "id" and v.lower() in ("from", "join", "into", "update") and not (i > 0 and toks[i - 1][1].lower() == "do") and i + 1 < len(toks) and toks[i + 1][0] == "id":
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


def _merged_columns(toks, schema):
    """(merged, problems): the columns that NATURAL JOIN or JOIN ... USING joins into one, each with the left-most table
    that has it. A USING column must be in both tables, as in SQLite."""
    merged, problems = {}, []
    inside = _subquery_spans(toks)
    seen = []
    for i, (k, v) in enumerate(toks):
        if i in inside or k != "id" or i + 1 >= len(toks) or toks[i + 1][0] != "id":
            continue
        word = v.lower()
        if word not in ("from", "join"):
            continue
        right = toks[i + 1][1]
        if word == "join":
            mods = []
            j = i - 1
            while j >= 0 and toks[j][0] == "id" and toks[j][1].lower() in ("natural", "left", "outer", "inner", "cross"):
                mods.append(toks[j][1].lower())
                j -= 1
            if "natural" in mods:
                common = [c for c in schema.get(right, {}) if any(c in schema.get(t, {}) for t in seen)]
            elif right in schema:
                common = []
                j = i + 2
                while j < len(toks) and not (toks[j][0] == "id" and toks[j][1].lower() in ("join", "where", "on", "group", "order", "limit", "having")):
                    if toks[j][0] == "id" and toks[j][1].lower() == "using" and j + 1 < len(toks) and toks[j + 1][1] == "(":
                        close = _close(toks, j + 1)
                        common = [v2 for _, v2 in toks[j + 2:close] if v2 != ","]
                        break
                    j += 1
                for c in common:
                    if c not in schema.get(right, {}) or not any(c in schema.get(t, {}) for t in seen):
                        problems.append(f"USING column `{c}` is not in both tables")
                        common = [x for x in common if x != c]
            else:
                common = []
            for c in common:
                if c not in merged:
                    merged[c] = next(t for t in seen if c in schema.get(t, {}))
        seen.append(right)
    return merged, problems


def _top_comma(toks, open_at, end):
    """Whether the parenthesis at open_at holds a comma at its own depth (so the call has two or more arguments)."""
    close = _close(toks, open_at)
    depth = 0
    for j in range(open_at, min(close, end)):
        if toks[j][1] == "(":
            depth += 1
        elif toks[j][1] == ")":
            depth -= 1
        elif toks[j][1] == "," and depth == 1:
            return True
    return False


def _resolve(toks, i, used, aliases, schema, merged=None):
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
    if merged and col in merged and merged[col] in used:
        return merged[col], col, i + 1
    owners = [t for t in dict.fromkeys(used) if col in schema.get(t, {})]
    if len(owners) != 1:
        return None
    return owners[0], col, i + 1


def _ambiguous_problems(toks, used, aliases, schema, merged):
    """An unqualified column name that two of the statement's own tables both have, and that no NATURAL or USING join
    merges, is ambiguous, as in SQLite. Subqueries are not looked at: their names belong to their own tables."""
    inside = _subquery_spans(toks)
    new_names = {toks[i + 1][1] for i, (k, v) in enumerate(toks) if k == "id" and v.lower() == "as" and i + 1 < len(toks)}
    problems = []
    for i, (k, v) in enumerate(toks):
        if i in inside or k != "id" or v.lower() in KEYWORDS or v in aliases or v in new_names or (merged and v in merged):
            continue
        if i + 1 < len(toks) and toks[i + 1][1] in (".", "("):
            continue
        if i > 0 and toks[i - 1][1] == ".":
            continue
        owners = [t for t in dict.fromkeys(used) if v in schema.get(t, {})]
        if len(owners) > 1:
            if any(o.startswith("moxie_subquery_") for o in owners):
                # an unnamed subquery has no name to qualify with: the fix is to name it
                shown = ["the unnamed subquery" if o.startswith("moxie_subquery_") else o for o in owners]
                problems.append(f"ambiguous column `{v}`: it is in {', '.join(shown)}; name the subquery with AS, and qualify it")
                continue
            problems.append(f"ambiguous column `{v}`: it is in {', '.join(owners)}; qualify it, for example `{owners[0]}.{v}`")
    return problems


def _resolve_scoped(toks, at, ctx):
    """(column reference, nullable tables) at token at: the statement's own tables first, then the enclosing statements'."""
    r = _resolve(toks, at, ctx["used"], ctx["aliases"], ctx["schema"], ctx.get("merged"))
    if r is not None:
        return r, ctx.get("nullable_tables", ())
    for scope in ctx.get("outer", []):
        r = _resolve(toks, at, scope["used"], scope["aliases"], ctx["schema"], scope.get("merged"))
        if r is not None:
            return r, scope["nullable"]
    return None, None


def _operand(toks, s, e, ctx):
    """How a message names an operand: its column, the `?`, or the text of the value."""
    if e - s == 1 and toks[s][1] == "?":
        return "the `?`"
    if e - s > 1 and toks[s][1] == "(" and s + 1 < len(toks) and toks[s + 1][1].lower() == "select":
        return "the subquery"
    if e > s:
        r, _ = _resolve_scoped(toks, s, ctx)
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

    def subquery(open_at, close_at):
        """The shape of the SELECT between the parentheses at open_at and close_at (None when not typed). Its problems are
        added here; its `?` parameters take their types from this statement, and its names see this statement's tables."""
        inner_params = []
        for gi in range(open_at + 1, close_at):
            if toks[gi][1] == "?":
                pidx = ctx["qmark_index"].get(gi)
                inner_params.append(ctx["param_types"][pidx] if pidx is not None and pidx < len(ctx["param_types"]) else None)
        text = " ".join(v for _, v in toks[open_at + 1:close_at])
        scope = {"used": ctx["used"], "aliases": ctx["aliases"], "nullable": ctx.get("nullable_tables", ()),
                 "merged": ctx.get("merged")}
        sub_problems, shape = analyze(text, schema, inner_params, outer=ctx.get("outer", []) + [scope])
        problems.extend(sub_problems)
        return shape

    def word(at):
        return toks[at][1].lower() if at < end and toks[at][0] == "id" else None

    def window_value(fname, args):
        """The type of a window function that is not an aggregate, from its arguments' types. Rank functions take none,
        NTILE and NTH_VALUE take a whole number, LAG and LEAD take an offset and a default, and the value functions give
        their argument's type, which may be NULL (a frame can be empty, or the offset past the partition's edge)."""
        arity = {"row_number": (0, 0), "rank": (0, 0), "dense_rank": (0, 0), "percent_rank": (0, 0),
                 "cume_dist": (0, 0), "ntile": (1, 1), "lag": (1, 3), "lead": (1, 3), "first_value": (1, 1),
                 "last_value": (1, 1), "nth_value": (2, 2)}[fname]
        n = len(args)
        if not arity[0] <= n <= arity[1]:
            if arity[0] == arity[1]:
                wanted = "no arguments" if arity[0] == 0 else f"{arity[0]} argument{'s' if arity[0] > 1 else ''}"
            else:
                wanted = f"{arity[0]} to {arity[1]} arguments"
            problems.append(f"{fname.upper()} takes {wanted}, and it has {n}")
            raise _Unknown
        types = [a[0] for a in args]
        for idx in ((0,) if fname == "ntile" else (1,) if fname in ("lag", "lead", "nth_value") else ()):
            if idx < n and types[idx] is not None and types[idx] != "Int":
                problems.append(f"{fname.upper()} needs a whole number as its argument {idx + 1}, and it is {types[idx]}")
        if fname in ("lag", "lead") and n == 3 and types[0] is not None and types[2] is not None \
                and not compatible(types[0], types[2]):
            problems.append(f"{fname.upper()}'s default is {types[2]}, which does not fit its value of type {types[0]}")
        if fname in ("percent_rank", "cume_dist"):
            return "Float", False
        if fname in ("row_number", "rank", "dense_rank", "ntile"):
            return "Int", False
        return types[0], True

    def window_call(name_at, over_at):
        """A window function call and its OVER clause: the call is typed, and the window's inside is checked by
        _window_spec_problems. A named window must be defined in the statement's WINDOW clause."""
        nonlocal pos
        fname = toks[name_at][1].lower()
        if fname in AGGREGATES:
            pos = name_at
            t, n = aggregate(fname)                # consumes the call and any FILTER clause
        else:
            pos = name_at + 2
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
            t, n = window_value(fname, args)
        if pos != over_at:
            raise _Unknown
        pos = over_at + 1
        if pos >= end:
            raise _Unknown
        if toks[pos][1] == "(":
            close = _close(toks, pos)
            if close >= end:
                raise _Unknown
            _window_spec_problems(toks, pos + 1, close, ctx, problems)
            pos = close + 1
        elif toks[pos][0] == "id":
            if toks[pos][1].lower() not in ctx.get("window_defs", {}):
                problems.append(f"no window named `{toks[pos][1]}`")
            pos += 1
        else:
            raise _Unknown
        return t, n

    def primary():
        nonlocal pos
        if pos >= end:
            raise _Unknown
        k, v = toks[pos]
        if v == "(" and word(pos + 1) in ("select", "with"):
            close = _close(toks, pos)
            if close >= end:
                raise _Unknown
            shape = subquery(pos, close)
            pos = close + 1
            if shape is not None and len(shape) != 1:
                problems.append(f"a scalar subquery must have one column, and this one has {len(shape)}")
                return None, True
            if shape is not None:
                return shape[0][1], True             # no row gives NULL
            return None, True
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
        if w is not None and pos + 1 < end and toks[pos + 1][1] == "(":
            over_at = _over_at(toks, pos + 1, end)
            if over_at is not None:
                return window_call(pos, over_at)
            if w in WINDOW_FUNCTIONS:
                raise _Unknown                     # a window function needs OVER; SQLite reports that
        if w == "case":
            pos += 1
            return case_expr()
        if w == "cast" and pos + 1 < end and toks[pos + 1][1] == "(":
            return cast_expr()
        if w in ("min", "max") and pos + 1 < end and toks[pos + 1][1] == "(" and _top_comma(toks, pos + 1, end):
            pass   # the scalar form: handled with the other functions below
        elif w in AGGREGATES and pos + 1 < end and toks[pos + 1][1] == "(":
            if not ctx.get("aggregates"):
                problems.append(f"{w.upper()} is not allowed in this condition: an aggregate belongs in HAVING or the select list")
            return aggregate(w)
        if w == "null":
            pos += 1
            return (None, True)
        if w in ("current_date", "current_time", "current_timestamp") and not (pos + 1 < end and toks[pos + 1][1] == "("):
            pos += 1
            return ("String", False)     # the date and time as text; never NULL
        if w in ("true", "false"):
            pos += 1
            return ("Bool", False)
        if (w in FUNCTIONS or w in ("min", "max")) and pos + 1 < end and toks[pos + 1][1] == "(":
            pos += 2
            args = []
            if pos < end and toks[pos][1] == ")":
                pos += 1
            else:
                while True:
                    if w == "iif" and not args:
                        boolean()                      # IIF's first argument is a condition, not a value
                        args.append(("Bool", False))
                    else:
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
            r, nullable = _resolve_scoped(toks, pos, ctx)
            if r is None or r[2] > end:
                raise _Unknown
            pos = r[2]
            col = schema[r[0]][r[1]]
            return col.type, col.nullable or r[0] in nullable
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
        lo, hi = ARITY[name]
        if len(args) < lo or (hi is not None and len(args) > hi):
            want = f"{lo}" if lo == hi else (f"{lo} or more" if hi is None else f"{lo} to {hi}")
            noun = "argument" if want == "1" else "arguments"
            problems.append(f"{name.upper()} takes {want} {noun}, and it has {len(args)}")
            return None, True
        any_null = any(n for _, n in args)
        types = [t for t, _ in args]
        if name in ("lower", "upper", "trim", "ltrim", "rtrim", "length"):
            t = types[0]
            if t is not None and t != "String":
                problems.append(f"{name.upper()} needs text, and its argument is {t}")
            return ("Int" if name == "length" else "String"), any_null
        if name == "abs":
            t = types[0]
            if t is not None and t not in NUMERIC:
                problems.append(f"ABS needs a number, and its argument is {t}")
            return (t if t in NUMERIC else None), any_null
        if name == "round":
            for t in types:
                if t is not None and t not in NUMERIC:
                    problems.append(f"ROUND needs numbers, and one of its arguments is {t}")
            return "Float", any_null
        if name in ("coalesce", "ifnull", "iif", "min", "max"):
            values = [t for t in (types[1:] if name == "iif" else types) if t is not None]
            rt = values[0] if values else None
            for t in values:
                if not compatible(rt, t):
                    problems.append(f"{name.upper()} needs values of one type, and it has both {rt} and {t}")
                    break
            if name == "iif":
                return rt, args[1][1] or args[2][1]
            if name in ("min", "max"):
                return rt, any_null
            return rt, all(n for _, n in args)
        if name == "nullif":
            if types[0] is not None and types[1] is not None and not compatible(types[0], types[1]):
                problems.append(f"NULLIF needs values of one type, and it has both {types[0]} and {types[1]}")
            return types[0], True
        if name in ("substr", "substring"):
            for t in types[1:]:
                if t is not None and t not in NUMERIC:
                    problems.append(f"{name.upper()} needs numbers for its start and length, and one of them is {t}")
            return "String", any_null
        if name in ("replace", "trim", "ltrim", "rtrim", "instr", "unicode", "soundex"):
            return ("Int" if name in ("instr", "unicode") else "String"), any_null
        if name in ("hex", "quote", "typeof", "char", "sqlite_version", "printf", "format"):
            return "String", name in ("hex", "soundex") and any_null
        if name in ("likely", "unlikely"):
            return types[0], args[0][1]
        if name in ("changes", "total_changes", "last_insert_rowid", "random"):
            return "Int", False
        if name == "glob":
            return "Bool", any_null
        # JSON: the text functions return String; json_valid and json_array_length return Int. json_extract returns
        # whatever the JSON holds (text, a number, a boolean, or null), so its type is not known here: it is unchecked.
        if name in ("json_valid", "json_array_length"):
            return "Int", any_null
        if name in ("json", "json_quote", "json_type", "json_insert", "json_replace", "json_set", "json_remove", "json_patch"):
            return "String", any_null
        if name == "json_array" or name == "json_object":
            return "String", False
        if name == "json_extract":
            return None, True
        # math (SQLite's optional math functions): the numbers must be numbers. ceil, ceiling, floor, and trunc keep
        # their argument's type (SQLite gives an integer for an integer); pi is never NULL; the rest are Float and may be NULL
        # (a domain error gives NULL, as sqrt(-1) does).
        if name in MATH_FUNCTIONS:
            for t in types:
                if t is not None and t not in NUMERIC:
                    problems.append(f"{name.upper()} needs numbers, and one of its arguments is {t}")
                    return None, True
            if name in ("ceil", "ceiling", "floor", "trunc"):
                return (types[0] if types[0] in NUMERIC else None), any_null
            if name == "pi":
                return "Float", False
            return "Float", True
        if name in ("date", "time", "datetime", "strftime"):
            return "String", True
        if name == "julianday":
            return "Float", True
        if name == "unixepoch":
            return "Int", True
        return None, True

    def combine(op, left, right):
        (lt, ln), (rt, rn) = left, right
        for t in (lt, rt):
            if t is not None and t not in NUMERIC:
                problems.append(f"`{op}` needs numbers, and one of its operands is {t}")
                return None, ln or rn
        if lt is None or rt is None:
            return None, ln or rn
        return ("Float" if "Float" in (lt, rt) else "Int"), ln or rn

    def cast_expr():
        nonlocal pos
        pos += 2
        t, n = additive()
        if word(pos) != "as" or pos + 1 >= end or toks[pos + 1][0] != "id":
            raise _Unknown
        target = toks[pos + 1][1].lower()
        pos += 2
        if pos < end and toks[pos][1] == "(":
            pos = _close(toks, pos) + 1          # a size, as in VARCHAR(20)
        if pos >= end or toks[pos][1] != ")":
            raise _Unknown
        pos += 1
        if target not in CAST_TYPES:
            problems.append(f"CAST to {target.upper()} is not in the accepted SQL subset: use INTEGER, REAL, TEXT, or BOOLEAN")
            return None, True
        return CAST_TYPES[target], n

    def filter_clause():
        """FILTER (WHERE condition) after an aggregate: the condition is checked, and it may not hold an aggregate."""
        nonlocal pos
        if word(pos) != "filter":
            return
        if not (pos + 1 < end and toks[pos + 1][1] == "("):
            raise _Unknown
        if word(pos + 2) != "where":
            raise _Unknown
        close = _close(toks, pos + 1)
        if close >= end:
            raise _Unknown
        _condition_problems(toks, pos + 3, close, dict(ctx, aggregates=False), problems)
        pos = close + 1

    def aggregate(fn):
        nonlocal pos
        pos += 2
        if fn == "count" and pos < end and toks[pos][1] == "*":
            pos += 1
            if pos >= end or toks[pos][1] != ")":
                raise _Unknown
            pos += 1
            filter_clause()
            return "Int", False
        t, n = additive()
        if fn == "group_concat" and pos < end and toks[pos][1] == ",":
            pos += 1
            sep, _ = additive()
            if sep is not None and sep != "String":
                problems.append(f"GROUP_CONCAT's separator needs text, and it is {sep}")
        if pos >= end or toks[pos][1] != ")":
            raise _Unknown
        pos += 1
        filter_clause()
        if fn == "group_concat":
            return "String", True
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

    def row_at(s):
        """The items of the row value (a, b, ...) that starts at s, and the index after its `)`. A row value is one with
        two or more items; a subquery in parentheses is not a row value here."""
        if s >= end or toks[s][1] != "(" or word(s + 1) == "select":
            raise _Unknown
        close = _close(toks, s)
        if close >= end:
            raise _Unknown
        return _row_spans(toks, s, close), close + 1

    def row_comparison():
        """`(a, b) = (c, d)`, `(a, b) <> ...` and the other comparison operators, and `(a, b) IN ((c, d), ...)`: each
        item is typed against the item in the same place, and both rows need the same number of items."""
        nonlocal pos
        lspans, pos = row_at(pos)
        ltypes = [(_operand(toks, s, e, ctx), _value_type(toks, s, e, ctx, problems)[0]) for s, e in lspans]
        if word(pos) == "not":
            if word(pos + 1) != "in":
                raise _Unknown
            pos += 2                     # NOT IN
            return row_in(ltypes)
        if pos < end and toks[pos][1] in COMPARE:
            pos += 1
            rspans, pos = row_at(pos)
            if len(rspans) != len(lspans):
                problems.append(f"a row of {len(lspans)} values is compared with a row of {len(rspans)} values; "
                                "both sides need the same number of values")
                return
            for (ad, at), (rs, re) in zip(ltypes, rspans):
                bt = _value_type(toks, rs, re, ctx, problems)[0]
                check_pair((ad, at), (_operand(toks, rs, re, ctx), bt))
            return
        if word(pos) == "in":
            pos += 1
            return row_in(ltypes)
        raise _Unknown

    def row_in(ltypes):
        nonlocal pos
        if pos >= end or toks[pos][1] != "(" or word(pos + 1) in ("select", "with"):
            raise _Unknown
        close = _close(toks, pos)
        if close >= end:
            raise _Unknown
        i = pos + 1
        while True:
            rspans, i = row_at(i)
            if len(rspans) != len(ltypes):
                problems.append(f"a row of {len(ltypes)} values is in a list of rows of {len(rspans)} values; "
                                "both sides need the same number of values")
                pos = close + 1
                return
            for (ad, at), (rs, re) in zip(ltypes, rspans):
                bt = _value_type(toks, rs, re, ctx, problems)[0]
                check_pair((ad, at), (_operand(toks, rs, re, ctx), bt))
            if i < close and toks[i][1] == ",":
                i += 1
                continue
            break
        if i != close:
            raise _Unknown
        pos = close + 1

    def comparison():
        nonlocal pos
        if pos < end and toks[pos][1] == "(" and word(pos + 1) != "select":
            close = _close(toks, pos)
            if close < end and len(_row_spans(toks, pos, close)) >= 2:
                return row_comparison()
        ls = pos
        left = additive()
        lhs = (_operand(toks, ls, pos, ctx), left[0])
        if pos >= end:
            raise _Unknown
        if word(pos) in ("isnull", "notnull"):
            pos += 1                     # the postfix forms of IS NULL and IS NOT NULL
            return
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
        if w in ("like", "glob"):
            pos += 1
            rs = pos
            right = additive()
            name = w.upper()
            if (left[0] is not None and left[0] != "String") or (right[0] is not None and right[0] != "String"):
                problems.append(f"{name} needs text, but {lhs[0]} is {left[0]} and {_operand(toks, rs, pos, ctx)} is {right[0]}")
            if w == "like" and word(pos) == "escape":
                pos += 1
                esc = additive()
                if esc[0] is not None and esc[0] != "String":
                    problems.append(f"ESCAPE needs one character of text, and it is {esc[0]}")
            return
        if w == "in":
            pos += 1
            if pos >= end or toks[pos][1] != "(":
                raise _Unknown
            if word(pos + 1) in ("select", "with"):
                close = _close(toks, pos)
                if close >= end:
                    raise _Unknown
                shape = subquery(pos, close)
                pos = close + 1
                if shape is not None and len(shape) != 1:
                    problems.append(f"IN (SELECT ...) needs a subquery with one column, and this one has {len(shape)}")
                elif shape is not None:
                    check_pair(lhs, (f"the subquery's column", shape[0][1]))
                return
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
        if word(pos) == "exists" and pos + 1 < end and toks[pos + 1][1] == "(":
            close = _close(toks, pos + 1)
            if close >= end:
                raise _Unknown
            subquery(pos + 1, close)
            pos = close + 1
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


def _row_spans(toks, s, close):
    """The items of the parenthesised list from toks[s] = `(` to toks[close] = `)`, split at its top-level commas."""
    spans, cur, depth = [], s + 1, 0
    for i in range(s + 1, close):
        v = toks[i][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif v == "," and depth == 0:
            spans.append((cur, i))
            cur = i + 1
    spans.append((cur, close))
    return spans


WINDOW_SPEC_WORDS = {"partition", "order", "rows", "range", "groups"}


def _window_clause_at(toks, i):
    """True when toks[i] starts an entry of a WINDOW clause: `WINDOW name AS (`."""
    return (toks[i][0] == "id" and toks[i][1].lower() == "window" and i + 2 < len(toks)
            and toks[i + 1][0] == "id" and toks[i + 2][1].lower() == "as")


def _top_index(toks, s, e, words):
    """The first index in [s, e) of a word from `words` outside parentheses, or e."""
    depth = 0
    for k in range(s, e):
        v = toks[k][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif depth == 0 and toks[k][0] == "id" and toks[k][1].lower() in words:
            return k
    return e


def _items_between(toks, s, e):
    """The comma-separated items of toks[s:e], outside parentheses, as (start, end) spans."""
    spans, cur, depth = [], s, 0
    for k in range(s, e):
        v = toks[k][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif v == "," and depth == 0:
            spans.append((cur, k))
            cur = k + 1
    if cur < e:
        spans.append((cur, e))
    return spans


def _over_at(toks, open_at, end):
    """The index of the OVER that follows the call whose `(` is at open_at (past its FILTER clause, if any), or None."""
    close = _close(toks, open_at)
    if close >= end:
        return None
    j = close + 1
    if j < end and toks[j][0] == "id" and toks[j][1].lower() == "filter" and j + 1 < end and toks[j + 1][1] == "(":
        close = _close(toks, j + 1)
        if close >= end:
            return None
        j = close + 1
    if j < end and toks[j][0] == "id" and toks[j][1].lower() == "over":
        return j
    return None


def _window_defs(toks):
    """The named windows of a statement's WINDOW clause: name -> (start, end) of the parenthesised spec."""
    defs = {}
    for i in range(len(toks)):
        if not _window_clause_at(toks, i):
            continue
        k = i + 1
        while k + 3 < len(toks) and toks[k][0] == "id" and toks[k + 1][1].lower() == "as" and toks[k + 2][1] == "(":
            close = _close(toks, k + 2)
            if close >= len(toks):
                break
            defs[toks[k][1].lower()] = (k + 3, close)
            k = close + 1
            if k < len(toks) and toks[k][1] == ",":
                k += 1
            else:
                break
    return defs


def _frame_bound(toks, a, b, mode, order_terms, ctx, problems):
    """The position of one frame bound, as a rank: UNBOUNDED PRECEDING 0, PRECEDING 1, CURRENT ROW 2, FOLLOWING 3,
    UNBOUNDED FOLLOWING 4. An offset is a whole number, and a RANGE offset needs exactly one ORDER BY term."""
    words = [toks[k][1].lower() if toks[k][0] == "id" else "" for k in range(a, b)]
    if words == ["unbounded", "preceding"]:
        return 0
    if words == ["unbounded", "following"]:
        return 4
    if words == ["current", "row"]:
        return 2
    if len(words) >= 2 and words[-1] in ("preceding", "following"):
        t, _ = _value_type(toks, a, b - 1, ctx, problems)
        if t is not None and t != "Int":
            problems.append(f"a window frame's offset needs a whole number, and it is {t}")
        if mode == "range" and order_terms != 1:
            problems.append("a RANGE frame with an offset needs exactly one ORDER BY expression, as SQLite requires")
        return 1 if words[-1] == "preceding" else 3
    raise _Unknown


def _window_spec_problems(toks, s, e, ctx, problems):
    """The inside of an OVER (...) window or a WINDOW definition: its base window, PARTITION BY, ORDER BY, and frame.
    Each expression is typed, and the frame's bounds are checked against each other. A shape this does not follow is
    left unchecked; SQLite compiles the statement as well and reports what this misses."""
    ctx_w = dict(ctx, windows=False, aggregates=False)
    defs = ctx.get("window_defs", {})

    def kw(k):
        return toks[k][1].lower() if k < e and toks[k][0] == "id" else ""

    i = s
    if i < e and toks[i][0] == "id" and kw(i) not in WINDOW_SPEC_WORDS:
        if toks[i][1].lower() not in defs:
            problems.append(f"no window named `{toks[i][1]}`")
        i += 1
    order_terms = 0
    if kw(i) == "partition":
        if kw(i + 1) != "by":
            raise _Unknown
        stop = _top_index(toks, i + 2, e, {"order", "rows", "range", "groups"})
        for a, b in _items_between(toks, i + 2, stop):
            _value_type(toks, a, b, ctx_w, problems)
        i = stop
    if kw(i) == "order":
        if kw(i + 1) != "by":
            raise _Unknown
        stop = _top_index(toks, i + 2, e, {"rows", "range", "groups"})
        for a, b in _items_between(toks, i + 2, stop):
            if b - a >= 2 and kw(b - 1) in ("asc", "desc"):
                b -= 1
            _value_type(toks, a, b, ctx_w, problems)
            order_terms += 1
        i = stop
    if kw(i) in ("rows", "range", "groups"):
        mode = kw(i)
        i += 1
        stop = _top_index(toks, i, e, {"exclude"})
        if kw(i) == "between":
            k = _top_index(toks, i + 1, stop, {"and"})
            if k >= stop:
                raise _Unknown
            bounds = [(i + 1, k), (k + 1, stop)]
        else:
            bounds = [(i, stop)]
        ranks = [_frame_bound(toks, a, b, mode, order_terms, ctx_w, problems) for a, b in bounds]
        if ranks[0] == 4:
            problems.append("a window frame cannot start at UNBOUNDED FOLLOWING")
        elif len(ranks) == 2 and (ranks[1] == 0 or ranks[0] > ranks[1]):
            problems.append("a window frame's start cannot come after its end")
        i = stop
        if kw(i) == "exclude":
            if kw(i + 1) == "no" and kw(i + 2) == "others":
                i += 3
            elif kw(i + 1) == "current" and kw(i + 2) == "row":
                i += 3
            elif kw(i + 1) in ("group", "ties"):
                i += 2
            else:
                raise _Unknown
    if i != e:
        raise _Unknown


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


def _conflict_at(toks):
    """The index of the first top-level ON CONFLICT, or None."""
    inside = _subquery_spans(toks)
    for i, (k, v) in enumerate(toks):
        if i not in inside and k == "id" and v.lower() == "on" and i + 1 < len(toks) and toks[i + 1][1].lower() == "conflict":
            return i
    return None


def _clause_spans(toks):
    """(start, end, is_having) of each WHERE, ON, and HAVING condition: from after the keyword to the next clause word.
    A subquery's own clauses are not included, and neither is anything from an ON CONFLICT on (see _upsert_checks)."""
    inside = _subquery_spans(toks)
    spans = []
    stop = _conflict_at(toks)
    for i, (k, v) in enumerate(toks):
        if i in inside or (stop is not None and i >= stop):
            continue
        if k == "id" and v.lower() in ("where", "on", "having"):
            s = i + 1
            e = s
            while e < len(toks) and not (e not in inside and toks[e][0] == "id" and toks[e][1].lower() in CLAUSE_END) \
                    and not _window_clause_at(toks, e):
                e += 1
            spans.append((s, e, v.lower() == "having"))
    return spans


def _nullable_tables(toks):
    """The tables joined with LEFT [OUTER] JOIN: their columns may be NULL in a row."""
    out = set()
    inside = _subquery_spans(toks)
    for i, (k, v) in enumerate(toks):
        if i in inside:
            continue
        if k == "id" and v.lower() == "join" and i + 1 < len(toks) and toks[i + 1][0] == "id":
            mods = []
            j = i - 1
            while j >= 0 and toks[j][0] == "id" and toks[j][1].lower() in ("natural", "left", "outer"):
                mods.append(toks[j][1].lower())
                j -= 1
            if "left" in mods:
                out.add(toks[i + 1][1])
    return out


def _limit_checks(toks, ctx, problems):
    """LIMIT and OFFSET take a whole number: an Int literal or a `?` of type Int."""
    inside = _subquery_spans(toks)
    for i, (k, v) in enumerate(toks):
        if i in inside or k != "id" or v.lower() not in ("limit", "offset") or i + 1 >= len(toks):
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
    inside = _subquery_spans(toks)
    try:
        start = next(i for i, (k, v) in enumerate(toks) if k == "id" and v.lower() == "select") + 1
        end = next(i for i in range(start, len(toks)) if i not in inside and toks[i][0] == "id" and toks[i][1].lower() == "from")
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


def _shape(toks, ctx, items=None):
    """The row's columns (name, type, nullable), with the problems found in the select list: (shape or None, problems).
    `items` is the list of select items, or the RETURNING list; None when it is not in the typed subset."""
    used, aliases, schema = ctx["used"], ctx["aliases"], ctx["schema"]
    if items is None:
        items = _select_items(toks)
    if items is None:
        return None
    shape, problems = [], []
    for item in items:
        alias = None
        if len(item) >= 3 and item[-2][1].lower() == "as" and item[-1][0] == "id":
            alias = item[-1][1]
            item = item[:-2]
        elif len(item) >= 2 and item[-1][0] == "id" and item[-2][0] == "id" and item[-1][1].lower() not in KEYWORDS \
                and item[-2][1].lower() != "over":
            alias = item[-1][1]
            item = item[:-1]
        if len(item) == 1 and item[0][1] == "*":
            merged = ctx.get("merged") or {}
            for t in dict.fromkeys(used):
                for c, col in schema.get(t, {}).items():
                    if c in merged and merged[c] != t:
                        continue
                    shape.append((c, col.type, col.nullable or t in ctx.get("nullable_tables", ())))
            continue
        if len(item) >= 2 and item[0][0] == "id" and item[0][1].lower() in AGGREGATES | WINDOW_FUNCTIONS and item[1][1] == "(":
            fn = item[0][1].lower()
            t, n = _value_type(item, 0, len(item), dict(ctx, aggregates=True), problems)
            if t is None:
                return None, problems
            shape.append((alias or fn, t, n))
            continue
        r = _resolve(item, 0, used, aliases, schema, ctx.get("merged")) if item else None
        if r is not None and r[2] == len(item):
            col = schema[r[0]][r[1]]
            shape.append((alias or r[1], col.type, col.nullable or r[0] in ctx.get("nullable_tables", ())))
            continue
        if alias is None or not item:
            return None, problems
        t, n = _value_type(item, 0, len(item), ctx, problems)
        if t is None:
            return None, problems
        shape.append((alias, t, n))
    names = [n for n, _, _ in shape]
    for n in sorted(set(names)):
        if names.count(n) > 1 and not ctx.get("insert_source"):
            problems.append(f"two columns of the result are both named `{n}`: give one an AS alias")
    return (shape if not problems else None), problems


def _or_ignore(toks):
    """Whether the INSERT says OR IGNORE: SQLite then skips a row that breaks a NOT NULL constraint, rather than failing."""
    words = [v.lower() if k == "id" else v for k, v in toks]
    if "into" not in words:
        return False
    head = words[:words.index("into")]
    return any(head[i] == "or" and head[i + 1] == "ignore" for i in range(len(head) - 1))


def _insert_select_at(toks):
    """The index of the SELECT (or WITH) that an INSERT ... SELECT reads from, or None for a VALUES insert."""
    words = [v.lower() if k == "id" else v for k, v in toks]
    if "into" not in words:
        return None
    depth = 0
    for i in range(words.index("into") + 1, len(toks)):
        v = toks[i][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif depth == 0 and toks[i][0] == "id" and words[i] in ("select", "with"):
            return i
    return None


def _insert_select_checks(toks, schema, params, problems):
    """`INSERT INTO t (c, ...) SELECT ...`: the SELECT is typed on its own, and its columns must fit the target's columns in
    count and type, with NULL only into a nullable column, as for VALUES. Every NOT NULL column with no DEFAULT must be given."""
    sel = _insert_select_at(toks)
    if sel is None:
        return
    words = [v.lower() if k == "id" else v for k, v in toks]
    into = words.index("into")
    if into + 1 >= len(toks) or toks[into + 1][0] != "id" or toks[into + 1][1] not in schema:
        return
    table = toks[into + 1][1]
    cols_def = schema[table]
    names = None
    if into + 2 < len(toks) and toks[into + 2][1] == "(":
        close = _close(toks, into + 2)
        names = [v for _, v in toks[into + 3:close] if v != ","]
    if names is None:
        names = list(cols_def)
    end = _conflict_at(toks) or len(toks)              # the SELECT ends where its ON CONFLICT clause starts
    sel_problems, shape = analyze(" ".join(v for _, v in toks[sel:end]), schema, params, insert_source=True)
    problems.extend(sel_problems)
    if shape is None:
        return
    if len(shape) != len(names):
        problems.append(f"the INSERT gives {len(shape)} value{'s' if len(shape) != 1 else ''} for {len(names)} column"
                        f"{'s' if len(names) != 1 else ''}")
        return
    for name, (_, t, nullable) in zip(names, shape):
        col = cols_def.get(name)
        if col is None:
            continue                              # sqlcheck reports an unknown column
        if t is not None and not compatible(col.type, t):
            problems.append(f"`{table}.{name}` is {col.type} but the SELECT gives {t} for it; select a value of the column's type")
        if nullable and not col.nullable and not col.primary and not _or_ignore(toks):
            problems.append(f"the SELECT may give NULL to `{table}.{name}`, which is NOT NULL")
    given = set(names)
    for name, col in cols_def.items():
        if col.required and name not in given and not _or_ignore(toks):
            problems.append(f"`{table}.{name}` is NOT NULL with no DEFAULT, so the INSERT must give it a value")


def _inline_derived(toks, schema, param_types):
    """Each derived table (`FROM (SELECT ...) AS name`, or a JOIN of one) becomes the table `name`: its columns are the
    SELECT's, typed on their own with the SELECT's own parameters, and the SELECT's names are checked. The rewritten
    tokens, schema, and parameter types go to the rest of the check. Returns (tokens, schema, param_types, problems)."""
    from .sqlcheck import check_sql_text
    problems, out, env = [], [], None
    params_out = [] if param_types is not None else None
    qpos, i, unnamed = 0, 0, 0
    while i < len(toks):
        k, v = toks[i]
        if (k == "id" and v.lower() in ("from", "join") and i + 2 < len(toks) and toks[i + 1][1] == "("
                and toks[i + 2][0] == "id" and toks[i + 2][1].lower() in ("select", "with")):
            close = _close(toks, i + 1)
            body = toks[i + 2:close]
            j = close + 1
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() == "as":
                j += 1
            alias = None
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() not in KEYWORDS:
                alias = toks[j][1]
                j += 1
            if j < len(toks) and toks[j][1] == "(":
                # SQLite does not accept a column list on a subquery: the columns are named in the SELECT
                problems.append("SQLite does not accept a column list after a subquery's name: give the columns their names in the SELECT with AS")
                out.extend(toks[i:_close(toks, j) + 1])
                i = _close(toks, j) + 1
                continue
            nq = sum(1 for _, bv in body if bv == "?")
            body_params = None if param_types is None else list(param_types)[qpos:qpos + nq]
            qpos += nq
            body_text = " ".join(bv for _, bv in body)
            problems.extend(check_sql_text(body_text, schema))
            # an unnamed subquery gets a name nobody can write, as SQLite gives it one: its columns are still visible
            # unqualified, and a name two tables share is ambiguous, as in SQLite
            shown = alias or "the unnamed subquery"
            if alias is None:
                unnamed += 1
                alias = f"moxie_subquery_{unnamed}"
            sel_problems, shape = analyze(body_text, schema, body_params)
            problems.extend(sel_problems)
            if shape is None:
                problems.append(f"the columns of {shown} cannot be worked out, so it cannot be checked")
                out.extend(toks[i:j])
                i = j
                continue
            names = [n for n, _, _ in shape]
            for n in sorted(set(names)):
                if names.count(n) > 1:
                    problems.append(f"two columns of {shown} are both named `{n}`: give one an AS alias")
            if env is None:
                env = copy_schema(schema)
            env[alias] = {n: Column(t, nullable) for n, (_, t, nullable) in zip(names, shape)}
            out.append(toks[i])
            out.append(("id", alias))
            i = j
            continue
        if v == "?":
            if params_out is not None:
                params_out.append(param_types[qpos] if qpos < len(param_types) else None)
            qpos += 1
        out.append(toks[i])
        i += 1
    if env is None:
        return toks, schema, param_types, problems
    return out, env, params_out, problems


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
            if not col.nullable and not col.primary and not _or_ignore(toks):
                problems.append(f"NULL is given for `{table}.{name}`, which is NOT NULL")
        else:
            _column_value(toks, idxs[0], idxs[-1] + 1, table, name, col, ctx, problems)
    given = set(names)
    for name, col in cols_def.items():
        if col.required and name not in given and not _or_ignore(toks):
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
    inside = _subquery_spans(toks)
    end = next((i for i in range(start, len(toks)) if i not in inside and words[i] in ("from", "where", "returning")), len(toks))
    # the SET values can name the FROM tables of an UPDATE ... FROM, so they are in scope, as in SQLite
    used, aliases = _table_refs(toks)
    if not used or any(t not in schema for t in used):
        used, aliases = [table], {table: table}
    ctx = {"used": used, "aliases": aliases, "schema": schema, "param_types": list(param_types),
           "qmark_index": qmark_index or {}}
    _set_items(toks, start, end, table, schema, ctx, problems)


def _set_items(toks, start, end, table, schema, ctx, problems):
    """The `col = value` items of a SET list (from start to end): each value fits its column, and NULL goes only to a
    nullable column or a primary key."""
    words = [v.lower() if k == "id" else v for k, v in toks]
    qmark_index = ctx["qmark_index"]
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


def _upsert_checks(toks, schema, ctx, problems):
    """`INSERT ... ON CONFLICT`: each clause's target must be a PRIMARY KEY or UNIQUE constraint of the table, its WHERE is
    a condition, and its DO UPDATE SET items are checked like an UPDATE's. `excluded.col` is the inserted row, so it has the
    table's column types. Only a last clause may leave out its target."""
    table = toks[_main_insert_table(toks)][1] if _main_insert_table(toks) is not None else None
    if table is None or table not in schema:
        return
    inside = _subquery_spans(toks)
    starts = [i for i, (k, v) in enumerate(toks)
              if i not in inside and k == "id" and v.lower() == "on" and i + 1 < len(toks) and toks[i + 1][1].lower() == "conflict"]
    for n, at in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(toks)
        i = at + 2
        target = None
        if i < len(toks) and toks[i][1] == "(":
            close = _close(toks, i)
            target = tuple(v for _, v in toks[i + 1:close] if v != ",")
            i = close + 1
            for col in target:
                if col not in schema[table]:
                    problems.append(f"unknown column `{col}` in table `{table}`")
            if target and not any(frozenset(target) == frozenset(key) for key in getattr(schema, "unique", {}).get(table, [])):
                problems.append(f"ON CONFLICT ({', '.join(target)}) needs a PRIMARY KEY or UNIQUE constraint on those columns "
                                f"of `{table}` in the schema file (a partial or expression index does not count)")
        if target is None and n + 1 < len(starts):
            problems.append("an ON CONFLICT without a target must be the last ON CONFLICT clause")
        if i < len(toks) and toks[i][1].lower() == "where":
            do = next((j for j in range(i + 1, end) if toks[j][0] == "id" and toks[j][1].lower() == "do"), end)
            _condition_problems(toks, i + 1, do, dict(ctx, aggregates=False), problems)
            i = do
        if i >= end or toks[i][1].lower() != "do":
            continue
        if i + 1 < end and toks[i + 1][1].lower() == "update":
            set_at = i + 2
            if set_at >= end or toks[set_at][1].lower() != "set":
                problems.append("DO UPDATE needs SET")
                continue
            where = next((j for j in range(set_at + 1, end) if toks[j][0] == "id" and toks[j][1].lower() == "where"), end)
            _set_items(toks, set_at + 1, where, table, schema, dict(ctx, used=[table]), problems)
            if where < end:
                _condition_problems(toks, where + 1, end, dict(ctx, aggregates=False), problems)


def _main_insert_table(toks):
    """The index of the table name after the INSERT INTO of the main statement, or None."""
    main = _main(toks)
    if not main or main[0][1].lower() != "insert":
        return None
    offset = len(toks) - len(main)
    for j in range(len(main) - 1):
        if main[j][1].lower() == "into" and main[j + 1][0] == "id":
            return offset + j + 1
    return None


def _union_branches(toks):
    """The token runs of each SELECT joined by UNION [ALL] at the top level of the statement (one run when there is no UNION)."""
    branches, cur, depth, i = [], [], 0, 0
    while i < len(toks):
        k, v = toks[i]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        if depth == 0 and k == "id" and v.lower() in ("union", "intersect", "except"):
            # INTERSECT and EXCEPT are typed as UNION is: the same columns, types, and nullability
            branches.append(cur)
            cur = []
            i += 2 if v.lower() == "union" and i + 1 < len(toks) and toks[i + 1][0] == "id" and toks[i + 1][1].lower() == "all" else 1
            continue
        cur.append(toks[i])
        i += 1
    branches.append(cur)
    return branches


def _union_order_checks(run, names, problems):
    """ORDER BY after a UNION names a result column (by its name, or by its position), not a column of one SELECT."""
    if names is None:
        return
    depth, at = 0, None
    for i, (k, v) in enumerate(run):
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif depth == 0 and k == "id" and v.lower() == "order" and i + 1 < len(run) and run[i + 1][1].lower() == "by":
            at = i + 2
            break
    if at is None:
        return
    end = at
    while end < len(run) and not (run[end][0] == "id" and run[end][1].lower() in ("limit", "offset")):
        end += 1
    items, cur, depth = [], [], 0
    for _, v in run[at:end]:
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        if v == "," and depth == 0:
            items.append(cur)
            cur = []
        else:
            cur.append(v)
    items.append(cur)
    lower = [n.lower() for n in names]
    for item in items:
        words = item[:-1] if item and item[-1].lower() in ("asc", "desc") else item
        if not words:
            continue
        text = " ".join(words)
        if len(words) == 1 and words[0].isdigit():
            if not 1 <= int(words[0]) <= len(names):
                problems.append(f"ORDER BY {words[0]} is out of range: the set operation has {len(names)} columns")
        elif len(words) == 1 and words[0].lower() in lower:
            continue
        else:
            problems.append(f"ORDER BY `{text}` must name a column of the set operation's result ({', '.join(names)}) or give its position")


def _union_shape(shapes, problems):
    """The shape of a UNION from the shapes of its SELECTs: the first SELECT names the columns, each column must have
    compatible types across the SELECTs (Int and Float give Float), and a column is nullable when any SELECT's is."""
    first = shapes[0]
    n = len(first)
    for s in shapes[1:]:
        if len(s) != n:
            problems.append(f"UNION, INTERSECT, and EXCEPT need the same number of columns in each SELECT: the first SELECT has {n} and another has {len(s)}")
            return None
    out = []
    for i, (name, t, nullable) in enumerate(first):
        for s in shapes[1:]:
            _, u, un = s[i]
            if not compatible(t, u):
                problems.append(f"column {i + 1} of a UNION, INTERSECT, or EXCEPT is {t} in the first SELECT but {u} in another: those columns need one type")
                return None
            if t == "Int" and u == "Float":
                t = "Float"
            nullable = nullable or un
        out.append((name, t, nullable))
    return out


def analyze(sql, schema, param_types=None, outer=None, insert_source=False):
    """(problems, shape) for one statement. Unknown tables or columns give no problems here (sqlcheck reports them).
    `outer` holds the enclosing statements' tables, for a subquery's correlated names."""
    toks = tokens(sql)
    if not toks:
        return [], None
    if toks[0][0] == "id" and toks[0][1].lower() == "with":
        return _analyze_with(toks, schema, param_types, outer)
    toks, schema, param_types, dprobs = _inline_derived(toks, schema, param_types)
    branches = _union_branches(toks)
    if len(branches) > 1:
        problems, shapes, pos = list(dprobs), [], 0
        for run in branches:
            count = sum(1 for _, v in run if v == "?")
            part = None if param_types is None else list(param_types)[pos:pos + count]
            pos += count
            p, shape = analyze(" ".join(v for _, v in run), schema, part, outer)
            problems.extend(p)
            shapes.append(shape)
        names = [n for n, _, _ in shapes[0]] if shapes[0] is not None else None
        _union_order_checks(branches[-1], names, problems)
        if any(sh is None for sh in shapes):
            return problems, None
        shape = _union_shape(shapes, problems)
        return problems, shape
    first = toks[0][1].lower() if toks[0][0] == "id" else ""
    used, aliases = _table_refs(toks)
    if not used or any(t not in schema for t in used):
        return list(dprobs), None
    if first == "insert" and _conflict_at(toks) is not None:
        aliases["excluded"] = used[0]
    qmark_index = {}
    n = 0
    for i, (k, v) in enumerate(toks):
        if v == "?":
            qmark_index[i] = n
            n += 1
    params = param_types or []
    merged, merge_problems = _merged_columns(toks, schema)
    ctx = {"used": used, "aliases": aliases, "schema": schema, "param_types": params, "qmark_index": qmark_index,
           "nullable_tables": _nullable_tables(toks), "outer": outer or [], "merged": merged,
           "insert_source": insert_source, "window_defs": _window_defs(toks)}
    problems = list(dprobs) + list(merge_problems)
    if first in ("select", "insert", "update", "delete"):
        problems.extend(_ambiguous_problems(toks, used, aliases, schema, merged))
    for s, e, is_having in _clause_spans(toks):
        _condition_problems(toks, s, e, dict(ctx, aggregates=is_having), problems)
    for a, b in ctx["window_defs"].values():
        try:
            _window_spec_problems(toks, a, b, ctx, problems)
        except _Unknown:
            pass
    _limit_checks(toks, ctx, problems)
    if first == "insert":
        _insert_checks(toks, schema, params, qmark_index, problems)
        _insert_select_checks(toks, schema, params, problems)
        if _conflict_at(toks) is not None:
            _upsert_checks(toks, schema, ctx, problems)
    if first == "update":
        _update_checks(toks, schema, problems, params, qmark_index)
    shape = None
    if first == "select":
        res = _shape(toks, ctx)
        if res is not None:
            shape, extra = res
            problems.extend(extra)
    r = _returning_at(toks) if first in ("insert", "update", "delete") else None
    if r is not None:
        ret = toks[r + 1:]
        for i, (k, v) in enumerate(ret):
            if k == "id" and v.lower() in AGGREGATES and i + 1 < len(ret) and ret[i + 1][1] == "(":
                problems.append(f"{v.upper()} is not allowed in RETURNING: a RETURNING list names one value per changed row")
                return problems, None
        res = _shape(toks, ctx, _split_items(ret))
        if res is not None:
            shape, extra = res
            problems.extend(extra)
    if first == "select" and any(k == "id" and v.lower() == "returning" for k, v in toks):
        problems.append("RETURNING needs INSERT, UPDATE, or DELETE: a SELECT returns rows without it")
    return problems, shape
