"""An empty `Array()` does not fill a declared size: it is an error that names `fill`. An unsized `Array[Int]` may be empty.  Run: python3 tests/run_empty_array_literal.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("an empty Array() for a declared size is an error", "x Array[Int][3] = Array()\nprintln(len(x))\n", True, 1, "write `fill(value)` for the size and the value"),
 ("an empty Array() for a size from a local constant is an error", "fn run() Int\n  N = 3\n  x Array[Int][N] = Array()\n  len(x)\n\nprintln(run())\n", True, 1, "does not fill the declared size 3"),
 ("fill gives the declared size", "x Array[Int][3] = fill(0)\nprintln(x)\n", True, 0, "Array(0, 0, 0)"),
 ("an unsized empty Array() is allowed with GC on", "x Array[Int] = Array()\nprintln(len(x))\n", True, 0, "0"),
 ("an unsized empty Array() is an error with GC off", "x Array[Int] = Array()\nprintln(len(x))\n", False, 1, "capacity 0, which a GC-off Array may not have"),
 ("an Array of size 0 is an error", "x Array[Int][0] = Array()\nprintln(len(x))\n", True, 1, "an Array of size 0 holds nothing"),
 ("an Array of size 0 is an error with GC off too", "x Array[Int][0] = Array()\nprintln(len(x))\n", False, 1, "an Array of size 0 holds nothing"),
]
fails = []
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
