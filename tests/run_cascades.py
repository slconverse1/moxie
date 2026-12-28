"""A failed function is not run by the compiler, and a failed operand gives its expression an unknown type, so one mistake gives
one error. Run: python3 tests/run_cascades.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def check(src):
    d = tempfile.mkdtemp(prefix="mxcasc")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, src, rc_want, errors=None):
    rc, out = check(src)
    n = out.count(": error:")
    ok = (rc == 0) == (rc_want == 0) and (errors is None or n == errors)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}, {n} errors) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("a call to a function with a bad return gives one error",
    'fn f(i Int) Int\n  return 1 + "x"\n\nprintln(f(1) + 1)\n', 1, errors=1)
chk("a call to a good function still checks cleanly",
    'fn g(i Int) Int\n  i * 2\n\nprintln(g(4) + 1)\n', 0)
chk("a for-in clause with a bad operand gives one error",
    'for i in 0..2 in 1 + "x"\n  println(1)\n', 1, errors=1)
chk("a membership test with good operands passes",
    'xs = List(1, 2)\nif 1 in xs\n  println(1)\n', 0)
chk("a call with bad arguments gives one error (no evaluation abort after it)",
    'fn g(a Int) Int\n  a\n\nx = g("s")\nprintln(x + 1)\n', 1, errors=1)
chk("a call with too many arguments gives one error",
    'fn g(a Int) Int\n  a\n\nx = g(1, 2)\nprintln(x + 1)\n', 1, errors=1)
chk("a when on an undefined subject gives one error",
    'when nosuch\n  1 -> println(1)\n  _ -> println(2)\n', 1, errors=1)
chk("a missing package is reported at its import line",
    'import nosuchpkg\nprintln(nosuchpkg.f(1) + 1)\n', 1, errors=1)
chk("names from a missing package are unknown, not used before defined",
    'import names (f) from nosuchpkg\nprintln(f(1) + 1)\n', 1, errors=1)
chk("a real standard package is still found",
    'import names (Matches) from regex\nprintln(Matches("a", "b") and true)\n', 0)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
