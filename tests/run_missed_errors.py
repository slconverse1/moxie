"""Three errors the checker used to miss: a tuple pattern on a scalar value, a parameter default of the wrong type, and a call to
a name a whole-imported package does not export. Each has a valid form beside it. Run: python3 tests/run_missed_errors.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def run(files):
    d = tempfile.mkdtemp(prefix="mxmiss")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    for name, src in files.items():
        open(os.path.join(d, name), "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, env=dict(os.environ, PYTHONPATH=ROOT),
                       capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, files, rc_want, needle=None):
    rc, out = run(files)
    ok = rc == rc_want and (needle is None or needle in out)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("a tuple pattern on an Int is an error", {"main.mxi": '(a, b) = 1\nprintln(a + b)\n'}, 1, "not a tuple")
chk("a tuple pattern on a tuple is fine", {"main.mxi": '(a, b) = (1, 2)\nprintln(a + b)\n'}, 0)
chk("a default of the wrong type is an error", {"main.mxi": 'fn g(a Int = "s") Int\n  a\n\nprintln(g() + 1)\n'}, 1, "mismatched types")
chk("defaults of the right type are fine",
    {"main.mxi": 'fn g(a Int = 1, s String = "x", f Float = 2) Int\n  a\n\nprintln(g() + 1)\n'}, 0)
chk("a call to a name the package does not export is an error",
    {"util.mxi": 'export fn f(i Int) Int\n  i\n', "main.mxi": 'import util\nprintln(util.g(1) + 1)\n'}, 1, "has no export 'g'")
chk("a missing field of an imported package is an error",
    {"util.mxi": 'export fn f(i Int) Int\n  i\n', "main.mxi": 'import util\nprintln(util.zz)\n'}, 1, "has no export 'zz'")
chk("the package's exports of each kind are known",
    {"util.mxi": 'export fn f(i Int) Int\n  i * 2\n\nexport greeting String = "hi"\n\nexport tuple Pt\n  x Int\n\nexport enum Color\n  Red\n  Green\n',
     "main.mxi": 'import util\nprintln(util.f(1) + 1)\nprintln(util.greeting)\np = util.Pt(x: 3)\nprintln(p.x)\nprintln(util.Color.Red)\n'}, 0)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
