"""SQL pipe syntax (`FROM t |> WHERE ... |> SELECT ...`) rewritten into ordinary SQLite SQL.

SQLite has no pipe syntax, so a pipe query is rewritten before anything else sees it: the checker, the typed analysis,
and the SQLite backstop all receive the same standard SQL that SQLite runs. A query with no pipe is returned unchanged.

Rules of the rewrite:
- A pipe query begins with FROM, a parenthesized query, or SELECT. Each `|>` adds one operator.
- Operators that only filter, join, sort, or limit are folded into one SELECT. Operators that change the columns
  (SELECT, EXTEND, AGGREGATE) start a new step, and so does any operator that follows one whose result the SELECT
  cannot express. Each new step is a named common table expression (`moxie_pipe_N`), so a name a later operator uses
  is the name the earlier step made, as pipe syntax requires.
- A pipe query inside parentheses is rewritten the same way, so subqueries and CTE bodies may use pipe syntax too.
- Each `$name` and `${expr}` stays in place and keeps its position among the parameters: the parts are rebuilt in the
  order the rewritten text has them.
"""
import re


class PipeError(Exception):
    """A pipe query the rewrite does not support, or cannot read."""


SUPPORTED = ("WHERE, SELECT, EXTEND, AGGREGATE (with GROUP BY), JOIN, ORDER BY, LIMIT, DISTINCT, "
             "UNION, INTERSECT, EXCEPT, WINDOW, and AS")
_SENTINEL = re.compile(r"__moxie_p(\d+)__")
_LEADING_FROM = re.compile(r"\s*from\b", re.IGNORECASE)
_JOIN = re.compile(r"^((natural|left|right|full|inner|cross|outer)\s+)*join\b", re.IGNORECASE)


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
    for k, ch in enumerate(mask):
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
    depth, cuts, pieces, last = 0, [], [], 0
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


class _Namer:
    def __init__(self):
        self.count = 0

    def next(self):
        self.count += 1
        return f"moxie_pipe_{self.count}"


class _Ctx:
    """The common table expressions a pipe query has made, in order, and the namer that names them."""

    def __init__(self, namer):
        self.namer = namer
        self.ctes = []
        self.names = set()

    def add(self, name, body):
        self.ctes.append((name, body))
        self.names.add(name)

    def wrap(self, step):
        name = self.namer.next()
        self.add(name, step.render())
        return _Select(name)


class _Select:
    """One SELECT being built. `has_proj` is set once the select list is fixed; `closed` once ORDER BY or LIMIT is
    set. A later operator that needs either to be a fresh step wraps the SELECT in a common table expression."""

    def __init__(self, frm):
        self.frm = frm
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
        sel = _Select(base[len(re.match(r"\s*from", base, re.IGNORECASE).group(0)):].strip())
    elif base.startswith("("):
        sel = _Select(base)
    elif re.match(r"select\b", base, re.IGNORECASE):
        name = namer.next()
        ctx.add(name, base)
        sel = _Select(name)
    else:
        raise PipeError("a pipe query must begin with FROM, SELECT, or a parenthesized query")

    for op in ops:
        sel = _apply(op, sel, ctx)

    body = sel.render()
    if not ctx.ctes:
        return body
    return "WITH " + ", ".join(f"{n} AS ({b})" for n, b in ctx.ctes) + " " + body


def _apply(op, sel, ctx):
    """Add one operator to the SELECT, wrapping it first where the operator cannot be folded into it."""
    m = re.match(r"(\w+)", op)
    word = m.group(1).lower() if m else ""
    rest = op[len(word):].strip() if m else op
    if re.match(r"where\b", op, re.IGNORECASE):
        if sel.has_proj or sel.closed or sel.order is not None or sel.distinct:
            sel = ctx.wrap(sel)
        sel.where.append(rest)
    elif _JOIN.match(op):
        if sel.has_proj or sel.closed or sel.order is not None or sel.distinct:
            sel = ctx.wrap(sel)
        sel.frm += " " + op
    elif word == "select":
        if sel.has_proj or sel.closed or sel.order is not None or sel.distinct:
            sel = ctx.wrap(sel)
        sel.select, sel.window = _split_window(rest)
        sel.has_proj = True
    elif word == "extend":
        if sel.has_proj or sel.closed or sel.order is not None or sel.distinct:
            sel = ctx.wrap(sel)
        items, window = _split_window(rest)
        sel.select = f"*, {items}" if sel.select is None else f"{sel.select}, {items}"
        sel.window = window
        sel.has_proj = True
    elif word == "aggregate":
        if sel.has_proj or sel.closed or sel.order is not None or sel.distinct:
            sel = ctx.wrap(sel)
        aggs, groups = _aggregate_parts(rest)
        items, names = [], []
        for item in groups:
            expr, alias = _split_alias(item)
            if alias:
                items.append(f"{expr} AS {alias}")
            else:
                items.append(expr)
            names.append(expr)
        select = ", ".join(items + ([aggs] if aggs else []))
        sel.select, sel.has_proj = select, True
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
        if name in ctx.names or name.lower().startswith("moxie_pipe_"):
            raise PipeError(f"`|> AS {name}` names a step that already exists in this query")
        ctx.add(name, sel.render())
        sel = _Select(name)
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
        raise PipeError("BY NAME, CORRESPONDING, LEFT, RIGHT, FULL, and OUTER are not in SQLite, so they are not supported in a set operator")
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
    return _Select(name)


_OPERATOR_WORDS = {"and", "or", "not", "is", "like", "glob", "in", "between", "case", "when", "then", "else", "escape",
                   "collate", "distinct", "as", "exists", "null", "by"}


def _split_alias(item):
    """(expression, alias) of one GROUP BY item. The alias is written with AS or without it, as in the pipe reference:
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


def pipe_parts(parts):
    """The parts of one sql block, with any pipe syntax rewritten. Parts are strings and ("param", expr) tuples.
    Returns the parts unchanged when the block has no pipe syntax."""
    params = [p for p in parts if isinstance(p, tuple)]
    text, k = "", 0
    for p in parts:
        if isinstance(p, tuple):
            text += f" __moxie_p{k}__ "
            k += 1
        else:
            text += p
    namer = _Namer()
    new, changed = _rewrite(text, namer)
    if not changed:
        return parts
    found = [int(x) for x in _SENTINEL.findall(new)]
    if sorted(found) != list(range(len(params))):
        raise PipeError("a pipe query lost one of its parameters while it was rewritten")
    out, pos = [], 0
    for m in _SENTINEL.finditer(new):
        out.append(new[pos:m.start()])
        out.append(params[int(m.group(1))])
        pos = m.end()
    out.append(new[pos:])
    return [p for p in out if p != ""]
