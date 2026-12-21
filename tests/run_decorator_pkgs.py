"""Decorators across packages: an exported decorated function, a decorator imported from another package, and a
package's decorated function that calls itself. Run: python3 tests/run_decorator_pkgs.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

LOG = ("export fn log_calls(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"in\")\n"
       "    r = f(x)\n    println(\"out\")\n    r\n  inner\n")

CASES = [
    ("an exported decorated function is called from another package",
     "export fn log_calls(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"in\")\n    r = f(x)\n"
     "    println(\"out\")\n    r\n  inner\n\ndecorate log_calls\nexport fn double(x Int) Int\n  x * 2\n\n"
     "export fn twice(x Int) Int\n  double(x) + double(x)\n",
     "import lib\nprintln(lib.twice(3))\n", 0, ["in\nout\nin\nout\n12"], []),
    ("a decorator from another package is applied in this one",
     LOG, "import lib\ndecorate lib.log_calls\nfn sq(x Int) Int\n  x * x\nprintln(sq(3))\n", 0, ["in\nout\n9"], []),
    ("a decorated function's self-call resolves inside its package",
     "export fn log_calls(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"call ${x}\")\n    f(x)\n"
     "  inner\n\ndecorate log_calls\nexport fn countdown(n Int) Int\n  if n <= 0\n    0\n  else\n    countdown(n - 1)\n\n",
     "import lib\nprintln(lib.countdown(2))\n", 0, ["call 2\ncall 1\ncall 0\n0"], []),
    ("a pure decorated function from another package stays pure in a pure caller",
     "export fn traced(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    trace(\"in\")\n    f(x)\n  inner\n\n"
     "decorate traced\nexport pure fn sq(x Int) Int\n  x * x\n",
     "import lib\npure fn use(x Int) Int\n  lib.sq(x) + 1\nprintln(use(3))\n", 0, ["10"], []),
    ("a printing decorator from another package makes a pure caller's function an error",
     LOG + "decorate log_calls\nexport fn sq(x Int) Int\n  x * x\n",
     "import lib\npure fn use(x Int) Int\n  lib.sq(x) + 1\nprintln(use(3))\n", 2, [], ["pure fn 'use' prints"]),
]

for name, lib, main, rc_want, outs, errs in CASES:
    d = tempfile.mkdtemp(prefix="mxdecpkg")
    open(os.path.join(d, "lib.mxi"), "w").write(lib)
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(main)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    out = r.stdout + r.stderr
    ok = r.returncode == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[-300:]!r}"))
    if not ok:
        fails.append(name)

print("all decorator package tests passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
