"""Local constants (`N = 5`, `N = fib(5)`) are known to the checker: an array size of N is checked, and a local bound once hides a top-level name.  Run: python3 tests/run_local_consts.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIB = "fn fib(n Int) Int\n  if n < 2 then n else fib(n - 1) + fib(n - 2)\n\n"
CASES = [
 ("a literal local size is checked", "fn run() Int\n  N = 5\n  xs Array[Int][N] = Array(1, 2, 3)\n  len(xs)\n\nprintln(run())\n", 1, "expected `Array[Int][5]`, found `Array[Int][3]`"),
 ("a call-built local size is checked", FIB + "fn run() Int\n  N = fib(5)\n  xs Array[Int][N] = Array(1, 2, 3)\n  len(xs)\n\nprintln(run())\n", 1, "expected `Array[Int][5]`, found `Array[Int][3]`"),
 ("a call-built local size that matches runs", FIB + "fn run() Int\n  N = fib(5)\n  xs Array[Int][N] = Array(1, 2, 3, 4, 5)\n  len(xs)\n\nprintln(run())\n", 0, "5"),
 ("a local hides a top-level constant of the same name", "K = 5\n\nfn run() Int\n  K = 3\n  xs Array[Int][K] = Array(1, 2, 3)\n  len(xs)\n\nprintln(run())\n", 0, "3"),
 ("a parameter hides a top-level constant of the same name", "K = 5\n\nfn run(K Int) Int\n  xs Array[Int][3] = Array(1, 2, 3)\n  len(xs) + K\n\nprintln(run(1))\n", 0, "4"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == (rc_want == 0)) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
