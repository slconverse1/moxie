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

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
