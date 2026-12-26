"""A `where` after a result type is a postcondition; a bound or a size condition on a type parameter goes in the brackets.  Run: python3 tests/run_where_after_result.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("a size condition after the result type is an error", "fn first_of[T, N](a Array[T][N]) T where N > 0 = a(0)\nprintln(first_of(Array(1, 2)))\n", 1, "`N` is a type parameter, so a condition on it goes in the brackets"),
 ("a bound after the result type is an error", "fn show_it[T](x T) String where T Show = \"x\"\nprintln(show_it(1))\n", 1, "a bound goes in the brackets, not after the result type"),
 ("a size condition in the brackets is checked", "fn first_of[T, N where N > 0](a Array[T][N]) T = a(0)\ne Array[Int][0] = Array()\nprintln(first_of(e))\n", 1, "fails its `where` constraint"),
 ("a postcondition after the result type still works", "fn f(x Int) Int where result > 0 = x\nprintln(f(3))\n", 0, "3"),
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
