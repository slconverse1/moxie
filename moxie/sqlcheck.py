"""Compile-time check of `sql(conn)` blocks against the schema named in Moxie.toml's [database] table (Spec section 21).

The accepted SQL subset, that every table and column named exists, and (through sqltypes) column types and typed rows.
"""
import difflib
import os
import re

KEYWORDS = {
    "select", "from", "where", "join", "inner", "on", "group", "by", "order", "limit", "offset", "and", "or", "not", "as",
    "insert", "into", "values", "update", "set", "delete", "asc", "desc", "is", "null", "true", "false", "in", "like",
    "between", "count", "sum", "min", "max", "cross", "avg", "having", "distinct", "case", "when", "then", "else", "end",
    "left", "outer", "exists", "union", "all", "with", "returning", "conflict", "do", "nothing", "natural", "using",
    "glob", "escape", "filter", "cast", "group_concat", "intersect", "except",
    "current_date", "current_time", "current_timestamp", "isnull", "notnull", "collate",
    "replace", "ignore", "abort", "fail", "rollback",
}
REJECTED = {"right": "RIGHT JOIN", "full": "FULL JOIN", "create": "CREATE",
            "drop": "DROP", "alter": "ALTER", "pragma": "PRAGMA"}
# the functions the subset accepts, by name (aggregates are listed in the select list and in HAVING)
# The scalar JSON functions (SQLite's JSON1). They need the library to have JSON1, which the default build before SQLite
# 3.38 leaves out, so sqlrt checks for it when a statement uses one. Their results are typed in sqltypes, except json_extract.
JSON_FUNCTIONS = {"json", "json_array", "json_object", "json_extract", "json_type", "json_valid", "json_quote",
                  "json_array_length", "json_insert", "json_replace", "json_set", "json_remove", "json_patch"}
# SQLite's math functions, which a build has only with SQLITE_ENABLE_MATH_FUNCTIONS. sqlrt checks for them when a statement
# uses one, as it does for JSON1.
MATH_FUNCTIONS = {"acos", "acosh", "asin", "asinh", "atan", "atan2", "atanh", "ceil", "ceiling", "cos", "cosh", "degrees",
                  "exp", "floor", "ln", "log", "log10", "log2", "mod", "pi", "pow", "power", "radians", "sin", "sinh",
                  "sqrt", "tan", "tanh", "trunc"}
# (sqltypes keeps the typed tables; tests/run_sql_types.py checks that this list covers every name they accept.)
# window functions: each needs OVER, and takes its window from the select list or ORDER BY
WINDOW_FUNCTIONS = {"row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag", "lead",
                    "first_value", "last_value", "nth_value"}
# words of an OVER (...) window, a WINDOW clause, and FILTER: they are not column names
WINDOW_WORDS = {"partition", "order", "by", "rows", "range", "groups", "unbounded", "preceding", "following", "current", "row",
                "exclude", "no", "others", "ties", "asc", "desc", "filter", "group", "over", "window"}


def _paren_close(toks, i):
    """The index of the `)` matching the `(` at toks[i], or len(toks)."""
    depth = 0
    for j in range(i, len(toks)):
        if toks[j][1] == "(":
            depth += 1
        elif toks[j][1] == ")":
            depth -= 1
            if depth == 0:
                return j
    return len(toks)


def _skip_base_name(toks, s, close, skip):
    """A window spec may begin with the name of a base window: `(base PARTITION BY ...)`, or `(base)`. The name is not a
    column, so when a window word or the closing `)` follows it, it is skipped."""
    if s < close and toks[s][0] == "id" and toks[s][1].lower() not in WINDOW_WORDS:
        nxt = toks[s + 1][1].lower() if s + 1 < len(toks) else ""
        if s + 1 == close or nxt in WINDOW_WORDS:
            skip.add(s)


def _window_word_skips(toks):
    """The tokens of a window that are its own words (PARTITION, ROWS, and so on), a window's name, or the names of a
    WINDOW clause, so the column check does not take them for columns. A column named in PARTITION BY or ORDER BY is
    still checked."""
    skip = set()
    n = len(toks)
    for i, (k, v) in enumerate(toks):
        if k != "id":
            continue
        lv = v.lower()
        if lv == "over" and i + 1 < n:
            skip.add(i)
            if toks[i + 1][1] == "(":
                close = _paren_close(toks, i + 1)
                for j in range(i + 1, close + 1):
                    if toks[j][0] == "id" and toks[j][1].lower() in WINDOW_WORDS:
                        skip.add(j)
                _skip_base_name(toks, i + 2, close, skip)
            elif toks[i + 1][0] == "id":
                skip.add(i + 1)
        elif lv == "filter" and i + 1 < n and toks[i + 1][1] == "(":
            skip.add(i)
        elif lv == "window" and i + 2 < n and toks[i + 1][0] == "id" and toks[i + 2][1].lower() == "as":
            k2 = i
            while k2 + 3 < n and toks[k2 + 1][0] == "id" and toks[k2 + 2][1].lower() == "as" and toks[k2 + 3][1] == "(":
                skip.add(k2 + 1)
                skip.add(k2 + 2)
                close = _paren_close(toks, k2 + 3)
                for j in range(k2 + 3, close + 1):
                    if toks[j][0] == "id" and toks[j][1].lower() in WINDOW_WORDS:
                        skip.add(j)
                _skip_base_name(toks, k2 + 4, close, skip)
                skip.add(i)
                k2 = close
                if k2 + 1 < n and toks[k2 + 1][1] == ",":
                    k2 += 1
                else:
                    break
    return skip


FUNCTION_NAMES = {
    "count", "sum", "min", "max", "avg", "group_concat", "cast",
    "lower", "upper", "trim", "ltrim", "rtrim", "length", "abs", "round", "coalesce", "ifnull", "nullif", "iif",
    "substr", "substring", "replace", "instr", "hex", "typeof", "quote", "unicode", "char", "soundex", "likely",
    "unlikely", "changes", "total_changes", "last_insert_rowid", "random", "sqlite_version", "date", "time",
    "datetime", "strftime", "julianday", "unixepoch", "printf", "format", "glob",
} | JSON_FUNCTIONS | MATH_FUNCTIONS | WINDOW_FUNCTIONS
TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>\d+(?:\.\d+)?)|(?P<id>[A-Za-z_][A-Za-z_0-9]*)|(?P<op><=|>=|<>|!=|\|\||[(),.*=<>+\-/%?;]))")


# Declared SQLite types that moxie maps to its own types. Anything else is an error, so a column never gets a type by guess.
TYPE_MAP = {
    "INTEGER": "Int", "INT": "Int", "BIGINT": "Int", "SMALLINT": "Int", "TINYINT": "Int",
    "REAL": "Float", "FLOAT": "Float", "DOUBLE": "Float",
    "TEXT": "String", "VARCHAR": "String", "CHAR": "String", "CLOB": "String",
    "BOOLEAN": "Bool",
}
CONSTRAINT_WORDS = {"NOT", "NULL", "PRIMARY", "UNIQUE", "CHECK", "DEFAULT", "REFERENCES", "COLLATE", "CONSTRAINT", "GENERATED", "AS"}
TABLE_CONSTRAINTS = {"PRIMARY", "UNIQUE", "CHECK", "FOREIGN", "CONSTRAINT"}


class Schema(dict):
    """{table: {column: Column}}, and `unique`: {table: [column-name tuples that a PRIMARY KEY or UNIQUE constraint
    declares]}. An ON CONFLICT target must be one of these. Only constraints inside CREATE TABLE are read."""

    def __init__(self, *args, unique=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.unique = unique if unique is not None else {}


def copy_schema(schema):
    """A schema with the same tables and constraints, for a statement's own names (CTEs are added to the copy)."""
    return Schema(schema, unique=getattr(schema, "unique", {}))


def _key_columns(words):
    """The column names of a table-level PRIMARY KEY (...) or UNIQUE (...) part, or None when the part is neither."""
    up = [w.upper() for w in words]
    for k, w in enumerate(up):
        if w == "PRIMARY" and k + 2 < len(up) and up[k + 1] == "KEY" and words[k + 2] == "(":
            start = k + 2
        elif w == "UNIQUE" and k + 1 < len(up) and words[k + 1] == "(":
            start = k + 1
        else:
            continue
        cols = []
        for word in words[start + 1:]:
            if word == ")":
                break
            if word not in (",", "(") and word.upper() not in ("ASC", "DESC"):
                cols.append(word)
        return tuple(cols)
    return None


class Column:
    """A column of the schema: its moxie type name (see TYPE_MAP), whether it can hold NULL, whether it is a PRIMARY KEY,
    and whether an INSERT must give it a value (NOT NULL with no DEFAULT, and not a primary key)."""
    __slots__ = ("type", "nullable", "primary", "required")

    def __init__(self, type, nullable, primary=False, required=False):
        self.type = type
        self.nullable = nullable
        self.primary = primary
        self.required = required

    def __repr__(self):
        return f"Column({self.type!r}, nullable={self.nullable})"


def _split_top(body):
    """Split a CREATE TABLE body at commas that are not inside parentheses."""
    depth, cur, parts = 0, "", []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def parse_schema_text(text):
    """{table: {column: Column}} from CREATE TABLE statements. Raises ValueError with a message naming the problem."""
    text = re.sub(r"--[^\n]*", "", text)
    schema = Schema()
    for m in re.finditer(r"create\s+table\s+(?:if\s+not\s+exists\s+)?(\w+)\s*\((.*?)\)\s*;", text, re.S | re.I):
        table = m.group(1)
        cols = {}
        uniques = []
        for part in _split_top(m.group(2)):
            words = re.findall(r"[A-Za-z_]\w*|\d+|\(|\)|,", part)
            if not words:
                continue
            first = words[0].upper()
            if first in TABLE_CONSTRAINTS:
                key = _key_columns(words)
                if key:
                    uniques.append(key)
                continue
            name = words[0]
            # the declared type is the first word after the name, up to the first constraint word; a type's
            # parenthesised size (VARCHAR(20)) is dropped
            i, type_words = 1, []
            while i < len(words) and words[i].upper() not in CONSTRAINT_WORDS:
                if words[i] == "(":
                    depth = 1
                    i += 1
                    while i < len(words) and depth:
                        depth += {"(": 1, ")": -1}.get(words[i], 0)
                        i += 1
                    continue
                if words[i] not in (")", ","):
                    type_words.append(words[i].upper())
                i += 1
            rest = [w.upper() for w in words[i:]]
            notnull = any(rest[k] == "NOT" and k + 1 < len(rest) and rest[k + 1] == "NULL" for k in range(len(rest)))
            primary = any(rest[k] == "PRIMARY" and k + 1 < len(rest) and rest[k + 1] == "KEY" for k in range(len(rest)))
            if primary or "UNIQUE" in rest:
                uniques.append((name,))
            if not type_words:
                raise ValueError(f"column `{name}` of table `{table}` has no declared type: give it INTEGER, REAL, TEXT, "
                                 f"or BOOLEAN")
            declared = type_words[0]
            if declared not in TYPE_MAP:
                raise ValueError(f"column `{name}` of table `{table}` has the type `{declared}`, which moxie does not map "
                                 f"(use INTEGER, REAL, TEXT, or BOOLEAN)")
            has_default = "DEFAULT" in rest
            cols[name] = Column(TYPE_MAP[declared], nullable=not (notnull or primary), primary=primary,
                                required=notnull and not primary and not has_default)
        schema[table] = cols
        schema.unique[table] = uniques
    # a UNIQUE index on plain columns counts as a key; a partial index (WHERE) or an expression index does not
    for m in re.finditer(r"create\s+unique\s+index\s+(?:if\s+not\s+exists\s+)?\w+\s+on\s+(\w+)\s*\(([^()]*)\)\s*;", text, re.I):
        table = m.group(1)
        if table not in schema:
            continue
        parts = [c.strip() for c in m.group(2).split(",")]
        names = []
        for c in parts:
            mm = re.fullmatch(r"([A-Za-z_]\w*)(?:\s+(?:ASC|DESC))?", c, re.I)
            if not mm or mm.group(1) not in schema[table]:
                names = None
                break
            names.append(mm.group(1))
        if names:
            schema.unique[table].append(tuple(names))
    return schema


def load_schema(manifest):
    """{table: {column: Column}} from the file named by [database] schema, or None when the manifest names none."""
    db = (manifest or {}).get("database")
    if not db or "schema" not in db:
        return None
    path = os.path.join(os.path.dirname(manifest["path"]), db["schema"])
    try:
        text = open(path, encoding="utf-8").read()
    except OSError as e:
        return ("error", f"the schema file {db['schema']!r} named in [database] cannot be read: {e.strerror or e}")
    try:
        return parse_schema_text(text)
    except ValueError as e:
        return ("error", f"the schema file {db['schema']!r}: {e}")


def tokens(sql):
    out, i = [], 0
    while i < len(sql):
        m = TOKEN.match(sql, i)
        if not m:
            if sql[i:].strip() == "":
                break
            return None
        i = m.end()
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
    return _replace_into(_drop_collate(_drop_nulls_order(out)))


def _drop_nulls_order(out):
    """`NULLS FIRST` and `NULLS LAST` after an ORDER BY are a modifier of the sort (SQLite 3.30 and later), not columns,
    so the pair is dropped here. Before any ORDER BY, `nulls` is still a column name."""
    seen_order, keep, i = False, [], 0
    while i < len(out):
        k, v = out[i]
        if k == "id" and v.lower() == "order":
            seen_order = True
        if (seen_order and k == "id" and v.lower() == "nulls" and i + 1 < len(out)
                and out[i + 1][0] == "id" and out[i + 1][1].lower() in ("first", "last")):
            i += 2
            continue
        keep.append(out[i])
        i += 1
    return keep


def _calls_any(sql, names):
    toks = tokens(sql) or []
    return any(k == "id" and v.lower() in names and i + 1 < len(toks) and toks[i + 1][1] == "("
               for i, (k, v) in enumerate(toks))


def _replace_into(out):
    """`REPLACE INTO t ...` is SQLite's shorthand for `INSERT OR REPLACE INTO t ...`, so the checker reads it as an INSERT."""
    if len(out) > 1 and out[0][0] == "id" and out[0][1].lower() == "replace" and out[1][0] == "id" and out[1][1].lower() == "into":
        return [("id", "insert")] + out[1:]
    return out


def _drop_collate(out):
    """`COLLATE name` changes how text compares, and moxie types text the same either way, so the checker drops the
    collation's name (the runtime still runs the statement as written)."""
    keep, i = [], 0
    while i < len(out):
        if out[i][0] == "id" and out[i][1].lower() == "collate" and i + 1 < len(out) and out[i + 1][0] == "id":
            i += 2
            continue
        keep.append(out[i])
        i += 1
    return keep


def uses_json(sql):
    """Whether the statement calls one of the JSON functions, so the runtime must check for JSON1 first."""
    return _calls_any(sql, JSON_FUNCTIONS)


def uses_math(sql):
    """Whether the statement calls one of the math functions, so the runtime must check for them first."""
    return _calls_any(sql, MATH_FUNCTIONS)


def near(word, choices):
    m = difflib.get_close_matches(word, list(choices), n=1)
    return f" (did you mean `{m[0]}`?)" if m else ""


def _has_group_by(toks, at):
    """Whether the SELECT that owns the HAVING at index `at` has a GROUP BY: scan back to its SELECT at the same depth."""
    depth = 0
    for j in range(at - 1, -1, -1):
        v = toks[j][1]
        if v == ")":
            depth += 1
        elif v == "(":
            if depth == 0:
                return False
            depth -= 1
        elif depth == 0 and toks[j][0] == "id" and v.lower() == "select":
            return _group_between(toks, j, at)
    return False


def _group_between(toks, start, end):
    depth = 0
    for j in range(start, end):
        v = toks[j][1]
        if v == "(":
            depth += 1
        elif v == ")":
            depth -= 1
        elif depth == 0 and toks[j][0] == "id" and v.lower() == "group" and j + 1 < end and toks[j + 1][1].lower() == "by":
            return True
    return False


def _text_of(run):
    return " ".join(v for _, v in run)


# Statements outside queries and data changes. They are not typed; SQLite checks them against the schema's tables at
# compile time (_sqlite_problems), and they can fail at run time. Schema changes make the checked types of later queries
# wrong, and the row check in sqlrt catches that at run time.
SCHEMA_AND_MAINTENANCE = {"create", "drop", "alter", "pragma", "attach", "detach", "analyze", "vacuum", "explain", "reindex"}
# moxie owns transactions (sqlrt's transaction and the savepoints of RETURNING writes), so a block may not start one
TRANSACTION_WORDS = {"begin", "commit", "end", "rollback", "savepoint", "release"}
_SQLITE_TYPE = {"Int": "INTEGER", "Float": "REAL", "String": "TEXT", "Bool": "BOOLEAN"}


_PLACEHOLDER = re.compile(r"('(?:[^']|'')*')|\?|\$\w+|:\w+")


def _placeholders_as_null(sql):
    """The statement with each parameter (`?`, `$name`, `:name`) written as NULL, so SQLite can compile it unbound.
    A quoted string is left as it is."""
    return _PLACEHOLDER.sub(lambda m: m.group(1) or "NULL", sql)


def _sqlite_error(sql, schema):
    """SQLite's error for a statement, as SQLite words it, or None. A scratch in-memory database holds the schema's
    tables, and EXPLAIN compiles the statement without running it."""
    import sqlite3          # not imported at load: the browser build (Pyodide) has no sqlite3
    db = sqlite3.connect(":memory:")
    try:
        for table, cols in schema.items():
            defs = ", ".join(f"{c} {_SQLITE_TYPE[col.type]}" for c, col in cols.items())
            db.execute(f"CREATE TABLE {table} ({defs})")
        text = sql if sql.lstrip().lower().startswith("explain") else "EXPLAIN " + sql
        try:
            db.execute(text)
        except sqlite3.Error as e:
            return str(e)
        return None
    finally:
        db.close()


def _is_syntax(err):
    return "syntax error" in err or "incomplete input" in err


def _sqlite_problems(sql, schema):
    """SQLite's own check of a statement that is not typed, as a list of messages."""
    err = _sqlite_error(sql, schema)
    if err is None:
        return []
    if _is_syntax(err):
        from .sqlpipe import _syntax_words
        return [_syntax_words(err)]
    return [f"SQLite rejects this statement: {err}"]


_OVER_WORD = re.compile(r"\b(over|row_number|rank|dense_rank|percent_rank|cume_dist|ntile|lag|lead|first_value|last_value|nth_value)\b", re.IGNORECASE)


def check_sql_text(sql, schema):
    """Problems in one statement. A statement with a window (OVER) that the checker finds nothing wrong with is compiled by
    SQLite as well, which reports the window rules the checker does not follow (misuse, frame shape, and the rest)."""
    probs = _check_sql_text(sql, schema)
    if not probs and _OVER_WORD.search(sql):
        probs = _sqlite_problems(sql, schema)
    return probs


def _check_sql_text(sql, schema):
    """Problems in one statement (a list of messages)."""
    toks = tokens(sql)
    if toks is None:
        return ["this SQL has a character outside the accepted subset"]
    if not toks:
        return ["an empty `sql` block"]
    first = toks[0][1].lower() if toks[0][0] == "id" else ""
    if first in TRANSACTION_WORDS:
        return [f"`{toks[0][1]}` is not in the accepted SQL: moxie manages transactions, so a `sql` block cannot begin, commit, or roll one back"]
    if first in SCHEMA_AND_MAINTENANCE:
        return _sqlite_problems(sql, schema)
    if first not in ("select", "insert", "update", "delete", "with"):
        return [f"`{toks[0][1]}` is not in the accepted SQL: a `sql` block holds SELECT, INSERT, UPDATE, DELETE, or one of the statements in the spec"]
    if first == "with":
        # each CTE is checked against the names before it, then the main statement against all of them
        from .sqltypes import _with_parts, cte_columns, analyze as type_of
        ctes, main, syn = _with_parts(toks)
        if syn:
            return syn
        env, probs = copy_schema(schema), []
        for name, cols, body in ctes:
            probs += check_sql_text(_text_of(body), env)
            _, shape = type_of(_text_of(body), env)
            env[name] = cte_columns(name, shape, cols, schema, probs)
        return probs + check_sql_text(_text_of(main), env)
    from .sqltypes import _inline_derived
    toks, schema, _, probs = _inline_derived(toks, schema, None)
    # a WITH clause inside a subquery is checked in its own scope: the names of the enclosing statement are visible to
    # it, and its own CTEs shadow them, as in SQLite. The enclosing statement sees only a placeholder for it.
    nested_probs, out, i, found = [], [], 0, False
    while i < len(toks):
        if toks[i][1] == "(" and i + 1 < len(toks) and toks[i + 1][0] == "id" and toks[i + 1][1].lower() == "with":
            depth, close = 0, i
            for j in range(i, len(toks)):
                if toks[j][1] == "(":
                    depth += 1
                elif toks[j][1] == ")":
                    depth -= 1
                    if depth == 0:
                        close = j
                        break
            nested_probs.extend(check_sql_text(_text_of(toks[i + 1:close]), schema))
            out.extend([toks[i], ("id", "select"), ("id", "null"), toks[close]])
            found = True
            i = close + 1
            continue
        out.append(toks[i])
        i += 1
    if found:
        return probs + nested_probs + check_sql_text(_text_of(out), schema)
    for i, (k, v) in enumerate(toks):
        if k == "id" and v.lower() == "x" and i + 1 < len(toks) and toks[i + 1][0] == "str":
            probs.append("a BLOB literal (x'...') is not in the accepted SQL: moxie has no blob type")
        if k == "id" and v.lower() == "is":
            after = [t[1].lower() for t in toks[i + 1:i + 3]]
            if after[:1] == ["distinct"] or after[:2] == ["not", "distinct"]:
                probs.append("IS DISTINCT FROM is not in the accepted SQL subset: it needs SQLite 3.39, and moxie's floor is 3.35")
        if k == "id" and v.lower() == "having" and not _has_group_by(toks, i):
            probs.append("HAVING without GROUP BY is not in the accepted SQL subset: it needs SQLite 3.39, and moxie's floor is 3.35")
        if k == "id" and v.lower() in REJECTED:
            probs.append(f"{REJECTED[v.lower()]} is not in the accepted SQL subset (SELECT with WHERE, JOIN, LEFT JOIN, UNION, GROUP BY, HAVING, DISTINCT, COUNT/SUM/MIN/MAX/AVG, CASE, ORDER BY, LIMIT, OFFSET, and INSERT, UPDATE, DELETE)")
        if (k == "id" and i + 1 < len(toks) and toks[i + 1][1] == "(" and v.lower() not in KEYWORDS
                and v.lower() not in FUNCTION_NAMES and v.lower() not in ("over", "filter", "window")
                and not (i > 0 and toks[i - 1][1].lower() == "into")):
            probs.append(f"function `{v}` is not in the accepted SQL subset (the functions the spec lists, section 21)")
    if probs:
        return probs
    conflict = [i for i, (k, v) in enumerate(toks) if k == "id" and v.lower() == "on" and i + 1 < len(toks) and toks[i + 1][1].lower() == "conflict"]
    if conflict and not any(k == "id" and v.lower() == "values" for k, v in toks[:conflict[0]]):
        # SQLite reads ON as a join unless the SELECT has a WHERE, so it needs one before the clause
        sel = [i for i, (k, v) in enumerate(toks[:conflict[0]]) if k == "id" and v.lower() == "select"]
        if not sel or not any(k == "id" and v.lower() == "where" for k, v in toks[sel[0]:conflict[0]]):
            return ["ON CONFLICT after INSERT ... SELECT needs a WHERE clause in the SELECT (WHERE true, for example), as SQLite requires"]
    # tables: after FROM, JOIN, INTO, UPDATE; an alias follows (optionally after AS)
    aliases, used = {}, []
    i = 0
    while i < len(toks):
        k, v = toks[i]
        if k == "id" and v.lower() in ("from", "join", "into", "update") and not (i > 0 and toks[i - 1][1].lower() == "do") and i + 1 < len(toks) and toks[i + 1][0] == "id":
            name = toks[i + 1][1]
            used.append(name)
            alias = name
            j = i + 2
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() == "as" and j + 1 < len(toks):
                j += 1
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() not in KEYWORDS:
                alias = toks[j][1]
            aliases[alias] = name
            aliases.setdefault(name, name)
            i = j
            continue
        i += 1
    for t in used:
        if t not in schema:
            probs.append(f"unknown table `{t}`" + near(t, schema) + f" (the schema has {', '.join(sorted(n for n in schema if not n.startswith(('moxie_subquery_', 'moxie_pipe_')))) or 'no tables'})")
    if probs:
        return probs
    if first == "insert" and any(k == "id" and v.lower() == "on" and i + 1 < len(toks) and toks[i + 1][1].lower() == "conflict"
                                 for i, (k, v) in enumerate(toks)):
        aliases["excluded"] = used[0]
    cols = {c for t in used for c in schema[t]}
    select_aliases = set()
    for i, (k, v) in enumerate(toks):
        if k == "id" and v.lower() == "as" and i + 1 < len(toks) and toks[i + 1][0] == "id":
            select_aliases.add(toks[i + 1][1])
    skip = _window_word_skips(toks)
    for i, (k, v) in enumerate(toks):
        if k == "id" and v.lower() in ("from", "join", "into", "update") and not (i > 0 and toks[i - 1][1].lower() == "do") and i + 1 < len(toks):
            skip.add(i + 1)
            j = i + 2
            if j < len(toks) and toks[j][1].lower() == "as":
                skip.add(j)
                j += 1
            if j < len(toks) and toks[j][0] == "id" and toks[j][1].lower() not in KEYWORDS:
                skip.add(j)
        if k == "id" and v.lower() == "as" and i + 1 < len(toks):
            skip.add(i + 1)
    for i, (k, v) in enumerate(toks):
        if k != "id" or i in skip or v.lower() in KEYWORDS:
            continue
        if i + 1 < len(toks) and toks[i + 1][1] == "(":
            continue                                         # a function call
        if i + 1 < len(toks) and toks[i + 1][1] == "." and i + 2 < len(toks):
            if v not in aliases:
                probs.append(f"unknown table or alias `{v}`")
            else:
                col = toks[i + 2][1]
                tcols = schema[aliases[v]]
                if col != "*" and col not in tcols:
                    probs.append(f"unknown column `{col}` in table `{aliases[v]}`" + near(col, tcols) + f" (its columns are {', '.join(tcols)})")
            skip.add(i + 2)
            continue
        if i > 0 and toks[i - 1][1] == ".":
            continue
        if v in aliases or v in select_aliases:
            continue
        if v not in cols:
            allc = sorted(cols)
            names = ["the unnamed subquery" if u.startswith("moxie_subquery_") else u for u in sorted(set(used))]
            probs.append(f"unknown column `{v}`" + near(v, cols) + f" (in {', '.join(names)}: {', '.join(allc)})")
    return probs


def _syntax_line(n, text, msg):
    """The source line of the token that SQLite's syntax error sits on, in a plain `sql` block, or None when it cannot
    tell. The statement is compiled one prefix at a time, ending at each token: the first prefix that SQLite rejects
    with a syntax error other than "incomplete input" ends with the bad token. An unfinished statement is at its last
    token."""
    from .sqlpipe import _mask_and_clean
    first = getattr(n, "body_line", 0)
    if not first:
        return None
    mask, _ = _mask_and_clean(text)
    import sqlite3
    db = sqlite3.connect(":memory:")
    try:
        for m in re.finditer(r"\S+", mask):
            end = m.end()
            try:
                db.execute("EXPLAIN " + _placeholders_as_null(text[:end]))
            except sqlite3.Error as e:
                err = str(e)
                if "syntax error" in err and "incomplete input" not in err:
                    return first + text.count("\n", 0, end)
    finally:
        db.close()
    if "incomplete input" in msg:
        return first + text.rstrip().count("\n")
    return None


def _plain_syntax_message(n, text, ln, err):
    """A syntax error in a plain `sql` block, with the source line it is on quoted, so the reader sees the text itself."""
    from .sqlpipe import _syntax_words, _shown
    phrase = _syntax_words(err)
    lines = text.split("\n")
    idx = ln - getattr(n, "body_line", ln)
    if not (0 <= idx < len(lines)) or not lines[idx].strip():
        return phrase[0].upper() + phrase[1:]
    where = "after this line" if err == "incomplete input" else "on this line"
    return f"{phrase[0].upper() + phrase[1:]}, {where}: `{_shown(lines[idx], 80)}`"


def sql_diags(prog, manifest):
    """Diag-like (line, message) pairs for every `sql(...)` block in the program. A block that uses pipe syntax which
    needs the schema is rewritten here first; a pipe error is reported in place of the block's own checks."""
    schema = load_schema(manifest)
    if isinstance(schema, tuple):
        return [(1, schema[1])]
    from .ast import N, SqlE
    from .effects import _children
    out = []
    todo = [prog]
    try:
        import sqlite3  # noqa: F401
        has_sqlite = True
    except ImportError:                  # the browser build (Pyodide) has no sqlite3
        has_sqlite = False
    resolve_node = None                  # sqlpipe imports sqlite3, so it is loaded only for a program that has a sql block
    while todo:
        n = todo.pop()
        if n.__class__ is SqlE and not has_sqlite:
            out.append((getattr(n, "line", 0), "a sql block needs SQLite, which is not available in this build of Moxie"))
            continue
        if n.__class__ is SqlE:
            if resolve_node is None:
                from .sqlpipe import resolve_node
            err = resolve_node(n, schema)
            if err:
                msg, ln = err
                out.append((ln or getattr(n, "line", 0), msg))
            elif schema is not None:
                text = "".join(p if isinstance(p, str) else " ? " for p in n.parts or [])
                probs = check_sql_text(text, schema)
                # A pipe block's operators are checked by this module's own parser, which is looser than SQLite's
                # grammar, so SQLite compiles the rewritten statement too: a syntax error is reported here, not at run time.
                if not probs:
                    # Every block is compiled by SQLite too, so a syntax error in plain SQL is reported at check time,
                    # not at run time. A plain block's other SQLite errors (unknown names) are the checker's own.
                    err = _sqlite_error(_placeholders_as_null(text), schema)
                    if n.param_src is None:
                        if err is not None and _is_syntax(err):
                            ln = _syntax_line(n, text, err) or getattr(n, "line", 0)
                            out.append((ln, _plain_syntax_message(n, text, ln, err)))
                        probs = []
                    else:
                        probs = _sqlite_problems(_placeholders_as_null(text), schema)
                for msg in probs:
                    out.append((getattr(n, "line", 0), msg))
                from .sqltypes import analyze
                problems, shape = analyze(text, schema, getattr(n, "param_types", None))
                n.row_shape = shape
                for msg in problems:
                    out.append((getattr(n, "line", 0), msg))
        todo.extend(_children(n))
    return out