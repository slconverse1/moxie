"""Typed schema (SQL plan step 1): column types, nullability, and refusals, read by sqlcheck.parse_schema_text."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from moxie.sqlcheck import parse_schema_text  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


def cols(text, table="t"):
    return {k: (v.type, v.nullable) for k, v in parse_schema_text(text)[table].items()}


def refused(text, needle):
    try:
        parse_schema_text(text)
    except ValueError as e:
        return needle in str(e), str(e)
    return False, "no error"


c = cols("""create table t (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  age INT,
  score REAL,
  admin BOOLEAN NOT NULL,
  code VARCHAR(20)
);""")
check("INTEGER PRIMARY KEY is Int and not nullable", c.get("id") == ("Int", False), c)
check("TEXT NOT NULL is String and not nullable", c.get("name") == ("String", False), c)
check("INT without NOT NULL is Int and nullable", c.get("age") == ("Int", True), c)
check("REAL is Float", c.get("score") == ("Float", True), c)
check("BOOLEAN NOT NULL is Bool", c.get("admin") == ("Bool", False), c)
check("VARCHAR(20) is String, with its size dropped", c.get("code") == ("String", True), c)
ok, msg = refused("create table t (x NUMERIC(10, 2));", "`NUMERIC`")
check("a type moxie does not map is refused and named", ok, msg)
ok, msg = refused("create table t (x);", "no declared type")
check("a column with no type is refused", ok, msg)
c2 = cols("create table t (a INTEGER, b TEXT, primary key (a, b), unique (b));")
check("table constraints are not columns", set(c2) == {"a", "b"}, c2)
c3 = cols("-- a comment, with a comma\ncreate table t (a INTEGER NOT NULL, -- trailing\n  b TEXT);")
check("comments are ignored", c3.get("a") == ("Int", False) and c3.get("b") == ("String", True), c3)
s = parse_schema_text("create table a (x INTEGER); create table b (y TEXT NOT NULL);")
check("several tables are read", set(s) == {"a", "b"}, s)

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
