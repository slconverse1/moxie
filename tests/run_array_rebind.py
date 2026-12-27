"""A sized name cannot be rebound to an array of another size; a same-size rebinding is fine; a GC-off unsized array takes its capacity from a tuple literal.  Run: python3 tests/run_array_rebind.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("a sized name cannot be rebound to a larger array", "a Array[Int][2] = Array(1, 2)\na = Array(3, 4, 5)\nprintln(a)\n", True, 1, "cannot be rebound to an array of size 3"),
 ("a sized name cannot be rebound to a smaller array", "a Array[Int][2] = Array(1, 2)\na = Array(3)\nprintln(a)\n", True, 1, "cannot be rebound to an array of size 1"),
 ("a sized name can be rebound to an array of the same size", "a Array[Int][2] = Array(1, 2)\na = Array(3, 4)\nprintln(a)\n", True, 0, "Array(3, 4)"),
 ("an Array constructor with too few elements is a compile error", "a = Array[Int][3](1)\nprintln(a)\n", True, 1, "does not fill its size 3"),
 ("an Array constructor with its exact count runs", "a = Array[Int][3](1, 2, 3)\nprintln(a)\n", True, 0, "Array(1, 2, 3)"),
 ("a GC-off unsized array takes its capacity from a tuple literal", "x Array[Int] = (1, 2, 3)\nprintln(x)\n", False, 0, "Array(1, 2, 3)"),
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
