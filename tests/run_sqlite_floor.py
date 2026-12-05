"""The SQLite floor (SQLITE_FLOOR in moxie/sqlrt.py): moxie refuses an older library, and this machine meets the floor."""
import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie.sqlrt import SQLITE_FLOOR, floor_problem, open_connection  # noqa: E402
from moxie.values import is_ok  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


check("the floor is SQLite 3.35.0", SQLITE_FLOOR == (3, 35, 0), SQLITE_FLOOR)
check("this Python's SQLite meets the floor", floor_problem(sqlite3.sqlite_version_info) is None,
      sqlite3.sqlite_version)
p = floor_problem((3, 30, 2))
check("an older SQLite is refused, naming both versions",
      p is not None and "3.30.2" in p and "3.35.0" in p, p)
check("the floor itself is accepted", floor_problem((3, 35, 0)) is None)
check("a newer major version is accepted", floor_problem((4, 0, 0)) is None)

with tempfile.TemporaryDirectory() as d:
    r = open_connection(os.path.join(d, "x.db"))
    check("Connection.open works on this machine", is_ok(r), r)

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
