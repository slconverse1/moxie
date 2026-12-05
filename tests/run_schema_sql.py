"""`moxie schema --sql --check`: a database against its schema file (SQL plan step 5)."""
import io
import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from moxie.schema import main  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


SCHEMA = ("create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);\n"
          "create table tags (person INTEGER NOT NULL, label VARCHAR(20));\n")


def run(d, schema_text, db_sql):
    sp = os.path.join(d, "schema.sql")
    with open(sp, "w") as fh:
        fh.write(schema_text)
    dbp = os.path.join(d, "data.db")
    if os.path.exists(dbp):
        os.remove(dbp)
    db = sqlite3.connect(dbp)
    db.executescript(db_sql)
    db.commit()
    db.close()
    out, err = io.StringIO(), io.StringIO()
    code = main(["--sql", "--check", "--db", dbp, "--schema", sp], out=out, err=err)
    return code, out.getvalue() + err.getvalue()


GOOD = ("create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);"
        "create table tags (person INTEGER NOT NULL, label VARCHAR(20));")

with tempfile.TemporaryDirectory() as d:
    code, msg = run(d, SCHEMA, GOOD)
    check("a database that matches its schema passes", code == 0 and "matches" in msg, msg)

    code, msg = run(d, SCHEMA, GOOD.replace("age INT, ", "age TEXT, "))
    check("a column whose type changed is reported by name",
          code == 1 and "`people.age` is Int in the schema but String in the database" in msg, msg)

    code, msg = run(d, SCHEMA, GOOD.replace("name TEXT NOT NULL", "name TEXT"))
    check("a nullability change is reported",
          code == 1 and "`people.name` is NOT NULL in the schema but nullable in the database" in msg, msg)

    code, msg = run(d, SCHEMA, GOOD.replace("create table tags (person INTEGER NOT NULL, label VARCHAR(20));", ""))
    check("a missing table is reported", code == 1 and "table `tags` is in the schema but not in the database" in msg, msg)

    code, msg = run(d, SCHEMA, GOOD.replace("admin BOOLEAN NOT NULL", "admin BOOLEAN NOT NULL, email TEXT"))
    check("an extra column in the database is reported, since SELECT * would change",
          code == 1 and "`people.email` is in the database but not in the schema" in msg, msg)

    code, msg = run(d, SCHEMA, GOOD.replace("age INT, ", ""))
    check("a missing column is reported", code == 1 and "`people.age` is in the schema but not in the database" in msg, msg)

    code, msg = run(d, SCHEMA, GOOD + "create table notes (x INTEGER);")
    check("an extra table in the database is not an error", code == 0, msg)

    code, msg = run(d, "create table people (id INTEGER PRIMARY KEY, blob BLOB);\n", GOOD)
    check("a schema type moxie does not map is refused", code == 1 and "does not map" in msg, msg)

    out, err = io.StringIO(), io.StringIO()
    code = main(["--sql", "--db", "x.db"], out=out, err=err)
    check("--sql without --check is a usage error", code == 2 and "SQL form" in err.getvalue(), err.getvalue())

    out, err = io.StringIO(), io.StringIO()
    code = main(["--sql", "--check"], out=out, err=err)
    check("--sql --check without --db is a usage error", code == 2, err.getvalue())

    code, msg = run(d, SCHEMA, GOOD)
    missing = os.path.join(d, "nope.db")
    out, err = io.StringIO(), io.StringIO()
    code = main(["--sql", "--check", "--db", missing, "--schema", os.path.join(d, "schema.sql")], out=out, err=err)
    check("a database file that does not exist is an error", code == 1 and "does not exist" in err.getvalue(), err.getvalue())

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
