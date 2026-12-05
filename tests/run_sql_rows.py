"""Typed rows of `sql(conn):` (SQL plan step 3), end to end: a real database file, a project, and the moxie CLI."""
import os
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


def project(d, program):
    with open(os.path.join(d, "Moxie.toml"), "w") as fh:
        fh.write('name = "app"\nentry = "main.mxi"\nfiles = ["main.mxi"]\n\n[database]\nschema = "schema.sql"\ndriver = "sqlite"\n')
    with open(os.path.join(d, "schema.sql"), "w") as fh:
        fh.write("create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);\n")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL)")
    db.execute("insert into people values (1, 'Ada', 36, 1), (2, 'Bo', NULL, 0)")
    db.commit()
    db.close()
    with open(os.path.join(d, "main.mxi"), "w") as fh:
        fh.write(program)


def moxie(d, cmd):
    env = dict(os.environ, PYTHONPATH=ROOT)
    return subprocess.run([sys.executable, "-m", "moxie", cmd, "main.mxi"], cwd=d, env=env, capture_output=True,
                          text=True, timeout=180)


RUN = '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, name, age, admin FROM people ORDER BY id
for r in rows?
  println("${r.name} ${r.age} ${r.admin}")
'''

with tempfile.TemporaryDirectory() as d:
    project(d, RUN)
    r = moxie(d, "run")
    out = r.stdout.strip().splitlines()
    check("a nullable column is an Option and a BOOLEAN column is a Bool at run time",
          r.returncode == 0 and out == ["Ada Some(36) true", "Bo None false"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a valid typed program checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, name, age FROM people ORDER BY id
for r in rows?
  println(r.age + 1)
''')
    r = moxie(d, "check")
    check("adding to an Option field is a compile error",
          r.returncode != 0 and "cannot apply `+` to `Option[Int]`" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, name FROM people ORDER BY id
for r in rows?
  println(r.age)
''')
    r = moxie(d, "check")
    check("reading a field the query does not select is a compile error",
          r.returncode != 0 and "has no field `age`" in r.stdout + r.stderr, r.stdout + r.stderr)

MISMATCH = '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, name, age, admin FROM people ORDER BY id
for r in rows?
  println("${r.name} ${r.age} ${r.admin}")
'''

with tempfile.TemporaryDirectory() as d:
    project(d, MISMATCH)
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("update people set age = 'old' where id = 1")
    db.commit()
    db.close()
    r = moxie(d, "run")
    check("a value that no longer fits its checked type aborts at run time, naming the column",
          r.returncode != 0 and "column `age` is an Int" in r.stdout + r.stderr, r.stdout + r.stderr)

STAR = '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT * FROM people ORDER BY id
for r in rows?
  println("${r.name}")
'''

with tempfile.TemporaryDirectory() as d:
    project(d, STAR)
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("alter table people add column email TEXT")
    db.commit()
    db.close()
    r = moxie(d, "run")
    check("a query whose columns changed after checking aborts at run time",
          r.returncode != 0 and "no longer matches the checked schema" in r.stdout + r.stderr
          and "moxie schema --sql --check" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''type Named = (name String)

fn greet(p Named) String
  "hi ${p.name}"

conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name, age FROM people ORDER BY id
for r in rows?
  println(greet(r))
''')
    r = moxie(d, "check")
    check("a row with an extra field is a compile error at an alias parameter",
          r.returncode != 0 and "expected `Named`" in r.stdout + r.stderr and "extra field `age`" in r.stdout + r.stderr,
          r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''type Person = (name String, age Option[Int])

fn show(p Person) String
  "${p.name} ${p.age}"

conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name, age FROM people ORDER BY id
for r in rows?
  println(show(r))
''')
    r = moxie(d, "run")
    check("a row with exactly the alias's fields is accepted",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada Some(36)", "Bo None"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
name = 4
age = 4
admin = true
done = sql(conn):
  INSERT INTO people (name, age, admin) VALUES ($name, $age, $admin)
done?
''')
    r = moxie(d, "check")
    check("an INSERT value of the wrong type is a compile error",
          r.returncode != 0 and "`people.name` is String" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name AS who, age FROM people WHERE admin = TRUE UNION ALL SELECT name, age FROM people WHERE admin = FALSE ORDER BY who
for r in rows?
  println("${r.who} ${r.age}")
''')
    r = moxie(d, "run")
    check("a UNION ALL of two SELECTs runs, and its rows take the first SELECT's names",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada Some(36)", "Bo None"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name FROM people UNION SELECT age FROM people
for r in rows?
  println(r)
''')
    r = moxie(d, "check")
    check("a UNION of a String and an Int column is a compile error",
          r.returncode != 0 and "column 1 of a UNION, INTERSECT, or EXCEPT is String in the first SELECT but Int" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  WITH adults AS (SELECT name, age FROM people WHERE admin = TRUE) SELECT name, age FROM adults ORDER BY name
for r in rows?
  println("${r.name} ${r.age}")
''')
    r = moxie(d, "run")
    check("a WITH statement runs, and its rows take the main SELECT's names and types",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada Some(36)"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  INSERT INTO people (id, name, age, admin) VALUES (3, 'Cy', 20, TRUE) RETURNING id, name
for r in rows?
  println("${r.id} ${r.name}")
''')
    r = moxie(d, "run")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    n = db.execute("select count(*) from people where id = 3").fetchone()[0]
    db.close()
    check("an INSERT with RETURNING writes once, and its returned row is read",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["3 Cy"] and n == 1, r.stdout + r.stderr + str(n))

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
gone = sql(conn):
  WITH old AS (SELECT id FROM people WHERE id = 2) DELETE FROM people WHERE id IN (SELECT id FROM old)
println(gone?)
''')
    r = moxie(d, "run")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    left = db.execute("select count(*) from people").fetchone()[0]
    db.close()
    check("a WITH before a DELETE with no RETURNING returns the count, and deletes once",
          r.returncode == 0 and r.stdout.strip() == "1" and left == 1, r.stdout + r.stderr + str(left))

with tempfile.TemporaryDirectory() as d:
    # the database has a column the schema does not: RETURNING * gives five columns, the checked shape has four
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  INSERT INTO people (id, name, admin) VALUES (9, 'Zed', FALSE) RETURNING *
for r in rows?
  println(r.name)
''')
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("alter table people add column extra TEXT")
    db.commit()
    db.close()
    r = moxie(d, "run")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    left = db.execute("select count(*) from people where id = 9").fetchone()[0]
    db.close()
    check("a write whose RETURNING rows do not match the checked schema is rolled back, and the program aborts",
          r.returncode != 0 and "no longer matches the checked schema" in r.stdout + r.stderr and left == 0,
          r.stdout + r.stderr + str(left))

with tempfile.TemporaryDirectory() as d:
    # the database holds text in an INT column: the UPDATE's returned row does not fit the checked Option[Int]
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  UPDATE people SET name = 'Changed' WHERE id = 2 RETURNING age
for r in rows?
  println(r)
''')
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("update people set age = 'oops' where id = 2")
    db.commit()
    db.close()
    r = moxie(d, "run")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    name = db.execute("select name from people where id = 2").fetchone()[0]
    db.close()
    check("a write whose returned value does not fit its checked type is rolled back, and the program aborts",
          r.returncode != 0 and "column `age` is an Int, but the database holds 'oops'" in r.stdout + r.stderr and name == "Bo",
          r.stdout + r.stderr + name)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  INSERT INTO people (id, name, admin) VALUES (1, 'Ada2', TRUE) ON CONFLICT (id) DO UPDATE SET name = excluded.name RETURNING id, name
for r in rows?
  println("${r.id} ${r.name}")
''')
    r = moxie(d, "run")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    names = db.execute("select id, name from people order by id").fetchall()
    db.close()
    check("an upsert updates the existing row, and its RETURNING row is read",
          r.returncode == 0 and r.stdout.strip() == "1 Ada2" and names == [(1, "Ada2"), (2, "Bo")], r.stdout + r.stderr + str(names))

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  INSERT INTO people (id, name, admin) VALUES (3, 'Cy', FALSE) ON CONFLICT (name) DO NOTHING
''')
    r = moxie(d, "check")
    check("an ON CONFLICT on a column that is not a key fails the check",
          r.returncode != 0 and "ON CONFLICT (name) needs a PRIMARY KEY or UNIQUE constraint" in r.stdout + r.stderr,
          r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT * FROM people NATURAL JOIN pets ORDER BY id
for r in rows?
  println("${r.id} ${r.name} ${r.owner} ${r.label}")
''')
    with open(os.path.join(d, "schema.sql"), "a") as fh:
        fh.write("create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT);\n")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT)")
    db.execute("insert into pets values (1, 2, 'Rex')")
    db.commit()
    db.close()
    r = moxie(d, "run")
    check("SELECT * over a NATURAL JOIN runs, with the common column once",
          r.returncode == 0 and r.stdout.strip() == "1 Ada 2 Some(\"Rex\")", r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, CAST(age AS TEXT) AS a, iif(admin = TRUE, 'y', 'n') AS flag FROM people ORDER BY id
for r in rows?
  println("${r.id} ${r.a} ${r.flag}")
names = sql(conn):
  SELECT group_concat(name, '|') AS names FROM people
for n in names?
  println("${n.names}")
''')
    r = moxie(d, "run")
    out = r.stdout.strip().splitlines()
    check("CAST, IIF and GROUP_CONCAT run against the database",
          r.returncode == 0 and out == ['1 Some("36") y', '2 None n', 'Some("Ada|Bo")'], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a valid program with CAST, IIF and GROUP_CONCAT checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT CAST(name AS BLOB) AS b FROM people
for r in rows?
  println("${r.b}")
''')
    r = moxie(d, "check")
    check("a CAST to an unknown type fails moxie check with its message",
          r.returncode != 0 and "CAST to BLOB is not in the accepted SQL subset" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name FROM people ORDER BY age NULLS FIRST, name
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "run")
    check("ORDER BY ... NULLS FIRST runs and puts the NULL age first",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Bo", "Ada"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with NULLS FIRST checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, json_valid(name) AS ok, json_extract('{"a": 5}', '$.a') AS v FROM people ORDER BY id
for r in rows?
  println("${r.id} ${r.ok} ${r.v}")
''')
    r = moxie(d, "run")
    check("a JSON function runs against the database, and json_extract's value is unchecked",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["1 0 5", "2 0 5"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id, sqrt(id * 4) AS r, floor(age) AS f FROM people ORDER BY id
for r in rows?
  println("${r.id} ${r.r} ${r.f}")
''')
    r = moxie(d, "run")
    check("math functions run against the database, and floor keeps an Int",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["1 Some(2.0) Some(36)", "2 Some(2.8284271247461903) None"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with math functions checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
made = sql(conn):
  ALTER TABLE people ADD COLUMN email TEXT
println("made: ${made}")
rows = sql(conn):
  SELECT id, name FROM people ORDER BY id
for r in rows?
  println("${r.id} ${r.name}")
''')
    r = moxie(d, "run")
    check("an ALTER TABLE runs, and a query after it runs",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["made: Ok(0)", "1 Ada", "2 Bo"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with ALTER TABLE checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
dropped = sql(conn):
  ALTER TABLE people DROP COLUMN admin
rows = sql(conn):
  SELECT id, admin FROM people ORDER BY id
for r in rows?
  println("${r.id} ${r.admin}")
''')
    r = moxie(d, "check")
    check("a program whose query names a column that a schema change can drop still checks", r.returncode == 0, r.stdout + r.stderr)
    r = moxie(d, "run")
    check("when the column is gone at run time, the query fails with SQLite's message",
          r.returncode != 0 and "no such column: admin" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
done = sql(conn):
  BEGIN
''')
    r = moxie(d, "check")
    check("a BEGIN in a sql block fails moxie check", r.returncode != 0 and "moxie manages transactions" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id FROM people INTERSECT SELECT id FROM people WHERE admin = TRUE EXCEPT SELECT 2 ORDER BY id
for r in rows?
  println("${r.id}")
''')
    r = moxie(d, "run")
    check("INTERSECT and EXCEPT run against the database",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["1"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with INTERSECT and EXCEPT checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
added = sql(conn):
  INSERT INTO people (id, name, admin) SELECT id + 10, name, admin FROM people
n = sql(conn):
  SELECT COUNT(*) AS n FROM people
for c in n?
  println("${c.n}")
''')
    r = moxie(d, "run")
    check("an INSERT ... SELECT into the table it reads from runs",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["4"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with INSERT ... SELECT into its own table checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT s.name FROM (SELECT name, age FROM people WHERE age IS NOT NULL) AS s ORDER BY s.name
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "run")
    check("a derived table runs against the database", r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with a derived table checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
done = sql(conn):
  REPLACE INTO people (id, name, admin) VALUES (1, 'Ada2', TRUE)
rows = sql(conn):
  SELECT name FROM people ORDER BY id
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "run")
    check("REPLACE INTO runs and replaces the row", r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada2", "Bo"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with REPLACE INTO checks", r.returncode == 0, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
done = sql(conn):
  INSERT INTO people (id, name, admin) SELECT id, 'Ada3', admin FROM people WHERE id = 1 ON CONFLICT (id) DO UPDATE SET name = excluded.name
rows = sql(conn):
  SELECT name FROM people ORDER BY id
for r in rows?
  println("${r.name}")
''')
    r = moxie(d, "run")
    check("an upsert from a SELECT runs, and the conflicting row is updated",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada3", "Bo"], r.stdout + r.stderr)
    r = moxie(d, "check")
    check("a program with an upsert from a SELECT checks", r.returncode == 0, r.stdout + r.stderr)

# the JSON1 check: a library without JSON1 gets a clear message when a statement needs it
sys.path.insert(0, ROOT)
import sqlite3 as _sqlite3  # noqa: E402
from moxie.sqlrt import feature_problem  # noqa: E402


class NoFunctions:
    def execute(self, text):
        raise _sqlite3.OperationalError("no such function")


check("a library without JSON1 gets the JSON1 message",
      "JSON1" in (feature_problem(NoFunctions(), "SELECT json_valid(name) FROM people") or ""))
check("a library without math functions gets the math message",
      "math functions" in (feature_problem(NoFunctions(), "SELECT sqrt(age) FROM people") or ""))
check("a statement that uses neither needs no feature",
      feature_problem(NoFunctions(), "SELECT name FROM people") is None)
check("a library with JSON1 and math passes the feature check",
      feature_problem(_sqlite3.connect(":memory:"), "SELECT json_valid(1), sqrt(4) FROM people") is None)

with tempfile.TemporaryDirectory() as d:
    # the SET value names a FROM table's Int column, and the people.name column is a String
    project(d, '''conn = Connection.open("data.db")?
sql(conn):
  UPDATE people SET name = pets.owner FROM pets WHERE pets.owner = people.id
''')
    with open(os.path.join(d, "schema.sql"), "a") as fh:
        fh.write("create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT);\n")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT)")
    db.commit()
    db.close()
    r = moxie(d, "check")
    check("an UPDATE ... FROM SET value that does not fit its column is a check error",
          r.returncode != 0 and "`people.name` is String" in r.stdout + r.stderr, r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT x FROM (SELECT age + 1 AS x FROM people WHERE id = 1)
for r in rows?
  println(r.x)
''')
    r = moxie(d, "run")
    check("an unnamed derived table runs, and its column is read",
          r.returncode == 0 and r.stdout.strip() == "Some(37)", r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c) ORDER BY id
for r in rows?
  println(r.name)
''')
    with open(os.path.join(d, "schema.sql"), "a") as fh:
        fh.write("create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT);\n")
    db = sqlite3.connect(os.path.join(d, "data.db"))
    db.execute("create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT)")
    db.execute("insert into pets values (1, 2, 'Rex')")
    db.commit()
    db.close()
    r = moxie(d, "run")
    check("a WITH clause inside an IN subquery runs",
          r.returncode == 0 and r.stdout.strip() == "Bo", r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT name, row_number() OVER (ORDER BY id) AS n, sum(age) OVER () AS total FROM people ORDER BY id
for r in rows?
  println("${r.name} ${r.n} ${r.total}")
''')
    r = moxie(d, "run")
    check("window functions run, and their columns are read with their checked types",
          r.returncode == 0 and r.stdout.strip().splitlines() == ["Ada 1 Some(36)", "Bo 2 Some(36)"], r.stdout + r.stderr)

with tempfile.TemporaryDirectory() as d:
    project(d, '''conn = Connection.open("data.db")?
rows = sql(conn):
  SELECT id FROM people WHERE row_number() OVER () = 1
for r in rows?
  println(r.id)
''')
    r = moxie(d, "check")
    check("a window function in WHERE is a check error, as SQLite reports it",
          r.returncode != 0 and "misuse of window function" in r.stdout + r.stderr, r.stdout + r.stderr)

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
