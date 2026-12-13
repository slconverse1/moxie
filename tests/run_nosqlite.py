"""The browser build (Pyodide) has no sqlite3: a plain program runs, and a sql block is a check error, not a crash.
Run: python3 tests/run_nosqlite.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = '''
import sys, io
sys.modules["sqlite3"] = None
sys.path.insert(0, %r)
from moxie.interp import Interp
from moxie.perms import Perms
out, err = io.StringIO(), io.StringIO()
I = Interp(out=out, err=err)
I.platform = "browser"
I.perms = Perms.browser()
code = I.run_source(open(sys.argv[1]).read(), "main.mxi")
print("CODE", code); print("OUT", repr(out.getvalue())); print("ERR", repr(err.getvalue()))
''' % ROOT
d = tempfile.mkdtemp(prefix="mxnosql")
plain = os.path.join(d, "plain.mxi"); sqlf = os.path.join(d, "sqlp.mxi")
open(plain, "w").write("x = 5\nprintln(x + 1)\n")
open(sqlf, "w").write("tuple Row(one Int)\nrows = sql(c)\n  SELECT 1 AS one\n")
probe = os.path.join(d, "probe.py"); open(probe, "w").write(PROBE)
fails = []
def run(f):
    r = subprocess.run([sys.executable, "-I", probe, f], capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr
rc, out = run(plain)
ok = "CODE 0" in out and "'6\\n'" in out and "Traceback" not in out
print(("ok    " if ok else "FAIL  ") + "a plain program runs without sqlite3")
if not ok: fails.append("plain")
rc, out = run(sqlf)
ok = "Traceback" not in out and "needs SQLite" in out and "CODE 2" in out
print(("ok    " if ok else "FAIL  ") + "a sql block is a check error without sqlite3")
if not ok: fails.append("sql")
print(f"{len(fails)} failed" if fails else "all no-sqlite checks passed")
sys.exit(1 if fails else 0)
