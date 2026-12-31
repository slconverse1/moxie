"""A local name bound once to a value built by a pure call is a constant: it sizes an array, matches in a pattern
(with `^`), and a function literal that uses it captures nothing. A value that does not fit its sized type is refused.
Run: python3 tests/run_local_const_call.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIB = "fn fib(n Int) Int\n  if n < 2 then n else fib(n - 1) + fib(n - 2)\n\n"
LOOP = "fn sum_loop(n Int) Int\n  mutable\n    s = 0\n    for i in 1..n\n      s += i\n    s\n\n"
CASES = [
 ("a constant from a call sizes an array", LOOP + 'fn main2() Int\n  N = sum_loop(10)\n  a Array[Int][N] = fill(0)\n  N\n\nprintln(main2())\n', 0, "55"),
 ("a constant from a call matches in a pattern", FIB + 'fn main2(x Int) String\n  N = fib(10)\n  when x\n    ^N -> "match"\n    _ -> "no"\n\nprintln(main2(55))\n', 0, "match"),
 ("a literal using a constant from a call stores as a plain function", FIB + 'fn make() List[(Int) -> Int]\n  N = fib(10)\n  f = (x Int) -> x + N\n  List(f)\n\nprintln(make().first()?(1))\n', 0, "56"),
 ("a constant from a call that does not fit its type is refused", FIB + 'fn main2() Int\n  N = fib(20)\n  x Int8 = N\n  1\n\nprintln(main2())\n', 2, "does not convert to `Int8`"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
