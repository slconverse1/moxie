"""A closure returned from a `do` block is checked against the written capture layout, as a closure returned directly is.  Run: python3 tests/run_closure_do.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
CASES = [
 ("a do block's lambda with the wrong capture layout is refused", "fn make(n Int) (Int) -> Int with (String)\n  do\n    (x Int) -> x + n\nprintln(make(3)(4))\n", False, 2, "expected `(Int) -> Int with (String)`"),
 ("a do block's variable holding a closure is checked", "fn make(n Int) (Int) -> Int with (String)\n  do\n    f = (x Int) -> x + n\n    f\nprintln(make(3)(4))\n", False, 2, "expected `(Int) -> Int with (String)`"),
 ("a do block with the matching layout runs", "fn make(n Int) (Int) -> Int with (Int)\n  do\n    f = (x Int) -> x + n\n    f\nprintln(make(3)(4))\n", False, 0, "7"),
]
for name, src, gc, rc_want, word in CASES:
    f = make(src, gc)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == (rc_want == 0)) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
