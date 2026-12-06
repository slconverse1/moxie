"""SQL support: `sql(conn):` blocks and `transaction(conn)(tx):` on stdlib sqlite3.

The Spec's checked SQL subset is a compile-time rule; at run time the text goes to sqlite
with `$name` / `${expr}` turned into bound parameters, so there is no injection.
"""
import sqlite3
from .values import *   # noqa
from .core import *   # noqa
from .calls import END
from .streams import StreamV
from .sqltypes import statement_kind, writes
from .sqlcheck import uses_json, uses_math

SQL_CODE = 40   # error code for database errors


class ConnV:
    """A Connection resource. One owner; a transaction handle `tx` is a borrow of it."""
    __slots__ = ("db", "path", "in_tx", "closed", "tx_of", "pools")
    tname_ = "Connection"

    def __init__(self, db, path, tx_of=None):
        self.db = db
        self.path = path
        self.in_tx = False
        self.closed = False
        self.tx_of = tx_of
        self.pools = None

    def drop(self, sched=None):
        if self.tx_of is None and not self.closed:
            self.closed = True
            if self.pools is not None:
                self.pools.release("Connection")
            try:
                self.db.close()
            except Exception:
                pass

    def raw(self):
        return self.tx_of.db if self.tx_of is not None else self.db


# The oldest SQLite that moxie runs on. The checker accepts only SQL that this version supports, so a program
# that passes the checker runs on every machine that meets the floor.
SQLITE_FLOOR = (3, 35, 0)


def floor_problem(version_info):
    """None when the SQLite library is at or above SQLITE_FLOOR, else the message that says so."""
    if tuple(version_info) >= SQLITE_FLOOR:
        return None
    have = ".".join(str(n) for n in version_info)
    need = ".".join(str(n) for n in SQLITE_FLOOR)
    return f"this Python uses SQLite {have}, but moxie needs SQLite {need} or newer: install a newer SQLite library"


def open_connection(path):
    try:
        db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    except sqlite3.Error as e:
        return Err(make_error(SQL_CODE, f"cannot open database: {e}"))
    problem = floor_problem(sqlite3.sqlite_version_info)
    if problem:
        db.close()
        return Err(make_error(SQL_CODE, problem))
    return Ok(ConnV(db, path))


def to_sql_param(v):
    if v is True:
        return 1
    if v is False:
        return 0
    if v is UNIT or v is None:
        return None
    if isinstance(v, (Char, Kw)):
        return str(v)
    if isinstance(v, Dec):
        return str(v.v)
    if isinstance(v, (int, float, str, bytes)):
        return int(v) if isinstance(v, int) else v
    raise Abort(f"cannot bind a {type_name(v)} as a SQL parameter")


def from_sql(x):
    return UNIT if x is None else x


def count_problem(names, shape):
    """None when the query's columns are the checked ones in number, else the message that says they are not."""
    if len(names) == len(shape):
        return None
    return (f"the database no longer matches the checked schema: the query returned {len(names)} "
            f"columns and the program expects {len(shape)} ({', '.join(n for n, _, _ in shape)}); "
            f"run `moxie schema --sql --check`")


def value_problem(x, col):
    """None when the database value x fits the checked column (name, type, nullable), else the message that says not."""
    name, t, nullable = col
    if x is None:
        return None if nullable else f"column `{name}` is NULL, but the checked type does not allow NULL"
    if t == "Bool":
        return None if x in (0, 1) else f"column `{name}` is a Bool, but the database holds {x!r}"
    if t == "Int":
        ok = isinstance(x, int) and not isinstance(x, bool)
        return None if ok else f"column `{name}` is an Int, but the database holds {x!r}; the schema no longer matches the data"
    if t == "Float":
        return None if isinstance(x, (int, float)) else \
            f"column `{name}` is a Float, but the database holds {x!r}; the schema no longer matches the data"
    if t == "String":
        return None if isinstance(x, str) else \
            f"column `{name}` is a String, but the database holds {x!r}; the schema no longer matches the data"
    return None


def rows_problem(names, rows, shape):
    """None when a finished statement's rows fit the checked shape, else the first message that says they do not."""
    if shape is None:
        return None
    problem = count_problem(names, shape)
    if problem:
        return problem
    for row in rows:
        for x, col in zip(row, shape):
            problem = value_problem(x, col)
            if problem:
                return problem
    return None


class SqlIter:
    """A lazy stream over a query's rows; each terminal re-sends the query.

    With `shape` (the checked columns: (name, type, nullable) in order), each row is a tuple whose fields have the
    checked types: a nullable column is an Option, a Bool column reads 0 and 1 as false and true. Without it, rows are
    the raw values, as before."""

    def __init__(self, db, text, params, shape=None, option=None, buffered=None, line=0):
        if buffered is not None:
            self.cur = buffered
        else:
            self.cur = db.cursor()
            try:
                self.cur.execute(text, params)
            except sqlite3.Error as e:
                raise Abort(f"database error: {e}", line)
        self.names = [d[0] for d in (self.cur.description or [])]
        self.line = line
        self.shape = shape
        self.option = option
        if shape is not None:
            if option is None:
                raise Abort("the Option type is not loaded, so a typed query cannot return its rows", line)
            problem = count_problem(self.names, shape)
            if problem:
                raise Abort(problem, line)
            self.names = [name for name, _, _ in shape]

    def nxt(self):
        try:
            row = self.cur.fetchone()
        except sqlite3.Error as e:
            raise Abort(f"database error mid-stream: {e}", line)
        if row is None:
            self.cur.close()
            return Done(END)
        if self.shape is None:
            return Done(TupleV([from_sql(x) for x in row], list(self.names)))
        return Done(TupleV([self._typed(x, col) for x, col in zip(row, self.shape)], list(self.names)))

    def _typed(self, x, col):
        problem = value_problem(x, col)
        if problem:
            raise Abort(problem, self.line)
        name, t, nullable = col
        if x is None:
            return EnumV(self.option, "None", [], None)
        if t == "Bool":
            x = x == 1
        elif t == "Float":
            x = float(x)
        return EnumV(self.option, "Some", [x], ["value"]) if nullable else x


class Buffered:
    """The rows of a statement that has already run, read out at once. A write with RETURNING runs once, so a stream
    over it reads these rows rather than running the statement again."""

    def __init__(self, rows, description):
        self.rows = rows
        self.description = description
        self.pos = 0

    def fetchone(self):
        if self.pos >= len(self.rows):
            return None
        self.pos += 1
        return self.rows[self.pos - 1]

    def close(self):
        pass


def feature_problem(db, stmt):
    """None when the library has every optional feature the statement uses (JSON1 for the JSON functions, the math
    functions for the math ones), else the message that says which one is missing."""
    if uses_json(stmt) and not _has(db, "select json_valid('[]')"):
        return ("this SQLite library has no JSON functions (JSON1), and this sql block uses one: "
                "install a SQLite library built with JSON1")
    if uses_math(stmt) and not _has(db, "select sqrt(1)"):
        return ("this SQLite library has no math functions, and this sql block uses one: "
                "install a SQLite library built with math functions (SQLITE_ENABLE_MATH_FUNCTIONS)")
    return None


def _has(db, probe):
    try:
        db.execute(probe).fetchone()
        return True
    except sqlite3.Error:
        return False


def sql_op(I, n, env):
    conn = yield from I.ev(n.conn, env)
    if conn.__class__ is not ConnV:
        raise Abort(f"sql(...) needs a Connection, not {type_name(conn)}", n.line)
    if conn.closed:
        raise Abort("the Connection is closed", n.line)
    if getattr(n, "pipe_pending", False):
        from .sqlpipe import resolve_node
        from .sqlcheck import load_schema
        schema = load_schema(getattr(I, "manifest", None))
        err = resolve_node(n, schema if isinstance(schema, dict) else None)
        if err:
            msg, ln = err
            raise Abort(msg, ln or n.line)
    text = []
    params = []
    src = getattr(n, "param_src", None)
    if src is None:
        for part in n.parts:
            if isinstance(part, tuple):
                v = yield from I.ev(part[1], env)
                text.append("?")
                params.append(to_sql_param(v))
            else:
                text.append(part)
    else:
        # a rewritten pipe block: each parameter is evaluated once, in the order it appears in the pipe text, and
        # bound in the order the SQL it became uses it (src gives each placeholder's source position)
        exprs = [part[1] for part in n.parts if isinstance(part, tuple)]
        first = {}
        for j, k in enumerate(src):
            first.setdefault(k, exprs[j])
        vals = {}
        for k in sorted(first):
            vals[k] = yield from I.ev(first[k], env)
        j = 0
        for part in n.parts:
            if isinstance(part, tuple):
                text.append("?")
                params.append(to_sql_param(vals[src[j]]))
                j += 1
            else:
                text.append(part)
    stmt = "".join(text).strip()
    # a query is a switching point for the scheduler
    yield ("tick",)
    db = conn.raw()
    problem = feature_problem(db, stmt)
    if problem:
        raise Abort(problem, n.line)
    if statement_kind(stmt) == "rows":
        shape = getattr(n, "row_shape", None)
        option = I.enums["Option"].et if "Option" in I.enums else None
        if writes(stmt):
            # An INSERT, UPDATE, or DELETE with RETURNING changes the database once, here, and its rows are read now.
            # The write and the check of its rows are one savepoint: a row that does not fit the checked shape rolls
            # the write back, so the database is never left changed by a program that then aborts.
            if shape is not None and option is None:
                raise Abort("the Option type is not loaded, so a typed query cannot return its rows", line)
            db.execute("SAVEPOINT moxie_write")
            try:
                cur = db.execute(stmt, params)
                rows = cur.fetchall()
                description = cur.description
                cur.close()
            except sqlite3.Error as e:
                db.execute("ROLLBACK TO moxie_write")
                db.execute("RELEASE moxie_write")
                return Err(make_error(SQL_CODE, str(e)))
            names = [d[0] for d in (description or [])]
            problem = rows_problem(names, rows, shape)
            if problem:
                db.execute("ROLLBACK TO moxie_write")
                db.execute("RELEASE moxie_write")
                raise Abort(problem)
            db.execute("RELEASE moxie_write")
            return Ok(StreamV(lambda: SqlIter(db, stmt, params, shape, option,
                                              buffered=Buffered(rows, description), line=n.line)))
        return Ok(StreamV(lambda: SqlIter(db, stmt, params, shape, option, line=n.line)))
    # rowcount is -1 for a statement that starts with WITH, so the changes are counted from the connection
    before = db.total_changes
    try:
        cur = db.execute(stmt, params)
        cur.close()
    except sqlite3.Error as e:
        return Err(make_error(SQL_CODE, str(e)))
    return Ok(db.total_changes - before)


def transaction(I, a, kw):
    """transaction(conn)(tx): body. Ok commits; Err (including `?`) rolls back."""
    conn, fn = a[0], a[-1]
    if conn.__class__ is not ConnV or conn.tx_of is not None:
        raise Abort("transaction needs a Connection (transactions don't nest)")
    if conn.in_tx:
        raise Abort("transactions don't nest")
    iso = kw.get("isolation")
    begin = "BEGIN IMMEDIATE" if iso is not None and str(iso).lstrip("#") == "serializable" else "BEGIN"
    try:
        conn.db.execute(begin)
    except sqlite3.Error as e:
        return Err(make_error(SQL_CODE, str(e)))
    conn.in_tx = True
    tx = ConnV(None, conn.path, tx_of=conn)
    try:
        r = yield from I.apply(fn, [tx])
    except BaseException:
        conn.db.execute("ROLLBACK")
        conn.in_tx = False
        raise
    finally:
        tx.closed = True        # `tx` is a borrow valid only inside the lambda
    conn.in_tx = False
    try:
        if isinstance(r, EnumV) and r.et is RESULT_T and r.case == "Ok":
            conn.db.execute("COMMIT")
        else:
            conn.db.execute("ROLLBACK")
    except sqlite3.Error as e:
        return Err(make_error(SQL_CODE, str(e)))
    return r
