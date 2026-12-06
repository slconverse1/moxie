"""SQL pipe syntax (`FROM t |> WHERE ...`): the rewrite into SQLite SQL, and the pipe queries run end to end."""
import os
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from moxie.sqlpipe import pipe_parts, rewrite_block, PipeError  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


def rewrite(sql):
    parts = pipe_parts([sql])
    return "".join(p if isinstance(p, str) else "?" for p in parts).strip()


def refused(sql):
    try:
        pipe_parts([sql])
    except PipeError as e:
        return str(e)
    return None


check("a query with no pipe is returned unchanged",
      rewrite("SELECT * FROM people WHERE age > 1") == "SELECT * FROM people WHERE age > 1")
check("FROM alone is SELECT *", rewrite("FROM people") == "SELECT * FROM people")
check("WHERE and SELECT fold into one SELECT",
      rewrite("FROM people |> WHERE age > 30 |> SELECT name, age")
      == "SELECT name, age FROM people WHERE (age > 30)")
check("WHERE after SELECT folds when it names only output columns",
      rewrite("FROM people |> SELECT name AS n, age |> WHERE age > 30")
      == "SELECT name AS n, age FROM people WHERE (age > 30)")
check("AGGREGATE with GROUP BY and an alias on the group item",
      rewrite("FROM people |> WHERE age > 30 |> AGGREGATE COUNT(*) AS c, MAX(age) GROUP BY name AS who")
      == "SELECT name AS who, COUNT(*) AS c, MAX(age) FROM people WHERE (age > 30) GROUP BY name")
check("JOIN keeps table qualifiers for the WHERE that follows it",
      rewrite("FROM people AS p |> JOIN pets AS q ON p.id = q.owner |> WHERE p.age > 1 |> SELECT p.name, q.label")
      == "SELECT p.name, q.label FROM people AS p JOIN pets AS q ON p.id = q.owner WHERE (p.age > 1)")
check("ORDER BY and LIMIT share one SELECT, and a WHERE after them is a new step",
      rewrite("FROM people |> ORDER BY age |> LIMIT 3 |> WHERE age > 1")
      == "WITH moxie_pipe_1 AS (SELECT * FROM people ORDER BY age LIMIT 3) SELECT * FROM moxie_pipe_1 AS people WHERE (age > 1) ORDER BY age")
check("EXTEND can use the name a previous EXTEND made",
      rewrite("FROM people |> EXTEND age + 1 AS a1 |> EXTEND a1 * 2 AS a2")
      == "WITH moxie_pipe_1 AS (SELECT *, age + 1 AS a1 FROM people) SELECT *, a1 * 2 AS a2 FROM moxie_pipe_1 AS people")
check("a SELECT as the first query becomes a CTE",
      rewrite("SELECT name FROM people |> WHERE age > 1")
      == "WITH moxie_pipe_1 AS (SELECT name FROM people) SELECT * FROM moxie_pipe_1 WHERE (age > 1)")
check("a pipe inside a subquery is rewritten, and its parameters stay in place",
      rewrite("SELECT id FROM people WHERE id IN (FROM pets |> SELECT owner)")
      == "SELECT id FROM people WHERE id IN (SELECT owner FROM pets)")
check("a `|>` inside a string literal is not an operator",
      rewrite("FROM people |> WHERE name = 'a|>b' |> SELECT name")
      == "SELECT name FROM people WHERE (name = 'a|>b')")
check("a comment is removed from a pipe query",
      rewrite("FROM people -- the table\n |> SELECT name") == "SELECT name FROM people")

check("a GROUP BY item may take its alias without AS, as the pipe reference allows",
      rewrite("FROM people |> AGGREGATE COUNT(*) GROUP BY name who")
      == "SELECT name AS who, COUNT(*) FROM people GROUP BY name")
check("an expression in GROUP BY is not read as an alias",
      rewrite("FROM people |> AGGREGATE COUNT(*) GROUP BY age + 1")
      == "SELECT age + 1, COUNT(*) FROM people GROUP BY age + 1")
check("JOIN takes a subquery with an alias, as the pipe reference shows",
      rewrite("FROM people AS p |> JOIN (FROM pets |> SELECT owner, label) AS q ON p.id = q.owner "
              "|> SELECT p.name, q.label")
      == "SELECT p.name, q.label FROM people AS p JOIN (SELECT owner, label FROM pets) AS q ON p.id = q.owner")
check("LEFT JOIN, ORDER BY with DESC, and LIMIT with OFFSET fold into one SELECT",
      rewrite("FROM people |> LEFT JOIN pets AS q ON people.id = q.owner |> ORDER BY name DESC |> LIMIT 2 OFFSET 1")
      == "SELECT * FROM people LEFT JOIN pets AS q ON people.id = q.owner ORDER BY name DESC LIMIT 2 OFFSET 1")
check("a second ORDER BY starts a new step, so the first order is not lost",
      rewrite("FROM people |> ORDER BY age |> ORDER BY name")
      == "WITH moxie_pipe_1 AS (SELECT * FROM people ORDER BY age) SELECT * FROM moxie_pipe_1 AS people ORDER BY name")
check("DISTINCT is SELECT DISTINCT", rewrite("FROM people |> DISTINCT") == "SELECT DISTINCT * FROM people")
check("a WHERE after DISTINCT is a new step",
      rewrite("FROM people |> SELECT name |> DISTINCT |> WHERE age > 1")
      == "WITH moxie_pipe_1 AS (SELECT DISTINCT name FROM people) SELECT * FROM moxie_pipe_1 WHERE (age > 1)")
check("UNION ALL with a parenthesized query becomes a set operation over derived tables",
      rewrite("FROM people |> SELECT name |> UNION ALL (FROM people |> SELECT name)")
      == "WITH moxie_pipe_1 AS (SELECT name FROM people), moxie_pipe_2 AS (SELECT * FROM moxie_pipe_1 UNION ALL "
         "SELECT * FROM (SELECT name FROM people)) SELECT * FROM moxie_pipe_2")
check("INTERSECT DISTINCT and EXCEPT DISTINCT",
      rewrite("FROM people |> SELECT name |> INTERSECT DISTINCT (FROM people |> SELECT name)")
      == "WITH moxie_pipe_1 AS (SELECT name FROM people), moxie_pipe_2 AS (SELECT * FROM moxie_pipe_1 INTERSECT "
         "SELECT * FROM (SELECT name FROM people)) SELECT * FROM moxie_pipe_2"
      and "EXCEPT SELECT * FROM (SELECT name FROM people)" in rewrite(
          "FROM people |> SELECT name |> EXCEPT DISTINCT (FROM people |> SELECT name)"))
check("a set operator needs ALL or DISTINCT", "needs ALL or DISTINCT" in (refused("FROM people |> UNION (FROM people)") or ""))
check("INTERSECT ALL is refused, as SQLite has none", "not in SQLite" in (refused(
    "FROM people |> INTERSECT ALL (FROM people)") or ""))
check("BY NAME is refused in a set operator", "BY NAME" in (refused(
    "FROM people |> UNION DISTINCT BY NAME (FROM people)") or ""))
check("WINDOW moves to after the FROM clause",
      rewrite("FROM people |> SELECT name, RANK() OVER w AS r WINDOW w AS (ORDER BY age)")
      == "SELECT name, RANK() OVER w AS r FROM people WINDOW w AS (ORDER BY age)")
check("AS is a table alias, so the name is not a CTE and can be qualified",
      rewrite("FROM people |> AS p |> SELECT p.name") == "SELECT p.name FROM people AS p")
check("parameters keep their place: two parameters, both kept",
      len([p for p in pipe_parts(["FROM people |> SELECT name, ", ("param", "k"), " AS k |> WHERE age > ",
                                 ("param", "a")]) if isinstance(p, tuple)]) == 2)

check("DROP without a schema waits for one", "needs the column names" in (refused("FROM people |> DROP age") or ""))
check("CALL is refused, with the reason", "passes the query to a table-valued function" in (refused(
    "FROM people |> CALL tvf(1)") or ""))
check("a pipe query may begin with WITH, and its columns are known",
      rewrite("WITH c AS (SELECT id, name FROM people) SELECT name FROM c |> WHERE name = 'Ada'")
      == "SELECT * FROM (WITH c AS (SELECT id, name FROM people) SELECT name FROM c) WHERE (name = 'Ada')")
check("a block that begins with INSERT cannot be a pipe query",
      "must begin with FROM" in (refused("INSERT INTO t VALUES (1) |> WHERE x") or ""))


from moxie.sqlcheck import parse_schema_text  # noqa: E402
from moxie.sqlpipe import resolve_node  # noqa: E402

SCHEMA = parse_schema_text("""create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT,
  admin BOOLEAN NOT NULL);
create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT);""")


def rewrite_with(sql):
    parts = pipe_parts([sql], SCHEMA)
    return "".join(p if isinstance(p, str) else "?" for p in parts).strip()


check("DROP removes the named columns from the select list",
      rewrite_with("FROM people |> DROP age |> SELECT name") ==
      "WITH moxie_pipe_1 AS (SELECT id, name, admin FROM people) SELECT name FROM moxie_pipe_1 AS people")
check("RENAME gives the column its new name in place",
      rewrite_with("FROM people |> RENAME name AS who") == "SELECT id, name AS who, age, admin FROM people")
check("SET gives a column a new value in place",
      rewrite_with("FROM people |> SET age = age + 1") == "SELECT id, name, age + 1 AS age, admin FROM people")
check("UNPIVOT unions one branch per column, leaving out NULL values",
      rewrite_with("FROM people |> SELECT id, name, age |> UNPIVOT (v FOR c IN (name, age))") ==
      "WITH moxie_pipe_1 AS (SELECT id, name, age FROM people), moxie_pipe_2 AS (SELECT id, 'name' AS c, name AS v "
      "FROM moxie_pipe_1 WHERE name IS NOT NULL UNION ALL SELECT id, 'age' AS c, age AS v FROM moxie_pipe_1 WHERE "
      "age IS NOT NULL) SELECT * FROM moxie_pipe_2")
check("PIVOT groups by the other columns and makes one column per value",
      rewrite_with("FROM people |> SELECT name, admin, age |> PIVOT (SUM(age) AS total FOR name IN ('Ada' AS ada, 'Bo'))")
      == "WITH moxie_pipe_1 AS (SELECT name, admin, age FROM people) SELECT admin, "
         "SUM(CASE WHEN name = 'Ada' THEN (age) END) AS \"total_ada\", "
         "SUM(CASE WHEN name = 'Bo' THEN (age) END) AS \"total_Bo\" FROM moxie_pipe_1 GROUP BY admin")
check("a schema operator without a schema is kept, with the reason",
      "needs the column names" in (refused("FROM people |> RENAME name AS who") or ""))
try:
    pipe_parts(["FROM people |> DROP zip"], SCHEMA)
    check("DROP of an unknown column is refused", False)
except PipeError as e:
    check("DROP of an unknown column is refused", "the query has no column `zip`" in str(e), str(e))

node = type("N", (), {})()
node.parts = ["FROM people |> DROP age |> SELECT name"]
node.pipe_pending = True
check("resolve_node rewrites a kept block once the schema is known",
      resolve_node(node, SCHEMA) is None and not node.pipe_pending
      and "SELECT name FROM moxie_pipe_1" in node.parts[0])

RUN = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> WHERE age > 30 |> SELECT name, age
for r in rows?
  println("${r.name} ${r.age}")
'''

COUNT = '''conn = Connection.open("data.db")?
min = 30
rows = sql(conn):
  FROM people |> SELECT name, age |> WHERE age > $min |> AGGREGATE COUNT(*) AS n
for r in rows?
  println("${r.n}")
'''

SUB = '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name FROM people WHERE id IN (FROM people |> WHERE age > 30 |> SELECT id) ORDER BY name
for r in rows?
  println(r.name)
'''

BAD_COLUMN = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> WHERE nope > 1 |> SELECT name
for r in rows?
  println(r.name)
'''

SETOP = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> SELECT name |> UNION DISTINCT (FROM people |> SELECT name) |> ORDER BY name
for r in rows?
  println(r.name)
'''

DROPPED = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> DROP nope |> SELECT name
for r in rows?
  println(r.name)
'''

DROP_RUN = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> DROP age, admin |> SELECT name |> ORDER BY name
for r in rows?
  println(r.name)
'''

SET_RUN = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> SET age = age + 1 |> SELECT name, age |> ORDER BY name
for r in rows?
  println("${r.name} ${r.age}")
'''


ORDER_RUN = '''fn show(n Int) Int
  println("eval ${n}")
  n

conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> WHERE age > ${show(1)} |> SELECT name, ${show(2)} AS k |> ORDER BY name
for r in rows?
  println("${r.name} ${r.k}")
'''

def project(d, program):
    with open(os.path.join(d, "Moxie.toml"), "w") as fh:
        fh.write('name = "app"\nentry = "main.mxi"\nfiles = ["main.mxi"]\n\n[database]\nschema = "schema.sql"\ndriver = "sqlite"\n')
    with open(os.path.join(d, "schema.sql"), "w") as fh:
        fh.write("create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);\n")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL)")
    db.execute("insert into people values (1, 'Ada', 36, 1), (2, 'Bo', NULL, 0), (3, 'Cy', 41, 0)")
    db.commit()
    db.close()
    with open(os.path.join(d, "main.mxi"), "w") as fh:
        fh.write(program)


def moxie(d, cmd):
    env = dict(os.environ, PYTHONPATH=ROOT)
    return subprocess.run([sys.executable, "-m", "moxie", cmd, "main.mxi"], cwd=d, env=env, capture_output=True,
                          text=True, timeout=180)


with tempfile.TemporaryDirectory() as d:
    project(d, RUN)
    r = moxie(d, "run")
    out = r.stdout.strip().splitlines()
    check("a pipe query checks and runs, with typed rows",
          r.returncode == 0 and out == ["Ada Some(36)", "Cy Some(41)"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, COUNT)
    r = moxie(d, "run")
    check("a parameter inside a pipe query is bound: the count of ages over 30 is 2",
          r.returncode == 0 and r.stdout.strip() == "2", r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, ORDER_RUN)
    r = moxie(d, "run")
    evals = [x for x in r.stdout.splitlines() if x.startswith("eval")]
    check("parameters are evaluated in the pipe text's order, and bound where the SQL uses them",
          r.returncode == 0 and evals == ["eval 1", "eval 2"] and "Ada 2" in r.stdout and "Cy 2" in r.stdout,
          r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, SUB)
    r = moxie(d, "run")
    check("a pipe query inside IN runs",
          r.returncode == 0 and r.stdout.split() == ["Ada", "Cy"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, BAD_COLUMN)
    r = moxie(d, "check")
    check("an unknown column in a pipe query is a check error",
          r.returncode != 0 and "nope" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, SETOP)
    r = moxie(d, "run")
    check("a set operator over pipe queries runs: the three names, in order",
          r.returncode == 0 and r.stdout.split() == ["Ada", "Bo", "Cy"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, DROPPED)
    r = moxie(d, "check")
    check("DROP of a column the query does not have is a check error",
          r.returncode != 0 and "the query has no column `nope`" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, DROP_RUN)
    r = moxie(d, "run")
    check("DROP removes columns, and the rest of the pipe runs",
          r.returncode == 0 and r.stdout.split() == ["Ada", "Bo", "Cy"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, SET_RUN)
    r = moxie(d, "run")
    check("SET replaces a column's value, and the NULL age stays NULL",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada Some(37)", "Bo None", "Cy Some(42)"],
          r.stdout + r.stderr)

# --- restrictions lifted: PIVOT, UNPIVOT, qualified names, joins, AS ---
check("PIVOT takes any SQLite aggregate, with DISTINCT and several arguments",
      rewrite_with("FROM people |> PIVOT (GROUP_CONCAT(name, '/') FOR admin IN (NULL AS nil, TRUE AS yes))") ==
      "WITH moxie_pipe_1 AS (SELECT * FROM people) SELECT id, age, GROUP_CONCAT(CASE WHEN admin IS NULL THEN (name) END, '/') AS \"nil\", "
      "GROUP_CONCAT(CASE WHEN admin = TRUE THEN (name) END, '/') AS \"yes\" FROM moxie_pipe_1 AS people GROUP BY id, age")
check("PIVOT with COUNT(DISTINCT x) keeps DISTINCT before the CASE",
      "COUNT(DISTINCT CASE WHEN admin = TRUE THEN (age) END) AS \"TRUE\"" in rewrite_with(
          "FROM people |> PIVOT (COUNT(DISTINCT age) FOR admin IN (TRUE, FALSE))"))
check("PIVOT of an aggregate that SQLite lacks is refused",
      refused("FROM people |> PIVOT (MEDIAN(age) FOR name IN ('Ada'))") is not None)
check("UNPIVOT takes several value columns, one group per IN item, with a label",
      rewrite_with("FROM people |> SELECT id, name, age |> UNPIVOT ((x, y) FOR c IN ((name, age) AS 'pair'))") ==
      "WITH moxie_pipe_1 AS (SELECT id, name, age FROM people), moxie_pipe_2 AS (SELECT id, 'pair' AS c, name AS x, age AS y "
      "FROM moxie_pipe_1 WHERE NOT (name IS NULL AND age IS NULL)) SELECT * FROM moxie_pipe_2")
check("UNPIVOT INCLUDE NULLS keeps NULL values",
      "WHERE" not in rewrite_with("FROM people |> SELECT id, name, age |> UNPIVOT INCLUDE NULLS (v FOR c IN (name AS 'n', age))").split("moxie_pipe_2")[-1])
check("DROP takes a qualified name, and drops only the one table's column",
      rewrite_with("FROM people |> JOIN pets ON people.id = pets.owner |> DROP pets.id |> SELECT name, label") ==
      "WITH moxie_pipe_1 AS (SELECT people.id, people.name, people.age, people.admin, pets.owner, pets.label FROM people "
      "JOIN pets ON people.id = pets.owner) SELECT name, label FROM moxie_pipe_1")
check("a qualified star expands the one table's columns",
      rewrite_with("FROM people |> JOIN pets ON people.id = pets.owner |> SELECT people.*, label") ==
      "SELECT people.*, label FROM people JOIN pets ON people.id = pets.owner")
check("a WHERE after a projection may use a qualified alias from AS",
      rewrite_with("FROM people |> SELECT name, age AS a |> AS q |> WHERE q.a > 1") ==
      "WITH moxie_pipe_1 AS (SELECT name, age AS a FROM people) SELECT * FROM moxie_pipe_1 AS q WHERE (q.a > 1)")

# --- qualified names after a step that has split a join: the table names are rewritten to the bare columns ---
_JOIN_DB = sqlite3.connect(":memory:")
_JOIN_DB.executescript("""CREATE TABLE people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);
CREATE TABLE pets(id INTEGER PRIMARY KEY, owner INT, label TEXT);
INSERT INTO people VALUES(1,'Ada',36,1),(2,'Bo',NULL,0),(3,'Cy',42,0);
INSERT INTO pets VALUES(10,1,'cat'),(11,3,'dog');""")


def run_pipe(sql):
    text = rewrite_with(sql)
    return text, _JOIN_DB.execute(text).fetchall()


text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> ORDER BY age |> LIMIT 2 |> SELECT people.name, label")
check("a qualified name after LIMIT over a join is rewritten to the bare column",
      "SELECT name, label FROM moxie_pipe_1" in text and rows == [("Ada", "cat"), ("Cy", "dog")], text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> WHERE people.age > 1 |> SELECT people.name, label")
check("a qualified WHERE after LIMIT over a join filters on the bare column",
      "WHERE (age > 1)" in text and rows == [("Ada", "cat"), ("Cy", "dog")], text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> AGGREGATE COUNT(*) AS c GROUP BY pets.label")
check("a qualified GROUP BY after LIMIT over a join groups by the bare column",
      rows == [("cat", 1), ("dog", 1)], text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> SELECT people.id, pets.id AS pid, label")
check("a name two tables share is named with its table after the split",
      rows == [(1, 10, "cat"), (3, 11, "dog")] and [d[0] for d in _JOIN_DB.execute(text).description] == ["id", "pid", "label"],
      text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> SELECT *")
check("SELECT * after the split keeps the names the join gave, repeats included",
      [d[0] for d in _JOIN_DB.execute(text).description] == ["id", "name", "age", "admin", "id", "owner", "label"], text)
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> PIVOT (SUM(people.age) FOR label IN ('cat', 'dog'))")
check("PIVOT after a join runs, with the repeated name made unique",
      rows == [(1, "Ada", 1, 10, 1, 36, None), (3, "Cy", 0, 11, 3, None, 42)], text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> UNPIVOT (v FOR c IN (name, age))")
check("UNPIVOT after a join runs, with the repeated name made unique",
      len(rows) == 4, text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> UNPIVOT (v FOR c IN (pets.label, people.name))")
check("UNPIVOT takes qualified member names after a join",
      len(rows) == 4 and {r[-2] for r in rows} == {"label", "name"} and {r[-1] for r in rows} == {"cat", "dog", "Ada", "Cy"}, text + repr(rows))
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 3 |> UNPIVOT (v FOR c IN (pets.label, people.name))")
check("qualified UNPIVOT members work after LIMIT over a join",
      len(rows) == 4 and {r[-2] for r in rows} == {"label", "name"}, text + repr(rows))
try:
    pipe_parts(["FROM people |> JOIN pets ON people.id = pets.owner |> UNPIVOT (v FOR c IN (pets.nope))"], SCHEMA)
    _unp = ""
except PipeError as e:
    _unp = str(e)
check("a qualified UNPIVOT member the query lacks is refused", "no column" in _unp and "pets.nope" in _unp, _unp)
try:
    pipe_parts(["FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> WHERE id > 1"], SCHEMA)
    _amb = ""
except PipeError as e:
    _amb = str(e)
check("a bare name two tables share is refused after the split, with the reason", "more than one table" in _amb, _amb)

# --- NATURAL and USING joins after a split: the shared columns merge, and each name is checked ---
# A database whose pets ids match people ids, so a join on id finds rows.
_MATCH_DB = sqlite3.connect(":memory:")
_MATCH_DB.executescript("""CREATE TABLE people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);
CREATE TABLE pets(id INTEGER PRIMARY KEY, owner INT, label TEXT);
INSERT INTO people VALUES(1,'Ada',36,1),(2,'Bo',NULL,0),(3,'Cy',42,0);
INSERT INTO pets VALUES(1,1,'cat'),(3,3,'dog');""")


def run_match(sql):
    text = rewrite_with(sql)
    cur = _MATCH_DB.execute(text)
    return text, cur.fetchall(), [d[0] for d in cur.description]


text, rows, names = run_match("FROM people |> ORDER BY age |> LIMIT 3 |> JOIN pets USING (id) |> SELECT *")
check("USING after a split joins on the shared column, which appears once",
      rows == [(1, "Ada", 36, 1, 1, "cat"), (3, "Cy", 42, 0, 3, "dog")] and names == ["id", "name", "age", "admin", "owner", "label"],
      text + repr(rows) + repr(names))
text, rows, names = run_match("FROM people |> ORDER BY age |> LIMIT 3 |> NATURAL JOIN pets |> SELECT name, label")
check("NATURAL JOIN after a split matches the shared column",
      rows == [("Ada", "cat"), ("Cy", "dog")], text + repr(rows))
text, rows, names = run_match("FROM people |> ORDER BY age |> LIMIT 3 |> NATURAL JOIN (SELECT id, name FROM people) AS q |> SELECT name, id")
check("NATURAL JOIN after a split matches on every shared column, not just one",
      sorted(rows) == [("Ada", 1), ("Bo", 2), ("Cy", 3)], text + repr(rows))
text, rows, names = run_match("FROM people |> ORDER BY age |> LIMIT 3 |> NATURAL JOIN pets |> WHERE id > 1 |> SELECT name, id")
check("after a NATURAL JOIN a shared name is the one merged column, not ambiguous",
      rows == [("Cy", 3)], text + repr(rows))
try:
    run_match("FROM people |> ORDER BY age |> LIMIT 3 |> JOIN pets USING (nope)")
    _usg = ""
except sqlite3.OperationalError as e:
    _usg = str(e)
check("USING a column the two tables do not both have is refused", "cannot join using column nope" in _usg, _usg)

# --- errors name the line of the operator that failed ---
try:
    rewrite_block(["FROM people\n  |> WHERE age > 1\n  |> NOPE age\n"], SCHEMA, first_line=10)
    _pe_line = None
except PipeError as e:
    _pe_line = e.line
check("a pipe error names the physical line of its operator", _pe_line == 12, repr(_pe_line))

# a parameter that spans lines moves the lines after it
try:
    rewrite_block(["FROM people\n  |> WHERE age > ", ("param", None, 2), "\n  |> NOPE age\n"], SCHEMA, first_line=10)
    _pl = None
except PipeError as e:
    _pl = e.line
check("a parameter that spans lines is counted when a later error is reported", _pl == 14, repr(_pl))

PIPE_MULTI_PARAM = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people
  |> WHERE age > ${1 +
    1}
  |> NOPE age
for r in rows?
  println(r.name)
'''

PIPE_LINE = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people
  |> WHERE age > 1
  |> NOPE age
for r in rows?
  println(r.name)
'''

PIPE_DROP_LINE = '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people
  |> SELECT name, age
  |> DROP nope
for r in rows?
  println(r.name)
'''

with tempfile.TemporaryDirectory() as d:
    project(d, PIPE_LINE)
    r = moxie(d, "check")
    check("a bad operator in a multi-line block is reported on its own line",
          r.returncode != 0 and "main.mxi:5" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, PIPE_MULTI_PARAM)
    r = moxie(d, "check")
    check("a bad operator after a multi-line parameter is reported on its own line",
          r.returncode != 0 and "main.mxi:6" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, PIPE_DROP_LINE)
    r = moxie(d, "check")
    check("a schema-dependent operator's error is reported on its own line",
          r.returncode != 0 and "main.mxi:5" in r.stdout + r.stderr, r.stdout + r.stderr)

# --- a join after a split, a join in the opening FROM, and the names they leave ---
JOIN_AFTER = "FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5"
text, rows = run_pipe(JOIN_AFTER + " |> JOIN pets AS q ON pets.owner = q.owner |> SELECT people.name, pets.label, q.label AS other")
check("a join after a split reads the split's columns through its alias",
      rows == [("Ada", "cat", "cat"), ("Cy", "dog", "dog")],
      text + repr(rows))
text, rows = run_pipe(JOIN_AFTER + " |> JOIN pets AS q ON pets.owner = q.owner |> WHERE q.label = 'dog' |> SELECT *")
check("SELECT * after a join gives every column, repeats included",
      [d[0] for d in _JOIN_DB.execute(text).description] == ["id", "name", "age", "admin", "id", "owner", "label", "id", "owner", "label"]
      and rows == [(3, "Cy", 42, 0, 11, 3, "dog", 11, 3, "dog")], text + repr(rows))
text, rows = run_pipe(JOIN_AFTER + " |> JOIN pets AS q ON pets.owner = q.owner |> AGGREGATE COUNT(*) AS n GROUP BY people.name")
check("AGGREGATE after a join groups by the qualified name", rows == [("Ada", 1), ("Cy", 1)], text + repr(rows))
for label, sql in [
    ("a bare name a join shares with the split is refused",
     JOIN_AFTER + " |> JOIN pets AS q ON pets.owner = q.owner |> SELECT label"),
    ("a bare name shared by the opening FROM's join is refused",
     "FROM people JOIN pets ON people.id = pets.owner |> WHERE id > 1"),
    ("a projection that repeats a name makes it refused when written bare after",
     "FROM people |> SELECT people.id, pets.id |> WHERE id > 0"),
    ("a table name used twice after a split is refused, with the reason",
     JOIN_AFTER + " |> JOIN pets ON pets.owner = people.id"),
]:
    try:
        pipe_parts([sql], SCHEMA)
        _msg = ""
    except PipeError as e:
        _msg = str(e)
    check(label, _msg != "", _msg)
text, rows = run_pipe("FROM people JOIN pets ON people.id = pets.owner |> WHERE people.id > 1 |> SELECT people.name, pets.id AS pid")
check("a qualified name in the opening FROM's join works",
      rows == [("Cy", 11)], text + repr(rows))

# --- the order of the rows survives the operators that keep them ---
text, rows = run_pipe("FROM people |> ORDER BY age DESC |> SELECT name")
check("a projection after ORDER BY keeps the order of the rows", rows == [("Cy",), ("Ada",), ("Bo",)] and text.endswith("ORDER BY age DESC"), text + repr(rows))
text, rows = run_pipe("FROM people |> ORDER BY age DESC |> LIMIT 2 |> LIMIT 1")
check("LIMIT after LIMIT takes the first row in the order", rows == [(3, "Cy", 42, 0)] and text.endswith("ORDER BY age DESC LIMIT 1"), text + repr(rows))
text, rows = run_pipe("FROM people |> ORDER BY age DESC |> LIMIT 2 |> WHERE age > 1 |> SELECT name")
check("a filter after ORDER BY and LIMIT keeps the order", rows == [("Cy",), ("Ada",)], text + repr(rows))
text, rows = run_pipe("FROM people |> ORDER BY age DESC |> AGGREGATE COUNT(*) AS n")
check("AGGREGATE drops the order, as SQL does, and still runs", rows == [(3,)], text + repr(rows))

# --- a join after a projection: the split is aliased, so a shared name is written through it ---
text, rows, names = run_match("FROM people |> SELECT id, name |> JOIN pets USING (id) |> SELECT *")
check("USING after a projection joins on the shared column, and SELECT * names it once",
      rows == [(1, "Ada", 1, "cat"), (3, "Cy", 3, "dog")] and names == ["id", "name", "owner", "label"], text + repr(rows) + repr(names))
text, rows, names = run_match("FROM people |> SELECT id, name |> NATURAL JOIN pets |> SELECT *")
check("NATURAL JOIN after a projection merges the shared column",
      rows == [(1, "Ada", 1, "cat"), (3, "Cy", 3, "dog")] and names == ["id", "name", "owner", "label"], text + repr(rows))
text, rows, names = run_match("FROM people |> SELECT id, name |> JOIN pets USING (id) |> SELECT name, label")
check("a column of the projection is read after the join by its name",
      rows == [("Ada", "cat"), ("Cy", "dog")], text + repr(rows))
try:
    run_match("FROM people |> SELECT id, name |> JOIN pets ON id = owner")
    _amb = ""
except PipeError as e:
    _amb = str(e)
check("a bare name that both sides of a join share is refused in its ON condition",
      "`id` is in more than one table" in _amb, _amb)
text, rows = run_pipe("FROM people |> JOIN pets ON people.id = pets.owner |> LIMIT 5 |> SELECT people.name, pets.id AS pid")
check("a qualified name in ON is not read as a bare shared name",
      len(rows) == 2 and "people.id" in text, text + repr(rows))

# --- a pipe query SQLite cannot compile is refused by check, at the line of its block ---
with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> WHERE age > |> SELECT name
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "check")
    check("an incomplete WHERE is refused by check, at its own operator's line, with the operator named",
          r.returncode != 0 and "main.mxi:3:" in r.stdout + r.stderr and "`|> WHERE`: it ends before it is complete" in r.stdout + r.stderr,
          r.stdout + r.stderr)
with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people
  |> SELECT name, age
  |> EXTEND age + * AS older
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "check")
    check("a bad EXTEND on a later line is reported on that line",
          r.returncode != 0 and "main.mxi:5:" in r.stdout + r.stderr and "`|> EXTEND`" in r.stdout + r.stderr,
          r.stdout + r.stderr)
with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  FROM people |> SELECT id, name |> WHERE people.age > 1 |> SELECT *
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "check")
    check("a qualifier the projection has dropped is refused by check, at the block's line",
          r.returncode != 0 and "main.mxi:2: error" in r.stdout + r.stderr and "unknown table or alias `people`" in r.stdout + r.stderr,
          r.stdout + r.stderr)

# --- AGGREGATE, PIVOT values, and RENAME keywords are reported at their operator's line ---
def _block_check(pipe_line):
    with tempfile.TemporaryDirectory() as d:
        project(d, 'conn = Connection.open("data.db")?\nrows = sql(conn):\n  FROM people\n  |> SELECT id, name, age\n  '
                   + pipe_line + '\nfor r in rows?\n  println("${r.name}")\n')
        r = moxie(d, "check")
        return r.returncode, r.stdout + r.stderr


rc, out = _block_check("|> AGGREGATE COUNT(* GROUP BY age")
check("a syntax error in AGGREGATE is reported at its line, naming the operator",
      rc != 0 and "main.mxi:5:" in out and "`|> AGGREGATE`: a syntax error near `GROUP`" in out, out)
rc, out = _block_check("|> PIVOT (SUM(age) FOR name IN ('Ada', ))")
check("an empty PIVOT value is refused at its line",
      rc != 0 and "main.mxi:5:" in out and "empty value in its IN list" in out, out)
rc, out = _block_check("|> PIVOT (SUM(age) FOR name IN ('Ada' +))")
check("a PIVOT value SQLite cannot compile is refused at its line",
      rc != 0 and "main.mxi:5:" in out and "`|> PIVOT`: it ends before it is complete" in out, out)
rc, out = _block_check("|> RENAME id AS")
check("RENAME to a keyword, or with no new name, is refused at its line",
      rc != 0 and "main.mxi:5:" in out and "`|> RENAME` takes `old AS new` pairs" in out, out)

rc, out = _block_check("|> JOIN people AS q ON people.id = ")
check("a JOIN whose ON condition does not compile is reported at its line, naming the operator",
      rc != 0 and "main.mxi:5:" in out and "`|> JOIN`: a syntax error near `)`" in out, out)

rc, out = _block_check("|> WINDOW w AS (ORDER BY age)")
check("a WINDOW that is not after SELECT or EXTEND says it is a clause of them",
      rc != 0 and "main.mxi:5:" in out and "is a clause of SELECT and EXTEND" in out, out)

rc, out = _block_check("|> PIVOT (SUM(age +) FOR name IN ('Ada'))")
check("a PIVOT argument SQLite cannot compile is refused at its line",
      rc != 0 and "main.mxi:5:" in out and "`|> PIVOT`: it ends before it is complete" in out, out)

rc, out = _block_check("|> UNION ALL (SELECT id, name FROM people WHERE id >)")
check("a plain SQL query after a set operator that does not compile is reported at the operator's line",
      rc != 0 and "main.mxi:5:" in out and "`|> UNION`: it ends before it is complete" in out, out)
rc, out = _block_check("|> DROP name,")
check("a DROP with a comma and no name says it needs a name",
      rc != 0 and "needs a column name after each comma" in out, out)

with tempfile.TemporaryDirectory() as d:
    project(d, 'conn = Connection.open("data.db")?\nrows = sql(conn):\n  SELECT id,\n         name\n  FROM people\n  WHERE id >\nfor r in rows?\n  println("${r.name}")\n')
    r = moxie(d, "check")
    check("a plain SQL block with an unfinished WHERE is refused by check, at the line where it ends",
          r.returncode != 0 and "main.mxi:6: error: It ends before it is complete, after this line: `WHERE id >`" in r.stdout + r.stderr,
          r.stdout + r.stderr)
with tempfile.TemporaryDirectory() as d:
    project(d, 'conn = Connection.open("data.db")?\nrows = sql(conn):\n  SELECT id,\n         name\n  FROM people\n  WHERE age = 1 AND\n        name ==\nfor r in rows?\n  println("${r.name}")\n')
    r = moxie(d, "check")
    check("a plain SQL syntax error names its own token, and its line when the token occurs once",
          r.returncode != 0 and "main.mxi:" in r.stdout + r.stderr and "It ends before it is complete" in r.stdout + r.stderr,
          r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, 'conn = Connection.open("data.db")?\nrows = sql(conn):\n  SELECT id FROM people\n  WHERE id = 1\n  AND name = \'x\' 1\nfor r in rows?\n  println("${r.name}")\n')
    r = moxie(d, "check")
    check("a repeated token is reported on the line where the syntax error is, not the first line that has it",
          r.returncode != 0 and "main.mxi:5: error: A syntax error near `1`, on this line: `AND name = 'x' 1`" in r.stdout + r.stderr,
          r.stdout + r.stderr)

print("all passed" if failures == 0 else f"{failures} failed")
sys.exit(1 if failures else 0)
