"""SQL pipe syntax (`FROM t |> WHERE ... |> SELECT ...`) rewritten into ordinary SQLite SQL.

SQLite has no pipe syntax, so a pipe query is rewritten before anything else sees it: the checker, the typed analysis,
and the SQLite backstop all receive the same standard SQL that SQLite runs. A query with no pipe is returned unchanged.

Rules of the rewrite:
- A pipe query begins with FROM, a parenthesized query, or SELECT. Each `|>` adds one operator.
- Operators that only filter, join, sort, or limit are folded into one SELECT. Operators that change the columns
  (SELECT, EXTEND, AGGREGATE, DROP, RENAME, SET, PIVOT) start a new step, and so does any operator that follows one
  whose result the SELECT cannot express. Each new step is a named common table expression (`moxie_pipe_N`), so a name
  a later operator uses is the name the earlier step made, as pipe syntax requires.
- DROP, RENAME, SET, PIVOT, and UNPIVOT need the column names of the query before them. A table's names come from the
  schema file, so a block that needs them is kept as written until the schema is loaded (see resolve_node).
- A pipe query inside parentheses is rewritten the same way, so subqueries and CTE bodies may use pipe syntax too.
- Each `$name` and `${expr}` stays in place and keeps its position among the parameters: the parts are rebuilt in the
  order the rewritten text has them. PIVOT repeats an aggregate's argument for each value, so a parameter in it
  appears once per value, and each occurrence is evaluated when the block runs.
"""
import re


class PipeError(Exception):
    """A pipe query the rewrite does not support, or cannot read."""


class NeedSchema(PipeError):
    """A pipe operator that needs the column names of a table, when no schema is known yet. The parser keeps the block
    as written, and the checker or the runtime rewrites it once the schema is loaded."""


SUPPORTED = ("WHERE, SELECT, EXTEND, AGGREGATE (with GROUP BY), JOIN, ORDER BY, LIMIT, DISTINCT, "
             "UNION, INTERSECT, EXCEPT, WINDOW, AS, DROP, RENAME, SET, PIVOT, and UNPIVOT")
PIVOT_AGGREGATES = {"sum", "min", "max", "avg", "count"}
_SENTINEL = re.compile(r"__moxie_p(\d+)__")
_LEADING_FROM = re.compile(r"\s*from\b", re.IGNORECASE)
_JOIN = re.compile(r"^((natural|left|right|full|inner|cross|outer)\s+)*join\b", re.IGNORECASE)
_OPERATOR_WORDS = {"and", "or", "not", "is", "like", "glob", "in", "between", "case", "when", "then", "else", "escape",
                   "collate", "distinct", "as", "exists", "null", "by"}


def _mask_and_clean(text):
    """Two strings the length of `text`: `mask`, where string contents are `x` and comments are spaces, and `clean`,
    the text with its comments replaced by spaces. Searches run on the mask; text is taken from `clean`."""
    mask, clean = list(text), list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"":
            j = i + 1
            while j < n:
                if text[j] == c:
                    if j + 1 < n and text[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            for k in range(i + 1, min(j, n)):
                mask[k] = "x"
            i = j + 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                mask[k] = clean[k] = " "
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                mask[k] = clean[k] = " "
            i = j
        else:
            i += 1
    return "".join(mask), "".join(clean)


def _top_level(mask, pattern):
    """Matches of `pattern` in `mask` outside every parenthesis, as (start, end) pairs."""
    depth, marks = 0, []
    for ch in mask:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        marks.append(depth)
    return [(m.start(), m.end()) for m in re.finditer(pattern, mask, re.IGNORECASE)
            if marks[m.start()] == 0]


def _groups(mask):
    """(open, close) positions of each parenthesized group outside every other group."""
    out, stack = [], []
    for k, ch in enumerate(mask):
        if ch == "(":
            stack.append(k)
        elif ch == ")" and stack:
            o = stack.pop()
            if not stack:
                out.append((o, k))
    return out


def _split_top(text, mask, sep):
    """Pieces of `text` split at each `sep` character outside parentheses."""
    depth, pieces, last = 0, [], 0
    for k, ch in enumerate(mask):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == sep and depth == 0:
            pieces.append(text[last:k])
            last = k + 1
    pieces.append(text[last:])
    return [p.strip() for p in pieces]


def _split_alias(item):
    """(expression, alias) of one item. The alias is written with AS or without it, as in the pipe reference:
    `name who` and `name AS who` both name the column `who`. A word that continues an expression (`age + 1`,
    `a AND b`) is not an alias."""
    mask, _ = _mask_and_clean(item)
    at = [s for s, _ in _top_level(mask, r"\s+as\s+")]
    if at:
        expr = item[:at[-1]].strip()
        alias = re.sub(r"^as\s+", "", item[at[-1]:].strip(), flags=re.IGNORECASE).strip()
        return expr, alias
    m = re.match(r"^(.*[\w\)'\"])\s+([A-Za-z_]\w*)$", item, re.DOTALL)
    if m and m.group(1).split()[-1].lower() not in _OPERATOR_WORDS:
        return m.group(1).strip(), m.group(2)
    return item.strip(), None


def _name_of(item):
    """The output column name of one item: its alias, or its own name when it is a plain column. None when neither."""
    expr, alias = _split_alias(item)
    if alias:
        return alias
    m = re.fullmatch(r"(?:\w+\.)?(\w+)", expr)
    return m.group(1) if m else None


def _names(list_text, source):
    """The output column names of a select list, with `*` expanded from `source` (the names before it). None when a
    name cannot be known, as for `*` with no source, `t.*`, or an expression with no alias."""
    mask, clean = _mask_and_clean(list_text)
    names = []
    for item in _split_top(clean, mask, ","):
        if item == "*":
            if source is None:
                return None
            names += source
        elif re.fullmatch(r"\w+\.\*", item):
            return None
        else:
            name = _name_of(item)
            if name is None:
                return None
            names.append(name)
    return names


def _table_cols(schema, name):
    """The column names of a table in the schema, in declaration order. None when there is no schema or no such table."""
    if schema is None:
        return None
    for table in schema:
        if table.lower() == name.lower():
            return list(schema[table].keys())
    return None


def _select_cols(base):
    """The output column names of a whole SELECT, as its select list gives them."""
    mask, clean = _mask_and_clean(base)
    m = re.match(r"select\s+(?:distinct\s+)?", clean, re.IGNORECASE)
    found = _top_level(mask, r"\bfrom\b")
    end = found[0][0] if found else len(clean)
    return _names(clean[m.end():end].strip(), None)


def _with_cols(base):
    """The output column names of a WITH query: those of its main SELECT, when they are plain."""
    mask, clean = _mask_and_clean(base)
    found = _top_level(mask, r"\bselect\b")
    if not found:
        return None
    s, _ = found[-1]
    return _select_cols(clean[s:])


def _joined_cols(op, left, schema):
    """The columns after a JOIN: the left columns, then the joined table's. None when either is not known, and for
    NATURAL and USING joins, which merge columns."""
    mask, _ = _mask_and_clean(op)
    if left is None or re.search(r"\b(natural|using)\b", mask, re.IGNORECASE):
        return None
    m = re.match(r"^((natural|left|right|full|inner|cross|outer)\s+)*join\s+(\w+)", op, re.IGNORECASE)
    if not m:
        return None
    right = _table_cols(schema, m.group(3))
    return None if right is None else left + right


class _Namer:
    def __init__(self, schema=None):
        self.count = 0
        self.schema = schema

    def next(self):
        self.count += 1
        return f"moxie_pipe_{self.count}"


class _Ctx:
    """The common table expressions a pipe query has made, in order, and the namer that names them."""

    def __init__(self, namer):
        self.namer = namer
        self.schema = namer.schema
        self.ctes = []
        self.names = set()

    def claim(self, name):
        if name in self.names or name.lower().startswith("moxie_pipe_"):
            raise PipeError(f"`{name}` names a step that already exists in this query")
        self.names.add(name)

    def add(self, name, body):
        self.ctes.append((name, body))
        self.names.add(name)

    def wrap(self, step, name=None):
        if name is None:
            name = self.namer.next()
        else:
            self.claim(name)
        self.add(name, step.render())
        return _Select(name, step.cols)


class _Select:
    """One SELECT being built. `has_proj` is set once the select list is fixed; `closed` once LIMIT is set; `cols` is
    the output column names, or None when they are not known. A later operator that needs the SELECT to stop
    folding (see _blocked) wraps it in a common table expression."""

    def __init__(self, frm, cols=None):
        self.frm = frm
        self.cols = cols
        self.select = None
        self.where = []
        self.group = None
        self.order = None
        self.limit = None
        self.has_proj = False
        self.closed = False
        self.distinct = False
        self.window = None

    def render(self):
        out = ["SELECT DISTINCT" if self.distinct else "SELECT", self.select or "*", "FROM", self.frm]
        if self.where:
            out += ["WHERE", " AND ".join(f"({w})" for w in self.where)]
        if self.group:
            out += ["GROUP BY", ", ".join(self.group)]
        if self.window:
            out += ["WINDOW", self.window]
        if self.order:
            out += ["ORDER BY", self.order]
        if self.limit:
            out += ["LIMIT", self.limit]
        return " ".join(out)


def _blocked(sel):
    """True when an operator that filters or joins cannot fold into this SELECT, because the SELECT already projects,
    sorts, limits, or removes duplicates."""
    return sel.has_proj or sel.closed or sel.order is not None or sel.distinct


def _rewrite(text, namer):
    """(text, changed). Pipe queries inside parentheses are rewritten first, then this level."""
    mask, _ = _mask_and_clean(text)
    pieces, pos, changed = [], 0, False
    for o, c in _groups(mask):
        inner, ch = _rewrite(text[o + 1:c], namer)
        changed = changed or ch
        pieces += [text[pos:o + 1], inner]
        pos = c
    pieces.append(text[pos:])
    if changed:
        text = "".join(pieces)
        mask, _ = _mask_and_clean(text)
    if "|>" in mask or _LEADING_FROM.match(mask):
        return _pipe(text, namer), True
    return text, changed


def _pipe(text, namer):
    mask, clean = _mask_and_clean(text)
    bounds = [0] + [e for _, e in _top_level(mask, r"\|>")]
    marks = [s for s, _ in _top_level(mask, r"\|>")]
    segments = []
    for k, start in enumerate(bounds):
        end = marks[k] if k < len(marks) else len(clean)
        segments.append(clean[start:end].strip())
    base, ops = segments[0], segments[1:]
    ctx = _Ctx(namer)
    if not base:
        raise PipeError("a pipe query needs a query before its first `|>`")
    if _LEADING_FROM.match(base):
        frm = base[len(re.match(r"\s*from", base, re.IGNORECASE).group(0)):].strip()
        m = re.fullmatch(r"(\w+)(?:\s+(?:as\s+)?\w+)?", frm, re.IGNORECASE)
        sel = _Select(frm, _table_cols(ctx.schema, m.group(1)) if m else None)
    elif base.startswith("("):
        sel = _Select(base, None)
    elif re.match(r"with\b", base, re.IGNORECASE):
        sel = _Select(f"({base})", _with_cols(base))
    elif re.match(r"select\b", base, re.IGNORECASE):
        name = namer.next()
        ctx.add(name, base)
        sel = _Select(name, _select_cols(base))
    else:
        raise PipeError("a pipe query must begin with FROM, SELECT, or a parenthesized query")

    for op in ops:
        sel = _apply(op, sel, ctx)

    body = sel.render()
    if not ctx.ctes:
        return body
    return "WITH " + ", ".join(f"{n} AS ({b})" for n, b in ctx.ctes) + " " + body


def _cols_for(sel, ctx, op):
    """The column names of the query before a schema-dependent operator. Without a schema, the block waits for one."""
    if sel.cols is not None:
        return sel.cols
    if ctx.schema is None:
        raise NeedSchema(f"`|> {op}` needs the column names of the table it reads. Those come from the schema file named "
                         f"in [database] in Moxie.toml, and there is none")
    raise PipeError(f"`|> {op}` needs the column names of the query before it, and they are not known here. Name the "
                    f"columns with SELECT before `|> {op}`")


def _project(sel, ctx, select_text, cols):
    """A new select list over the query before it. The step before is wrapped first if it cannot be folded into."""
    if _blocked(sel):
        sel = ctx.wrap(sel)
    sel.select, sel.window, sel.has_proj, sel.cols = select_text, None, True, cols
    return sel


def _column(text, op):
    if not re.fullmatch(r"\w+", text):
        raise PipeError(f"`|> {op}` takes plain column names, not `{text}`")
    return text


def _paren_arg(rest, op):
    """(inside, after) of an operator whose clause is in parentheses, as `(...) alias`."""
    if not rest.startswith("("):
        raise PipeError(f"`|> {op}` needs its clause in parentheses")
    rmask, rclean = _mask_and_clean(rest)
    close = next((c for o, c in _groups(rmask) if o == 0), None)
    if close is None:
        raise PipeError(f"`|> {op}` has a parenthesis that is never closed")
    return rclean[1:close], rclean[close + 1:].strip()


def _trailing_alias(after, op):
    if not after:
        return None
    m = re.fullmatch(r"(?:as\s+)?(\w+)", after, re.IGNORECASE)
    if not m:
        raise PipeError(f"`|> {op}` has text after its clause that is not a name")
    return m.group(1)


def _literal_name(value):
    """The name a PIVOT value gives its column when it has no alias: the text of a string, or the number itself."""
    m = re.fullmatch(r"'((?:[^']|'')*)'", value)
    if m:
        return m.group(1).replace("''", "'")
    if re.fullmatch(r"-?\d+(\.\d+)?", value):
        return value
    raise PipeError(f"give `{value}` a name in the PIVOT list, such as `{value} AS name`")


def _quoted(name):
    return '"' + name.replace('"', '""') + '"'


def _apply(op, sel, ctx):
    """Add one operator to the SELECT, wrapping it first where the operator cannot be folded into it."""
    m = re.match(r"(\w+)", op)
    word = m.group(1).lower() if m else ""
    rest = op[len(word):].strip() if m else op
    rmask, _ = _mask_and_clean(rest)
    if re.match(r"where\b", op, re.IGNORECASE):
        if _blocked(sel):
            sel = ctx.wrap(sel)
        sel.where.append(rest)
    elif _JOIN.match(op):
        if _blocked(sel):
            sel = ctx.wrap(sel)
        sel.frm += " " + op
        sel.cols = _joined_cols(op, sel.cols, ctx.schema)
    elif word == "select":
        if _blocked(sel):
            sel = ctx.wrap(sel)
        items, window = _split_window(rest)
        sel.cols = _names(items, sel.cols)
        sel.select, sel.window, sel.has_proj = items, window, True
    elif word == "extend":
        if _blocked(sel):
            sel = ctx.wrap(sel)
        items, window = _split_window(rest)
        added = _names(items, None)
        sel.cols = sel.cols + added if (sel.cols is not None and added is not None) else None
        sel.select = f"*, {items}" if sel.select is None else f"{sel.select}, {items}"
        sel.window = window
        sel.has_proj = True
    elif word == "aggregate":
        if _blocked(sel):
            sel = ctx.wrap(sel)
        aggs, groups = _aggregate_parts(rest)
        items, names = [], []
        for item in groups:
            expr, alias = _split_alias(item)
            items.append(f"{expr} AS {alias}" if alias else expr)
            names.append(expr)
        group_cols = [_name_of(item) for item in groups]
        agg_cols = _names(aggs, None) if aggs else []
        sel.cols = group_cols + agg_cols if (None not in group_cols and agg_cols is not None) else None
        sel.select = ", ".join(items + ([aggs] if aggs else []))
        sel.has_proj = True
        sel.group = names or None
    elif word == "order" and re.match(r"order\s+by\b", op, re.IGNORECASE):
        if sel.closed or sel.order is not None:
            sel = ctx.wrap(sel)
        sel.order = re.sub(r"^order\s+by\s*", "", op, flags=re.IGNORECASE)
    elif word == "limit":
        if sel.closed:
            sel = ctx.wrap(sel)
        sel.limit = rest
        sel.closed = True
    elif word == "distinct" and op.strip().lower() == "distinct":
        if sel.closed or sel.order is not None:
            sel = ctx.wrap(sel)
        sel.distinct = True
    elif word in ("union", "intersect", "except"):
        sel = _set_operator(op, word, sel, ctx)
    elif word == "as":
        name = rest.strip()
        if not re.fullmatch(r"[A-Za-z_]\w*", name):
            raise PipeError("`|> AS` needs a name, such as `|> AS p`")
        sel = ctx.wrap(sel, name)
    elif word == "drop":
        cols = _cols_for(sel, ctx, "DROP")
        drops = [_column(x, "DROP") for x in _split_top(rest, rmask, ",")]
        for d in drops:
            if d not in cols:
                raise PipeError(f"`|> DROP {d}`: the query has no column `{d}`")
        kept = [c for c in cols if c not in drops]
        if not kept:
            raise PipeError("`|> DROP` cannot drop every column")
        sel = _project(sel, ctx, ", ".join(kept), kept)
    elif word == "rename":
        cols = _cols_for(sel, ctx, "RENAME")
        pairs = {}
        for piece in _split_top(rest, rmask, ","):
            pm = re.fullmatch(r"(\w+)\s+(?:as\s+)?(\w+)", piece, re.IGNORECASE)
            if not pm:
                raise PipeError("`|> RENAME` takes `old AS new` pairs, such as `|> RENAME name AS who`")
            if pm.group(1) not in cols:
                raise PipeError(f"`|> RENAME {pm.group(1)}`: the query has no column `{pm.group(1)}`")
            pairs[pm.group(1)] = pm.group(2)
        new_cols = [pairs.get(c, c) for c in cols]
        if len(set(new_cols)) != len(new_cols):
            raise PipeError("`|> RENAME` would give two columns the same name")
        items = [f"{c} AS {pairs[c]}" if c in pairs else c for c in cols]
        sel = _project(sel, ctx, ", ".join(items), new_cols)
    elif word == "set":
        cols = _cols_for(sel, ctx, "SET")
        sets = {}
        for piece in _split_top(rest, rmask, ","):
            sm = re.fullmatch(r"(\w+)\s*=\s*(.+)", piece, re.DOTALL)
            if not sm:
                raise PipeError("`|> SET` takes `column = expression` pairs")
            if sm.group(1) not in cols:
                raise PipeError(f"`|> SET {sm.group(1)}`: the query has no column `{sm.group(1)}`")
            sets[sm.group(1)] = sm.group(2).strip()
        items = [f"{sets[c]} AS {c}" if c in sets else c for c in cols]
        sel = _project(sel, ctx, ", ".join(items), list(cols))
    elif word == "unpivot":
        inner, after = _paren_arg(rest, "UNPIVOT")
        alias = _trailing_alias(after, "UNPIVOT")
        um = re.fullmatch(r"\s*(\w+)\s+for\s+(\w+)\s+in\s*\((.*)\)\s*", inner, re.IGNORECASE | re.DOTALL)
        if not um:
            raise PipeError("`|> UNPIVOT` takes `(values FOR name IN (column, ...))`")
        vcol, ncol = um.group(1), um.group(2)
        targets = [_column(x.strip(), "UNPIVOT") for x in um.group(3).split(",")]
        cols = _cols_for(sel, ctx, "UNPIVOT")
        for t in targets:
            if t not in cols:
                raise PipeError(f"`|> UNPIVOT {t}`: the query has no column `{t}`")
        others = [c for c in cols if c not in targets]
        if vcol in others or ncol in others or vcol == ncol:
            raise PipeError("`|> UNPIVOT` would give a column the name of one it keeps")
        src = ctx.wrap(sel)
        lead = "".join(f"{c}, " for c in others)
        body = " UNION ALL ".join(
            f"SELECT {lead}'{t}' AS {ncol}, {t} AS {vcol} FROM {src.frm} WHERE {t} IS NOT NULL" for t in targets)
        if alias:
            ctx.claim(alias)
            name = alias
        else:
            name = ctx.namer.next()
        ctx.add(name, body)
        sel = _Select(name, others + [ncol, vcol])
    elif word == "pivot":
        inner, after = _paren_arg(rest, "PIVOT")
        alias = _trailing_alias(after, "PIVOT")
        pm = re.fullmatch(r"\s*(.+?)\s+for\s+(\w+)\s+in\s*\((.*)\)\s*", inner, re.IGNORECASE | re.DOTALL)
        if not pm:
            raise PipeError("`|> PIVOT` takes `(aggregate FOR column IN (value, ...))`")
        agg_text, icol, values_text = pm.group(1), pm.group(2), pm.group(3)
        agg_expr, prefix = _split_alias(agg_text)
        fm = re.fullmatch(r"(\w+)\s*\((.*)\)", agg_expr.strip(), re.DOTALL)
        if not fm or fm.group(1).lower() not in PIVOT_AGGREGATES:
            raise PipeError("`|> PIVOT` takes an aggregate such as SUM(x), COUNT(*), or MAX(x)")
        func, arg = fm.group(1).upper(), fm.group(2).strip()
        if arg.lower().startswith("distinct"):
            raise PipeError("DISTINCT in a PIVOT aggregate is not supported")
        if arg == "*":
            if func != "COUNT":
                raise PipeError(f"`{func}(*)` is not an aggregate: only COUNT takes *")
            term = "1"
        else:
            term = f"({arg})"
        cols = _cols_for(sel, ctx, "PIVOT")
        if icol not in cols:
            raise PipeError(f"`|> PIVOT`: the query has no column `{icol}`")
        arg_words = set(re.findall(r"\b\w+\b", arg))
        groups = [c for c in cols if c != icol and c not in arg_words]
        src = ctx.wrap(sel)
        items, names = list(groups), []
        vmask, vclean = _mask_and_clean(values_text)
        for piece in _split_top(vclean, vmask, ","):
            value, pivot = _split_alias(piece)
            if value.upper() == "NULL":
                raise PipeError("`|> PIVOT` cannot match NULL")
            pivot_name = pivot if pivot is not None else _literal_name(value)
            full = f"{prefix}_{pivot_name}" if prefix else pivot_name
            names.append(full)
            items.append(f"{func}(CASE WHEN {icol} = {value} THEN {term} END) AS {_quoted(full)}")
        if len(set(groups + names)) != len(groups) + len(names):
            raise PipeError("`|> PIVOT` would give two columns the same name")
        new = _Select(src.frm, groups + names)
        new.select, new.has_proj, new.group = ", ".join(items), True, groups or None
        sel = ctx.wrap(new, alias) if alias else new
    elif word == "call":
        raise PipeError("`|> CALL` is not supported: it passes the query to a table-valued function, and SQLite has none "
                        "that takes a query this way (moxie also refuses SQLite's JSON table functions)")
    else:
        raise PipeError(f"`|> {word.upper() or op}` is not in SQL pipes yet. Supported: {SUPPORTED}")
    return sel


def _split_window(rest):
    """(select or extend items, WINDOW clause body or None). The WINDOW clause follows the items in a pipe operator,
    but SQL puts it after GROUP BY, so it is kept apart."""
    mask, clean = _mask_and_clean(rest)
    found = _top_level(mask, r"\bwindow\b")
    if not found:
        return clean.strip(), None
    s, e = found[0]
    return clean[:s].strip(), clean[e:].strip()


def _set_operator(op, word, sel, ctx):
    """`|> UNION ALL (query), (query)`, `|> UNION DISTINCT (...)`, `|> INTERSECT DISTINCT (...)`, `|> EXCEPT DISTINCT (...)`.
    The step before it becomes a common table expression, and each query after it is a derived table."""
    m = re.match(r"(union|intersect|except)\s+(all|distinct)\b\s*", op, re.IGNORECASE)
    if not m:
        raise PipeError(f"`|> {word.upper()}` needs ALL or DISTINCT, such as `|> {word.upper()} DISTINCT (query)`")
    kind, mod = m.group(1).lower(), m.group(2).lower()
    if kind != "union" and mod == "all":
        raise PipeError(f"`|> {kind.upper()} ALL` is not in SQLite. Use `|> {kind.upper()} DISTINCT`")
    rest = op[m.end():]
    rest_mask, rest_clean = _mask_and_clean(rest)
    if re.search(r"\b(by\s+name|corresponding|left|right|full|outer)\b", rest_mask, re.IGNORECASE):
        raise PipeError("BY NAME, CORRESPONDING, LEFT, RIGHT, FULL, and OUTER are not in SQLite, so they are not "
                        "supported in a set operator")
    queries = []
    for piece in _split_top(rest_clean, rest_mask, ","):
        if not (piece.startswith("(") and piece.endswith(")")):
            raise PipeError(f"the query after `|> {kind.upper()}` must be in parentheses")
        queries.append(piece[1:-1])
    sql_op = {"union": "UNION ALL" if mod == "all" else "UNION", "intersect": "INTERSECT", "except": "EXCEPT"}[kind]
    left = ctx.wrap(sel)
    body = f"SELECT * FROM {left.frm}" + "".join(f" {sql_op} SELECT * FROM ({q})" for q in queries)
    name = ctx.namer.next()
    ctx.add(name, body)
    return _Select(name, left.cols)


def _aggregate_parts(rest):
    """(aggregate list, group items) of an AGGREGATE operator's text."""
    mask, clean = _mask_and_clean(rest)
    found = _top_level(mask, r"\bgroup\s+by\b")
    if not found:
        return clean.strip(), []
    s, e = found[0]
    aggs = clean[:s].strip()
    group_text = clean[e:].strip()
    return aggs, _split_top(group_text, _mask_and_clean(group_text)[0], ",")


def pipe_parts(parts, schema=None):
    """The parts of one sql block, with any pipe syntax rewritten. Parts are strings and ("param", expr) tuples.
    Returns the parts unchanged when the block has no pipe syntax. `schema` is the checked schema, or None."""
    params = [p for p in parts if isinstance(p, tuple)]
    text, k = "", 0
    for p in parts:
        if isinstance(p, tuple):
            text += f" __moxie_p{k}__ "
            k += 1
        else:
            text += p
    namer = _Namer(schema)
    new, changed = _rewrite(text, namer)
    if not changed:
        return parts
    found = {int(x) for x in _SENTINEL.findall(new)}
    if not found == set(range(len(params))):
        raise PipeError("a pipe query lost one of its parameters while it was rewritten")
    out, pos = [], 0
    for m in _SENTINEL.finditer(new):
        out.append(new[pos:m.start()])
        out.append(params[int(m.group(1))])
        pos = m.end()
    out.append(new[pos:])
    return [p for p in out if p != ""]


def resolve_node(node, schema):
    """Rewrite a `sql` block that was kept for its schema. Returns the message of a pipe error, or None. A block
    with no pending pipe syntax is left alone."""
    if not getattr(node, "pipe_pending", False):
        return None
    try:
        node.parts = pipe_parts(node.parts, schema)
    except PipeError as e:
        return str(e)
    node.pipe_pending = False
    return None
