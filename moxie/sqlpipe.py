"""SQL pipe syntax (`FROM t |> WHERE ... |> SELECT ...`) rewritten into ordinary SQLite SQL.

SQLite has no pipe syntax, so a pipe query is rewritten before anything else sees it: the checker, the typed analysis,
and the SQLite backstop all receive the same standard SQL that SQLite runs. A query with no pipe is returned unchanged.

Rules of the rewrite:
- A pipe query begins with FROM, WITH, SELECT, or a parenthesized query. Each `|>` adds one operator.
- Operators that filter, join, sort, or limit fold into one SELECT where SQL allows it. Operators that change the
  columns (SELECT, EXTEND, AGGREGATE, DROP, RENAME, SET, PIVOT) start a new select list, and an operator that SQL cannot
  express in the same SELECT starts a new step. Each new step is a named common table expression (`moxie_pipe_N`).
- Every column remembers the table alias it came from, so a later operator can name it as `t.col`. AS gives every
  column of the query one alias, as pipe syntax does.
- A pipe query inside parentheses is rewritten the same way, so subqueries and CTE bodies may use pipe syntax too.
- DROP, RENAME, SET, PIVOT, and UNPIVOT need the column names of the query before them. A table's names come from the
  schema file, so a block that needs them is kept as written until the schema is loaded (see resolve_node).
- Each `$name` and `${expr}` stays in place and keeps its position among the parameters. The parts are rebuilt in the
  order the rewritten text has them, and `param_src` records the order the pipe text had them in, which is the order
  they are evaluated in. PIVOT repeats an aggregate's argument for each value, so a parameter in it appears once per
  value.
"""
import re


class PipeError(Exception):
    """A pipe query the rewrite does not support, or cannot read. `line` is the physical line of the operator that
    failed (or of the block, when no operator did), or None until the caller knows it."""

    def __init__(self, msg, line=None):
        super().__init__(msg)
        self.line = line


class NeedSchema(PipeError):
    """A pipe operator that needs the column names of a table, when no schema is known yet. The parser keeps the block
    as written, and the checker or the runtime rewrites it once the schema is loaded."""


SUPPORTED = ("WHERE, SELECT, EXTEND, AGGREGATE, JOIN, ORDER BY, LIMIT, DISTINCT, UNION, INTERSECT, EXCEPT, AS, "
             "DROP, RENAME, SET, PIVOT, and UNPIVOT")
SQLITE_AGGREGATES = {"avg", "count", "group_concat", "max", "min", "sum", "total"}
_SENTINEL = re.compile(r"__moxie_p(\d+)__")
_LEADING_FROM = re.compile(r"\s*from\b", re.IGNORECASE)
_JOIN_HEAD = re.compile(r"^((?:natural|left|right|full|inner|cross|outer)\s+)*join\s+", re.IGNORECASE)
_NOT_ALIAS = r"(?!(?:on|using|natural|left|right|full|inner|cross|outer|join|where|group|order|limit|window)\b)"
_OPERATOR_WORDS = {"and", "or", "not", "is", "like", "glob", "in", "between", "case", "when", "then", "else", "escape",
                   "collate", "distinct", "as", "exists", "null", "by"}
_SQL_WORDS = {"and", "or", "not", "is", "null", "like", "glob", "in", "between", "case", "when", "then", "else", "end",
              "escape", "collate", "asc", "desc", "cast", "as", "distinct", "exists", "true", "false", "nulls", "first",
              "last", "from", "select", "where", "by", "on", "using", "order", "group", "having", "limit", "offset"}


def _mask_and_clean(text):
    """Two strings the length of `text`: `mask`, where string contents are `#` and comments are spaces, and `clean`,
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
                mask[k] = "#"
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


def _items(text):
    """The comma-separated items of a list, as written."""
    mask, clean = _mask_and_clean(text)
    return _split_top(clean, mask, ",")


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


def _identity_name(item):
    """The column name of an item that is a plain column (`c` or `t.c`) under its own name, else None."""
    expr, alias = _split_alias(item)
    m = re.fullmatch(r"(?:\w+\.)?(\w+)", expr)
    if m and (alias is None or alias == m.group(1)):
        return m.group(1)
    return None


def _name_of(item):
    """The output column name of one item: its alias, or its own name when it is a plain column. None when neither."""
    expr, alias = _split_alias(item)
    if alias:
        return alias
    m = re.fullmatch(r"(?:\w+\.)?(\w+)", expr)
    return m.group(1) if m else None


def _source_cols(sources, alias):
    for a, cols in sources:
        if a is not None and a.lower() == alias.lower():
            return cols
    return None


def _names(list_text, source, sources=()):
    """The output column names of a select list. `*` is expanded from `source` (the names before it) and `t.*` from
    the table `t`. None when a name cannot be known: `*` with no source, or an expression with no alias."""
    names = []
    for item in _items(list_text):
        if item == "*":
            if source is None:
                return None
            names += source
            continue
        tm = re.fullmatch(r"(\w+)\.\*", item)
        if tm:
            cols = _source_cols(sources, tm.group(1))
            if cols is None:
                return None
            names += cols
            continue
        name = _name_of(item)
        if name is None:
            return None
        names.append(name)
    return names


def _refs(text):
    """The lower-case column names a condition refers to: the words that are not keywords, not functions (followed
    by a parenthesis), and not table names (followed by a dot)."""
    mask, _ = _mask_and_clean(text)
    out = set()
    for m in re.finditer(r"(?<!\w)([A-Za-z_]\w*)(?!\w)(?!\s*\()(?!\s*\.)", mask):
        if m.group(1).lower() not in _SQL_WORDS:
            out.add(m.group(1).lower())
    return out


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


def _query_cols(inner):
    """The output column names of a query that is already standard SQL, or None."""
    text = inner.strip()
    if re.match(r"select\b", text, re.IGNORECASE):
        return _select_cols(text)
    if re.match(r"with\b", text, re.IGNORECASE):
        return _with_cols(text)
    return None


def _parse_item(text):
    """(kind, target, alias, rest) of a FROM or JOIN item: a table name, or a parenthesized query, then an optional
    alias, then whatever follows (ON, USING, or nothing)."""
    text = text.strip()
    mask, clean = _mask_and_clean(text)
    if text.startswith("("):
        close = next((c for o, c in _groups(mask) if o == 0), None)
        if close is None:
            raise PipeError("a parenthesis in a FROM or JOIN is never closed")
        inner = clean[1:close]
        after = clean[close + 1:]
        m = re.match(rf"\s*(?:as\s+)?{_NOT_ALIAS}(\"[^\"]*\"|\w+)", after, re.IGNORECASE)
        alias = m.group(1) if m else None
        return "query", inner, alias, after[m.end():] if m else after
    m = re.match(rf"(\w+)(?:\s+(?:as\s+)?{_NOT_ALIAS}(\"[^\"]*\"|\w+))?", clean, re.IGNORECASE)
    if not m:
        raise PipeError(f"cannot read the table in `{text}`")
    return "table", m.group(1), m.group(2), clean[m.end():]


def _item_cols(kind, target, schema):
    """(name, columns) of a FROM or JOIN item: the table's name and columns, or None for a query's name."""
    if kind == "table":
        return target, _table_cols(schema, target)
    return None, _query_cols(target)


class _Namer:
    def __init__(self, schema=None, base=1):
        self.count = 0
        self.schema = schema
        self.base = base      # the physical line of the block's first line

    def next(self):
        self.count += 1
        return f"moxie_pipe_{self.count}"


class _Ctx:
    """The common table expressions a pipe query has made, in order, and the namer that names them."""

    def __init__(self, namer):
        self.namer = namer
        self.schema = namer.schema
        self.ctes = []

    def add(self, name, body):
        self.ctes.append((name, body))

    def wrap(self, step, alias=None):
        """Make `step` a common table expression. A step that reads one table keeps that table's alias, and `alias`
        replaces it, since AS gives every column one alias. A step over several tables keeps each column's table in
        `unqual`, so `t.col` written after the wrap can be rewritten to the bare name the expression exposes. Repeated
        names are renamed in the expression's select list, so it can hold them all."""
        if alias is None and len(step.sources) == 1:
            alias = step.sources[0][0]
        if alias is None and step.cols is not None and step.colquals is not None and len(step.colquals) == len(step.cols):
            users = list(step.orig) if step.orig is not None else list(step.cols)
            out = _unique_names(step.cols)
            if out != list(step.cols) or any(u != o for u, o in zip(out, users)):
                step = _renamed(step, out)
            name = self.namer.next()
            self.add(name, step.render())
            new = _Select(name, out, base=name)
            new.colquals = list(step.colquals)
            new.orig = users
            for q, u, c in zip(step.colquals, out, users):
                if q is not None:
                    new.unqual.setdefault(q.lower(), []).append(u)
                    new.uniq[(q.lower(), c.lower())] = u
            counts = {}
            for c in users:
                counts[c.lower()] = counts.get(c.lower(), 0) + 1
            new.dups = {c for c, k in counts.items() if k > 1}
            if any(u != o for u, o in zip(out, users)):
                new.restore = list(zip(out, users))
            return new
        name = self.namer.next()
        self.add(name, step.render())
        new = _Select(name, step.cols, base=name)
        if alias is not None:
            new.frm = f"{name} AS {alias}"
            new.sources = [(alias, step.cols)]
            new.colquals = [alias] * len(step.cols) if step.cols is not None else None
        return new


def _renamed(step, out):
    """A copy of `step` whose select list gives each column the name in `out`. A step that selects everything names
    its columns from the FROM, and a step with a select list keeps its items and gives each one the new name."""
    import copy
    st = copy.copy(step)
    if step.select in (None, "*"):
        items = []
        for q, c, u in zip(step.colquals, step.cols, out):
            if q is not None and q.lower() in step.unqual:
                prefix = _pre(step)
            else:
                prefix = f"{q}." if q is not None else ""
            items.append(f"{prefix}{c} AS {u}")
        st.select = ", ".join(items)
    else:
        parts = _items(step.select)
        st.select = ", ".join(f"{_split_alias(i)[0]} AS {u}" for i, u in zip(parts, out))
    return st


def _unique_names(cols):
    """The names with each repeat renamed (`id`, `id_2`, ...) so that a common table expression can hold them all. The
    first of each name keeps it, and no new name matches a name already there."""
    taken = {c.lower() for c in cols}
    seen, out = set(), []
    for c in cols:
        lc = c.lower()
        if lc not in seen:
            seen.add(lc)
            out.append(c)
            continue
        k = 2
        while f"{c}_{k}".lower() in taken:
            k += 1
        name = f"{c}_{k}"
        taken.add(name.lower())
        out.append(name)
    return out


class _Select:
    """One SELECT being built. `cols` are the output column names, `colquals` the table alias of each (or None), and
    `sources` the (alias, columns) of each table the FROM reads by name. `computed` holds the lower-case names of the
    columns that are not a plain column of the FROM. `base` is the one table this FROM reads, if any, so that AS can
    rename it in place. `has_proj` is set once the select list is fixed; `closed` once LIMIT is set."""

    def __init__(self, frm, cols=None, sources=None, base=None, colquals=None):
        self.frm = frm
        self.cols = cols
        self.colquals = colquals if colquals is not None or cols is None else [None] * len(cols)
        self.sources = list(sources or [])
        self.base = base
        self.joined = False
        self.computed = set()
        self.select = None
        self.where = []
        self.group = None
        self.order = None
        self.limit = None
        self.has_proj = False
        self.closed = False
        self.distinct = False
        self.window = None
        self.unqual = {}   # qualifier -> columns, for a FROM that is a common table expression
        self.dups = set()  # lower-case names that more than one column of that expression has
        self.uniq = {}     # (qualifier, name) -> the name the expression gives that column
        self.orig = None   # the names the query was written with, when cols were renamed to be unique
        self.restore = None  # (name, output name) pairs, when a SELECT * at the end should show the written names
        self.src = None      # the alias of the split expression, once a join follows it (its columns are qualified)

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


def _mark_ops(part, nl):
    """The string part with a line marker after each `|>` outside strings and comments. A marker holds the number of
    lines the block has before that operator, counted from its first line. `nl` is the number of lines before the
    part; the function returns the part and the number of lines after it. A parameter adds the lines of its own source."""
    mask, _ = _mask_and_clean(part)
    out, pos = [], 0
    for m in re.finditer(r"\|>", mask):
        out.append(part[pos:m.end()])
        out.append("__moxie_L%d__" % (nl + part.count("\n", 0, m.end())))
        pos = m.end()
    out.append(part[pos:])
    return "".join(out), nl + part.count("\n")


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
    op_lines = []
    for k, seg in enumerate(ops):
        m = re.match(r"__moxie_L(\d+)__", seg)
        op_lines.append(namer.base + int(m.group(1)) if m else None)
        ops[k] = seg[m.end():].strip() if m else seg
    ctx = _Ctx(namer)
    if not base:
        raise PipeError("a pipe query needs a query before its first `|>`")
    if _LEADING_FROM.match(base):
        frm = base[len(re.match(r"\s*from", base, re.IGNORECASE).group(0)):].strip()
        kind, target, alias, rest = _parse_item(frm)
        if rest.strip() and kind == "query":
            sel = _Select(frm)
        else:
            name, cols = _item_cols(kind, target, ctx.schema)
            qual = alias if alias is not None else (target if kind == "table" else None)
            head = frm
            joins = []
            if rest.strip():
                head = _mask_and_clean(frm)[1][:len(frm) - len(rest)].strip()
                joins = _join_starts(rest)
            sel = _Select(head, cols, sources=[(qual, cols)] if qual is not None else [],
                          base=target if (kind == "table" and not joins) else None,
                          colquals=[qual] * len(cols) if (cols is not None and qual is not None) else None)
            for piece in joins:
                _join_into(sel, piece, ctx.schema)
    elif base.startswith("("):
        kind, target, alias, rest = _parse_item(base)
        cols = _query_cols(target) if kind == "query" else None
        sel = _Select(base, cols, sources=[(alias, cols)] if alias is not None else [])
    elif re.match(r"with\b", base, re.IGNORECASE):
        sel = _Select(f"({base})", _with_cols(base))
    elif re.match(r"select\b", base, re.IGNORECASE):
        name = namer.next()
        ctx.add(name, base)
        sel = _Select(name, _select_cols(base), base=name)
    else:
        raise PipeError("a pipe query must begin with FROM, WITH, SELECT, or a parenthesized query")

    for op, line in zip(ops, op_lines):
        try:
            bad = _operator_syntax(op)
            if bad:
                raise PipeError(f"`|> {op.split()[0].upper()}`: {_syntax_words(bad)}, in `{_shown(op)}`")
            sel = _apply(op, sel, ctx)
        except PipeError as e:
            if e.line is None:
                e.line = line
            raise

    if sel.select in (None, "*") and sel.cols is not None and (sel.restore or sel.src is not None or sel.joined):
        sel.select = _final_items(sel)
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


def _find_index(sel, ref, op):
    """The position of a column named `c` or `t.c`. An unqualified name that two tables both have is an error."""
    m = re.fullmatch(r"(?:(\w+)\.)?(\w+)", ref)
    if not m:
        raise PipeError(f"`|> {op}` takes column names, not `{ref}`")
    qual, nm = m.group(1), m.group(2)
    names = sel.orig if sel.orig is not None else sel.cols
    hits = [i for i, c in enumerate(names) if c == nm and (
        qual is None or (sel.colquals[i] is not None and sel.colquals[i].lower() == qual.lower()))]
    if not hits:
        raise PipeError(f"`|> {op} {ref}`: the query has no column `{ref}`")
    if len(hits) > 1:
        raise PipeError(f"`|> {op} {ref}`: `{nm}` is in more than one table, so name it with its table, such as `t.{nm}`")
    return hits[0]


def _pre(sel):
    """The qualifier the split expression's columns take, once a join has given it an alias; else nothing."""
    return f"{sel.src}." if sel.src else ""


def _entry_text(sel, i):
    """A column as the select list writes it: qualified when the FROM joins tables, where the name may repeat. A column
    of a split expression is written through the expression's alias once it is joined."""
    qual = sel.colquals[i]
    if qual and qual.lower() in sel.unqual:
        return _pre(sel) + sel.cols[i]
    if qual and (sel.joined or len(sel.sources) > 1):
        return f"{qual}.{sel.cols[i]}"
    return sel.cols[i]


def _wrap_keep(sel, ctx, alias=None):
    """Wrap a step for an operator that keeps every row and their order (a projection, a filter, LIMIT, AS). The order
    the step had stays on the wrapper, written in the wrapper's names, so the rows come out in the same order."""
    old = sel.order
    new = ctx.wrap(sel, alias)
    if old is not None:
        new.order = _strip(old, new)
    return new


def _projection_blocked(sel):
    return sel.has_proj or sel.closed or sel.order is not None or sel.distinct


def _keep_name(item, sel):
    """`t.c` in a select list, where `c` was renamed to be unique: `t.c AS c`, so the column keeps the name it was
    written with."""
    m = re.fullmatch(r"(\w+)\.(\w+)", item)
    if not m or not sel.uniq:
        return item
    u = sel.uniq.get((m.group(1).lower(), m.group(2).lower()))
    if u is None or u == m.group(2):
        return item
    return f"{item} AS {m.group(2)}"


def _bare(name, sel, op):
    """A bare column name that two tables share cannot be used by PIVOT or UNPIVOT."""
    if name.lower() in sel.dups:
        raise PipeError(f"`|> {op}`: `{name}` is in more than one table, so it cannot be named without its table")


def _strip(text, sel):
    """Raw SQL text with `t.col` and `t.*` rewritten to the bare names of a FROM that is a common table expression,
    which has lost the table names `t`. Strings and comments are left alone. A bare name that two tables both have
    cannot say which one it means, so it is refused."""
    if not text or not (sel.unqual or sel.dups):
        return text
    mask, clean = _mask_and_clean(text)
    for m in re.finditer(r"(?<![\w.\"])(\w+)(?![\w.\"(])", mask):
        nm = m.group(1)
        if nm.lower() in sel.dups and not re.search(r"\bas\s*$", mask[:m.start()], re.IGNORECASE):
            raise PipeError(f"`{nm}` is in more than one table, so name it with its table, such as `t.{nm}`")
    out, pos = [], 0
    for m in re.finditer(r"(?<![\w.\"])(\w+)\.(\w+|\*)(?![\w\"(])", mask):
        q, c = m.group(1).lower(), m.group(2)
        if q not in sel.unqual:
            continue
        if c == "*":
            rep = ", ".join(_pre(sel) + x for x in sel.unqual[q])
        else:
            rep = sel.uniq.get((q, c.lower()))
            if rep is None:
                continue
            rep = _pre(sel) + rep
        out.append(clean[pos:m.start()])
        out.append(rep)
        pos = m.end()
    out.append(clean[pos:])
    return "".join(out)


def _project(sel, ctx, items, cols, quals, computed, sources, group=None, keep_names=False):
    """A new select list over the query before it. The step before is wrapped first if it cannot be folded into. The
    raw text (items and group) is rewritten against the step that actually holds it, after any wrap. With keep_names,
    a qualified column renamed to be unique keeps the name it was written with. A select list of just `*` names the
    columns as they are, so the names, qualifiers and aliases stay as they were."""
    if _projection_blocked(sel):
        sel = _wrap_keep(sel, ctx)
    if items == ["*"]:
        sel.select, sel.window, sel.has_proj = "*", None, True
        sel.group = None
        return sel
    if keep_names:
        items = [_keep_name(i, sel) for i in items]
    items = [_strip(i, sel) for i in items]
    group = [_strip(g, sel) for g in group] if group else None
    sel.select, sel.window, sel.has_proj = ", ".join(items), None, True
    sel.group = group
    sel.cols, sel.colquals, sel.computed, sel.sources, sel.base = cols, quals, computed, sources, None
    sel.unqual, sel.uniq, sel.orig, sel.src = {}, {}, None, None
    counts = {}
    for c in cols or []:
        counts[c.lower()] = counts.get(c.lower(), 0) + 1
    sel.dups = {c for c, k in counts.items() if k > 1}
    sel.restore = None
    return sel


def _sources_of(quals, cols):
    """The (alias, columns) of each table alias among the columns."""
    out = []
    for q in quals:
        if q is not None and not any(a == q for a, _ in out):
            out.append((q, [c for c, qq in zip(cols, quals) if qq == q]))
    return out


def _paren_arg(rest, op):
    """(inside, after) of an operator whose clause is in parentheses, as `(...) alias`."""
    if not rest.startswith("("):
        raise PipeError(f"`|> {op}` needs its clause in parentheses")
    rmask, rclean = _mask_and_clean(rest)
    close = next((c for o, c in _groups(rmask) if o == 0), None)
    if close is None:
        raise PipeError(f"`|> {op}` has a parenthesis that is never closed")
    return rclean[1:close], rclean[close + 1:].strip()


def _ident(text, op):
    m = re.fullmatch(r'\s*("(?:[^"]|"")+"|\w+)\s*', text)
    if not m:
        raise PipeError(f"`|> {op}` needs a name")
    return m.group(1)


def _trailing_alias(after, op):
    if not after:
        return None
    m = re.fullmatch(r'(?:as\s+)?("(?:[^"]|"")+"|\w+)', after, re.IGNORECASE)
    if not m:
        raise PipeError(f"`|> {op}` has text after its clause that is not a name")
    return m.group(1)


def _value_name(value):
    """The name a PIVOT value gives its column when it has no alias: the text of a string, else the value as written."""
    m = re.fullmatch(r"'((?:[^']|'')*)'", value)
    if m:
        return m.group(1).replace("''", "'")
    return value


def _quoted(name):
    return '"' + name.replace('"', '""') + '"'


def _sql_string(text):
    return "'" + text.replace("'", "''") + "'"


def _join_starts(rest):
    """The JOIN clauses of a FROM after its first table, each with its join words, as separate texts."""
    mask, clean = _mask_and_clean(rest)
    starts = [s for s, _ in _top_level(mask, r"(?:\b(?:natural|left|right|full|inner|cross|outer)\s+)*\bjoin\b")]
    pieces = []
    for k, st in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(clean)
        pieces.append(clean[st:end].strip())
    return pieces


def _final_items(sel):
    """The select list of a SELECT * at the end of a pipe: each column under the name the query gave it. A column of a
    split expression that was joined is written through the expression's alias, and a column of a joined table through
    that table's name, so a name two tables share is not ambiguous."""
    out = []
    for i, c in enumerate(sel.cols):
        q = sel.colquals[i] if sel.colquals else None
        if q is not None and q.lower() in sel.unqual and sel.src is not None:
            expr = _pre(sel) + c
        elif q is not None and sel.joined:
            expr = f"{q}.{c}"
        elif q is None and sel.joined and sel.src is not None:
            # a column of a split expression that was joined: its FROM item is the split, under its alias
            expr = _pre(sel) + c
        else:
            expr = c
        o = sel.orig[i] if sel.orig is not None else c
        out.append(expr if expr == o else f"{expr} AS {o}")
    return ", ".join(out)


def _join_into(sel, op, schema):
    """Add a JOIN to the FROM. The joined columns follow the left ones; NATURAL and USING merge the columns they name.
    A split expression that is joined gets an alias, so its columns are written through it. A name that the two
    sides share is then ambiguous when it is written bare, and it is refused."""
    head = _JOIN_HEAD.match(op)
    if not head:
        raise PipeError("a JOIN needs the word JOIN")
    natural = bool(re.search(r"\bnatural\b", head.group(0), re.IGNORECASE))
    kind, target, alias, rest = _parse_item(op[head.end():])
    rname, rcols = _item_cols(kind, target, schema)
    ralias = alias if alias is not None else (target if kind == "table" else None)
    if ralias is not None and ralias.lower() in sel.unqual:
        raise PipeError(f"`{ralias}` names two tables in the query, so give one of them another name with AS")
    rest_s = rest.strip()
    um = re.match(r"using\s*\((.*)\)\s*$", rest_s, re.IGNORECASE | re.DOTALL)
    using = [x.strip() for x in um.group(1).split(",")] if um else None
    on_m = re.search(r"\bon\b(.*)$", rest_s, re.IGNORECASE | re.DOTALL)
    if on_m and sel.cols is not None and rcols is not None:
        # The ON condition sees both sides, so a bare name that the two sides share is ambiguous there too.
        left = {c.lower() for c in (sel.orig if sel.orig is not None else sel.cols)}
        on_mask, _ = _mask_and_clean(on_m.group(1))
        bare = {m.group(1).lower() for m in re.finditer(r"(?<![\w.])([A-Za-z_]\w*)(?!\w)(?!\s*[(.])", on_mask)}
        both = sorted((bare - _SQL_WORDS) & (left & {c.lower() for c in rcols}))
        if both:
            raise PipeError(f"`{both[0]}` is in more than one table, so name it with its table, such as `t.{both[0]}`")
    if not sel.joined and sel.base is not None and re.fullmatch(r"moxie_pipe_\d+", sel.base) and " AS " not in sel.frm:
        sel.src = sel.base
        sel.frm = f"{sel.base} AS {sel.base}"
    op = _strip(op, sel)
    if sel.cols is None or rcols is None or sel.colquals is None:
        cols = quals = None
    else:
        if natural:
            shared = [c for c in rcols if c in sel.cols]
        elif using is not None:
            shared = using
        else:
            shared = []
        keep = [i for i, c in enumerate(rcols) if c not in shared]
        kept = [rcols[i] for i in keep]
        users = list(sel.orig) if sel.orig is not None else list(sel.cols)
        cols = sel.cols + kept
        quals = sel.colquals + [ralias] * len(keep)
        if sel.orig is not None:
            sel.orig = sel.orig + kept
        counts = {}
        for c in users + kept:
            counts[c.lower()] = counts.get(c.lower(), 0) + 1
        sel.dups = {c for c, k in counts.items() if k > 1}
    sel.cols, sel.colquals = cols, quals
    sel.frm += " " + op
    sel.sources = sel.sources + [(ralias, rcols)]
    sel.joined, sel.base = True, None


# The operators whose text is an SQL expression or list, and the statement each one is compiled in on its own.
_OPERATOR_SQL = {"where": "SELECT 1 WHERE {}", "order": "SELECT 1 ORDER {}", "limit": "SELECT 1 LIMIT {}",
                 "select": "SELECT {}", "extend": "SELECT {}", "aggregate": "SELECT {}"}
_PARAM_OR_STRING = re.compile(r"('(?:[^']|'')*')|\?|\$\w+|:\w+")
_scratch_db = None


def _syntax_words(err):
    """SQLite's syntax error text, written for someone who wrote the query: the token it names is in backquotes."""
    m = re.fullmatch(r'near "(.*)": syntax error', err)
    if m:
        return f"a syntax error near `{m.group(1)}`"
    if err == "incomplete input":
        return "it ends before it is complete"
    return err


def _shown(text, limit=60):
    """A piece of the query's own text, short enough to quote in a message."""
    t = " ".join(text.split())
    return t if len(t) <= limit else t[:limit - 3] + "..."


def _statement_syntax(text):
    """SQLite's syntax error in a statement compiled alone (parameters as NULL), or None. Only a syntax error is
    reported: a name the statement cannot see is left to the check of the whole query."""
    global _scratch_db
    try:
        import sqlite3          # not at load: the browser build (Pyodide) has no sqlite3, and sql_diags reports its blocks
    except ImportError:
        return None
    if _scratch_db is None:
        _scratch_db = sqlite3.connect(":memory:")
    try:
        _scratch_db.execute("EXPLAIN " + _PARAM_OR_STRING.sub(lambda q: q.group(1) or "NULL", text))
    except sqlite3.Error as e:
        msg = str(e)
        if "syntax error" in msg or "incomplete input" in msg:
            return msg
    return None


def _operator_syntax(op):
    """SQLite's syntax error in one operator's text, or None."""
    if _JOIN_HEAD.match(op):
        # the condition after ON is an SQL expression; the join's own words and its table are checked elsewhere
        mask, clean = _mask_and_clean(op)
        om = re.search(r"\bon\b", mask, re.IGNORECASE)
        return _statement_syntax("SELECT 1 WHERE (" + clean[om.end():] + ")") if om else None
    m = re.match(r"(\w+)", op)
    word = m.group(1).lower() if m else ""
    if word not in _OPERATOR_SQL:
        return None
    rest = op[len(word):].strip()
    if word == "aggregate":
        # `GROUP BY x AS name` is pipe syntax, so the aggregates and each group item (without its alias) are compiled apart
        aggs, groups = _aggregate_parts(rest)
        for piece in ([aggs] if aggs else []) + [_split_alias(g)[0] for g in groups]:
            bad = _statement_syntax("SELECT " + piece)
            if bad:
                return bad
        return None
    return _statement_syntax(_OPERATOR_SQL[word].format(rest))


def _apply(op, sel, ctx):
    """Add one operator to the SELECT, wrapping it first where SQL cannot express it in the same SELECT."""
    m = re.match(r"(\w+)", op)
    word = m.group(1).lower() if m else ""
    rest = op[len(word):].strip() if m else op
    rmask, _ = _mask_and_clean(rest)
    if re.match(r"where\b", op, re.IGNORECASE):
        # After a projection or DISTINCT, WHERE may name only the output columns, and a computed one is not a
        # column of the FROM. Naming any other column would be accepted by SQL, so the step is wrapped first.
        if sel.closed:
            sel = _wrap_keep(sel, ctx)
        elif sel.has_proj or sel.distinct:
            outs = {c.lower() for c in (sel.cols or [])}
            refs = _refs(rest)
            if sel.cols is None or not refs <= outs or refs & sel.computed:
                sel = _wrap_keep(sel, ctx)
        sel.where.append(_strip(rest, sel))
    elif _JOIN_HEAD.match(op):
        if sel.has_proj or sel.closed or sel.distinct:
            sel = ctx.wrap(sel)
        _join_into(sel, op, ctx.schema)
    elif word == "select":
        items_text, window = _split_window(rest)
        items = _items(items_text)
        names = _names(items_text, sel.cols, sel.sources)
        computed = {_name_of(i) for i in items if not re.fullmatch(r"\*|\w+\.\*", i) and _identity_name(i) is None}
        computed = {c.lower() for c in computed if c}
        sel = _project(sel, ctx, items, names, [None] * len(names) if names is not None else None, computed, [],
                       keep_names=True)
        sel.window = window
    elif word == "extend":
        if _projection_blocked(sel):
            sel = _wrap_keep(sel, ctx)
        items_text, window = _split_window(rest)
        items_text = _strip(items_text, sel)
        items = _items(items_text)
        added = _names(items_text, None, sel.sources)
        sel.cols = sel.cols + added if (sel.cols is not None and added is not None) else None
        sel.colquals = sel.colquals + [None] * len(added) if (sel.colquals is not None and added is not None) else None
        sel.computed |= {a.lower() for a in (added or [])}
        sel.select = ", ".join([f"*, {items_text}" if sel.select is None else sel.select] + ([] if sel.select is None else [items_text]))
        sel.window = window
        sel.has_proj = True
    elif word == "aggregate":
        aggs, groups = _aggregate_parts(rest)
        group_names = [_name_of(g) for g in groups]
        agg_names = _names(aggs, None, sel.sources) if aggs else []
        names = group_names + agg_names if (None not in group_names and agg_names is not None) else None
        computed = {_name_of(g).lower() for g in groups if _identity_name(g) is None and _name_of(g)}
        computed |= {a.lower() for a in (agg_names or [])}
        items = []
        for g in groups:
            expr, alias = _split_alias(g)
            items.append(f"{expr} AS {alias}" if alias else expr)
        items += [aggs] if aggs else []
        sel = _project(sel, ctx, items, names, [None] * len(names) if names is not None else None, computed, [],
                       group=[_split_alias(g)[0] for g in groups] or None)
    elif word == "order" and re.match(r"order\s+by\b", op, re.IGNORECASE):
        if sel.closed or sel.order is not None:
            sel = ctx.wrap(sel)
        sel.order = _strip(re.sub(r"^order\s+by\s*", "", op, flags=re.IGNORECASE), sel)
    elif word == "limit":
        if sel.closed:
            sel = _wrap_keep(sel, ctx)
        sel.limit = rest
        sel.closed = True
    elif word == "distinct" and op.strip().lower() == "distinct":
        if sel.closed or sel.order is not None:
            sel = ctx.wrap(sel)
        sel.distinct = True
    elif word in ("union", "intersect", "except"):
        sel = _set_operator(op, word, sel, ctx)
    elif word == "as":
        alias = _ident(rest, "AS")
        if sel.base is not None and not sel.joined and not sel.has_proj:
            sel.unqual, sel.dups = {}, set()
            sel.frm = f"{sel.base} AS {alias}"
            sel.sources = [(alias, sel.cols)]
            sel.colquals = [alias] * len(sel.cols) if sel.cols is not None else None
        else:
            sel = _wrap_keep(sel, ctx, alias)
    elif word == "drop":
        cols = _cols_for(sel, ctx, "DROP")
        drops = {_find_index(sel, _strip_text(x, "DROP"), "DROP") for x in _items(rest)}
        keep = [i for i in range(len(cols)) if i not in drops]
        if not keep:
            raise PipeError("`|> DROP` cannot drop every column")
        new_cols = [cols[i] for i in keep]
        new_quals = [sel.colquals[i] for i in keep]
        computed = {c for c in sel.computed if c in {x.lower() for x in new_cols}}
        sel = _project(sel, ctx, [_entry_text(sel, i) for i in keep], new_cols, new_quals, computed,
                       _sources_of(new_quals, new_cols))
    elif word == "rename":
        cols = _cols_for(sel, ctx, "RENAME")
        renames = {}
        for piece in _items(rest):
            pm = re.fullmatch(r"((?:\w+\.)?\w+)\s+(?:as\s+)?(\w+)", piece, re.IGNORECASE)
            if not pm or pm.group(2).lower() in _SQL_WORDS:
                raise PipeError("`|> RENAME` takes `old AS new` pairs, such as `|> RENAME name AS who`")
            renames[_find_index(sel, pm.group(1), "RENAME")] = pm.group(2)
        new_cols = [renames.get(i, c) for i, c in enumerate(cols)]
        if len(set(new_cols)) != len(new_cols) and len({(q, c) for q, c in zip(sel.colquals, new_cols)}) != len(new_cols):
            raise PipeError("`|> RENAME` would give two columns the same name")
        items = [f"{_entry_text(sel, i)} AS {renames[i]}" if i in renames else _entry_text(sel, i)
                 for i in range(len(cols))]
        computed = {c.lower() for c in renames.values()} | {c for c in sel.computed if c not in
                                                              {o.lower() for o in renames}}
        sel = _project(sel, ctx, items, new_cols, list(sel.colquals), computed,
                       _sources_of(sel.colquals, new_cols))
    elif word == "set":
        cols = _cols_for(sel, ctx, "SET")
        sets = {}
        for piece in _items(rest):
            sm = re.fullmatch(r"((?:\w+\.)?\w+)\s*=\s*(.+)", piece, re.DOTALL)
            if not sm:
                raise PipeError("`|> SET` takes `column = expression` pairs")
            sets[_find_index(sel, sm.group(1), "SET")] = sm.group(2).strip()
        items = [f"{sets[i]} AS {cols[i]}" if i in sets else _entry_text(sel, i) for i in range(len(cols))]
        quals = [None if i in sets else sel.colquals[i] for i in range(len(cols))]
        computed = sel.computed | {cols[i].lower() for i in sets}
        sel = _project(sel, ctx, items, list(cols), quals, computed, _sources_of(quals, cols))
    elif word == "unpivot":
        include = False
        um = re.match(r"(include|exclude)\s+nulls\s*", rest, re.IGNORECASE)
        if um:
            include = um.group(1).lower() == "include"
            rest = rest[um.end():]
        inner, after = _paren_arg(rest, "UNPIVOT")
        alias = _trailing_alias(after, "UNPIVOT")
        upm = re.fullmatch(r"\s*(\(.*?\)|\w+)\s+for\s+(\w+)\s+in\s*\((.*)\)\s*", inner, re.IGNORECASE | re.DOTALL)
        if not upm:
            raise PipeError("`|> UNPIVOT` takes `(values FOR name IN (column, ...))`")
        values = [v.strip() for v in upm.group(1).strip().strip("()").split(",")]
        ncol = upm.group(2)
        cols = _cols_for(sel, ctx, "UNPIVOT")
        src = ctx.wrap(sel)
        cols = src.cols
        branches, used = [], []
        for item in _items(upm.group(3)):
            expr, label = _split_alias(item)
            written = [x.strip() for x in expr.strip("()").split(",")] if expr.startswith("(") else [expr]
            members, bare = [], []
            for mname in written:
                if not re.fullmatch(r"(?:\w+\.)?\w+", mname):
                    raise PipeError(f"`|> UNPIVOT`: the query has no column `{mname}`")
                # A member may be `t.c`: it resolves against the query before the wrap, and the wrap keeps the order
                # of its columns, so the same position names the column in the wrapped step.
                members.append(src.cols[_find_index(sel, mname, "UNPIVOT")])
                bare.append(mname.rsplit(".", 1)[-1])
            used.extend(members)
            if len(members) != len(values):
                raise PipeError(f"`|> UNPIVOT`: each column group needs {len(values)} columns, to match ({', '.join(values)})")
            if label is None:
                label = "_".join(bare)
            elif re.fullmatch(r"'((?:[^']|'')*)'", label):
                label = label[1:-1].replace("''", "'")
            branches.append((members, label))
        for v in values + [ncol]:
            if v in cols and v not in used:
                raise PipeError(f"`|> UNPIVOT` would give a column the name `{v}` of one it keeps")
        others = [c for c in cols if c not in used]
        lead = "".join(f"{c}, " for c in others)
        parts = []
        for members, label in branches:
            pairs = ", ".join(f"{m} AS {v}" for m, v in zip(members, values))
            select = f"SELECT {lead}{_sql_string(label)} AS {ncol}, {pairs} FROM {src.frm}"
            if not include:
                if len(members) == 1:
                    select += f" WHERE {members[0]} IS NOT NULL"
                else:
                    select += " WHERE NOT (" + " AND ".join(f"{m} IS NULL" for m in members) + ")"
            parts.append(select)
        name = ctx.namer.next()
        ctx.add(name, " UNION ALL ".join(parts))
        out_cols = others + [ncol] + values
        sel = _Select(name, out_cols, base=name)
        if alias:
            sel.frm = f"{name} AS {alias}"
            sel.sources = [(alias, out_cols)]
            sel.colquals = [alias] * len(out_cols)
    elif word == "pivot":
        inner, after = _paren_arg(rest, "PIVOT")
        alias = _trailing_alias(after, "PIVOT")
        pm = re.fullmatch(r"\s*(.+?)\s+for\s+(\w+)\s+in\s*\((.*)\)\s*", inner, re.IGNORECASE | re.DOTALL)
        if not pm:
            raise PipeError("`|> PIVOT` takes `(aggregate FOR column IN (value, ...))`")
        agg_text, icol, values_text = pm.group(1), pm.group(2), pm.group(3)
        agg_expr, prefix = _split_alias(agg_text)
        fm = re.fullmatch(r"(\w+)\s*\((.*)\)", agg_expr.strip(), re.DOTALL)
        if not fm or fm.group(1).lower() not in SQLITE_AGGREGATES:
            raise PipeError("`|> PIVOT` takes an aggregate that SQLite has, such as SUM(x), COUNT(*), or MAX(x)")
        func = fm.group(1).upper()
        args_mask, args_clean = _mask_and_clean(fm.group(2))
        args = _split_top(args_clean, args_mask, ",")
        if args == ["*"]:
            if func != "COUNT":
                raise PipeError(f"`{func}(*)` is not an aggregate: only COUNT takes *")
            args, first, distinct = [], "1", ""
        else:
            if not args or not args[0]:
                raise PipeError(f"`{func}` needs an argument")
            distinct = ""
            dm = re.match(r"distinct\s+", args[0], re.IGNORECASE)
            if dm:
                distinct, args[0] = "DISTINCT ", args[0][dm.end():].strip()
            first = args[0]
            args = args[1:]
        arg_words = set()
        for a in [first] + args:
            bad = _statement_syntax("SELECT " + a)
            if bad:
                raise PipeError(f"`|> PIVOT`: {_syntax_words(bad)}, in the argument `{_shown(a)}`")
            arg_words |= _refs(a)
        cols = _cols_for(sel, ctx, "PIVOT")
        if icol not in cols:
            raise PipeError(f"`|> PIVOT`: the query has no column `{icol}`")
        _bare(icol, sel, "PIVOT")
        src = ctx.wrap(sel)
        cols = src.cols
        if len(set(cols)) != len(cols):
            raise PipeError("`|> PIVOT` needs each column to have one name, and two of these have the same name")
        groups = [c for c in cols if c != icol and c.lower() not in arg_words]
        first = _strip(first, src)
        args = [_strip(a, src) for a in args]
        items, names = list(groups), []
        vmask, vclean = _mask_and_clean(values_text)
        for piece in _split_top(vclean, vmask, ","):
            value, pivot = _split_alias(piece)
            if not value.strip():
                raise PipeError("`|> PIVOT` has an empty value in its IN list")
            bad = _statement_syntax("SELECT " + value)
            if bad:
                raise PipeError(f"`|> PIVOT`: {_syntax_words(bad)}, in the value `{_shown(value)}`")
            value = _strip(value, src)
            if value.upper() == "NULL":
                cond = f"{icol} IS NULL"
            else:
                cond = f"{icol} = {value}"
            pivot_name = pivot if pivot is not None else _value_name(value)
            full = f"{prefix}_{pivot_name}" if prefix else pivot_name
            names.append(full)
            tail = "".join(f", {a}" for a in args)
            items.append(f"{func}({distinct}CASE WHEN {cond} THEN ({first}) END{tail}) AS {_quoted(full)}")
        if len(set(groups + names)) != len(groups) + len(names):
            raise PipeError("`|> PIVOT` would give two columns the same name")
        new = _Select(src.frm, groups + names)
        new.select, new.has_proj, new.group = ", ".join(items), True, groups or None
        new.computed = {n.lower() for n in names}
        sel = ctx.wrap(new, alias) if alias else new
    elif word == "window":
        raise PipeError("`|> WINDOW` is a clause of SELECT and EXTEND, not an operator: write it after their items, "
                        "as `|> SELECT items WINDOW name AS (...)`")
    elif word == "call":
        raise PipeError("`|> CALL` is not supported: it passes the query to a table-valued function, and SQLite has none "
                        "that takes a query this way (moxie also refuses SQLite's JSON table functions)")
    else:
        raise PipeError(f"`|> {word.upper() or op}` is not in SQL pipes yet. Supported: {SUPPORTED}")
    return sel


def _strip_text(text, op):
    """A column reference as written: `c` or `t.c`."""
    if not text:
        raise PipeError(f"`|> {op}` needs a column name after each comma")
    if not re.fullmatch(r"(?:\w+\.)?\w+", text):
        raise PipeError(f"`|> {op}` takes column names, not `{text}`")
    return text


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
    for q in queries:
        # a parenthesized pipe query was rewritten to SQL already, and its operators were checked as they were read
        bad = _statement_syntax(q)
        if bad:
            raise PipeError(f"`|> {kind.upper()}`: {_syntax_words(bad)}, in the query `{_shown(q)}`")
    sql_op = {"union": "UNION ALL" if mod == "all" else "UNION", "intersect": "INTERSECT", "except": "EXCEPT"}[kind]
    left = ctx.wrap(sel)
    body = f"SELECT * FROM {left.frm}" + "".join(f" {sql_op} SELECT * FROM ({q})" for q in queries)
    name = ctx.namer.next()
    ctx.add(name, body)
    return _Select(name, left.cols, base=name)


def _aggregate_parts(rest):
    """(aggregate list, group items) of an AGGREGATE operator's text."""
    mask, clean = _mask_and_clean(rest)
    found = _top_level(mask, r"\bgroup\s+by\b")
    if not found:
        return clean.strip(), []
    s, e = found[0]
    aggs = clean[:s].strip()
    group_text = clean[e:].strip()
    return aggs, _items(group_text)


def rewrite_block(parts, schema=None, first_line=None):
    """The parts of one sql block, with any pipe syntax rewritten, and `param_src`: for each parameter in the rewritten
    parts, its position in the pipe text. Parts are strings and ("param", expr) tuples. A block with no pipe syntax
    is returned unchanged, with `param_src` None."""
    params = [p for p in parts if isinstance(p, tuple)]
    text, k, nl = "", 0, 0
    for p in parts:
        if isinstance(p, tuple):
            text += f" __moxie_p{k}__ "
            k += 1
            nl += p[2] if len(p) > 2 else 0    # a ${...} that spans lines
        else:
            marked, nl = _mark_ops(p, nl)
            text += marked
    namer = _Namer(schema, first_line or 1)
    try:
        new, changed = _rewrite(text, namer)
    except PipeError as e:
        if e.line is None:
            e.line = namer.base
        raise
    if not changed:
        return parts, None
    occurrences = [int(x) for x in _SENTINEL.findall(new)]
    if set(occurrences) != set(range(len(params))):
        raise PipeError("a pipe query lost one of its parameters while it was rewritten")
    out, pos = [], 0
    for m in _SENTINEL.finditer(new):
        out.append(new[pos:m.start()])
        out.append(params[int(m.group(1))])
        pos = m.end()
    out.append(new[pos:])
    return [p for p in out if p != ""], occurrences


def pipe_parts(parts, schema=None):
    """The parts of one sql block with its pipe syntax rewritten (see rewrite_block)."""
    return rewrite_block(parts, schema)[0]


def resolve_node(node, schema):
    """Rewrite a `sql` block that was kept for its schema. Returns (message, line) for a pipe error, or None. A block
    with no pending pipe syntax is left alone."""
    if not getattr(node, "pipe_pending", False):
        return None
    try:
        node.parts, node.param_src = rewrite_block(node.parts, schema, first_line=getattr(node, "body_line", None))
    except PipeError as e:
        return str(e), e.line
    node.pipe_pending = False
    return None
