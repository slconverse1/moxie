"""Calls through a name that holds a function value count the effects of the function it can be: a printing value called from a
pure fn is an error, and a pure value is not. Run: python3 tests/run_fnvalues.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAKE_PRINT = "fn make() (Int) -> Int\n  inner = fn(y Int) Int\n    println(\"hi\")\n    y\n  inner\n"
MAKE_PURE = "fn make() (Int) -> Int\n  inner = fn(y Int) Int\n    y + 1\n  inner\n"
CASES = [
    ("a printing value bound at top level is not pure in a pure fn", MAKE_PRINT + "g = make()\npure fn use(x Int) Int\n  g(x)\nprintln(use(3))\n", 2, ["pure fn 'use' prints"]),
    ("a printing value bound in a pure fn is not pure", MAKE_PRINT + "pure fn use(x Int) Int\n  h = make()\n  h(x)\nprintln(use(3))\n", 2, ["pure fn 'use' prints"]),
    ("a pure value called from a pure fn is fine", MAKE_PURE + "g = make()\npure fn use(x Int) Int\n  g(x)\nprintln(use(3))\n", 0, ["4"]),
    ("a printing fn passed through a parameter is not pure in a pure caller",
     "fn shout(y Int) Int\n  println(\"hi\")\n  y\n\nfn apply(f (Int) -> Int, x Int) Int\n  f(x)\n\n"
     "pure fn wrap(f (Int) -> Int, x Int) Int\n  apply(f, x)\n\npure fn use(x Int) Int\n  wrap(shout, x)\nprintln(use(3))\n", 2, ["prints"]),
    ("a pure fn passed through a parameter is fine",
     "fn sq(y Int) Int\n  y * y\n\nfn apply(f (Int) -> Int, x Int) Int\n  f(x)\n\n"
     "pure fn wrap(f (Int) -> Int, x Int) Int\n  apply(f, x)\n\npure fn use(x Int) Int\n  wrap(sq, x)\nprintln(use(3))\n", 0, ["9"]),
    ("a printing value called from an impure fn is fine", MAKE_PRINT + "g = make()\nfn use(x Int) Int\n  g(x)\nprintln(use(3))\n", 0, ["hi", "3"]),
]
fails = []
for name, src, rc_want, outs in CASES:
    d = tempfile.mkdtemp(prefix="mxfnv")
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    out = r.stdout + r.stderr
    ok = r.returncode == rc_want and all(o in out for o in outs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[-300:]!r}"))
    if not ok:
        fails.append(name)
print("all function-value checks passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
