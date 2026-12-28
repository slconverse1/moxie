"""An unused import is a compile error, and its package is not checked or compiled (so the errors inside it, and in what it
imports, are not reported).  Run: python3 tests/run_unused_imports.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def project(files):
    d = tempfile.mkdtemp(prefix="mxunused")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    for name, src in files.items():
        open(os.path.join(d, name), "w").write(src)
    return d

def check(d, entry="main.mxi"):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", entry], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

BROKEN = 'export fn bad() Int\n  "not an int"\n'
def chk(name, files, rc_want, want=(), not_want=()):
    rc, out = check(project(files))
    ok = (rc == 0) == (rc_want == 0) and all(w in out for w in want) and not any(w in out for w in not_want)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("an unused import is an error, and its broken package is not reported",
    {"broken.mxi": BROKEN, "main.mxi": 'import broken\nprintln("hi")\n'}, 1,
    want=("`broken` is imported but never used",), not_want=("package 'broken'",))
chk("a used import reports its package's error",
    {"broken.mxi": BROKEN, "main.mxi": 'import broken\nprintln(broken.bad())\n'}, 1,
    want=("package 'broken'",))
chk("an unused package does not load what it imports",
    {"broken.mxi": BROKEN, "mid.mxi": 'import broken\nexport fn m() Int\n  1\n', "main.mxi": 'import mid\nprintln("hi")\n'}, 1,
    want=("`mid` is imported but never used",), not_want=("package 'broken'", "package 'mid'"))
chk("a used package with a clean import chain passes",
    {"util.mxi": 'export fn f() Int\n  2\n', "main.mxi": 'import util\nprintln(util.f())\n'}, 0)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
