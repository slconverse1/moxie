"""A closure written on an update line into a function-typed field follows the rules for closures stored in a tuple field: `&` is a capture.  Run: python3 tests/run_update_closures.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
OP = 'tuple Op\n  f (Int) -> Int\n  label String\n'
CASES = [
 ("an update line capturing a parameter is refused without GC", OP + 'fn build(k Int) Unit\n  o = Op(f: (x Int) -> x * 2, label: "a")\n  p = o.update\n    f: (x Int) -> x + k,\n  println(p.f(5))\nbuild(3)\n', False, 2, "closure captures `k`"),
 ("a closure reading the field's old value is refused without GC", OP + 'fn main() Unit\n  o = Op(f: (x Int) -> x * 2, label: "a")\n  p = o.update\n    f: (x Int) -> &(x) + 1,\n  println(p.f(5))\nmain()\n', False, 2, "old value `&`"),
 ("a capture-free closure on an update line runs without GC", OP + 'fn main() Unit\n  o = Op(f: (x Int) -> x * 2, label: "a")\n  p = o.update\n    f: (x Int) -> x * 3,\n  println(p.f(5))\nmain()\n', False, 0, "15"),
 ("a closure reading the field's old value runs with GC", OP + 'fn main() Unit\n  o = Op(f: (x Int) -> x * 2, label: "a")\n  p = o.update\n    f: (x Int) -> &(x) + 1,\n  println(p.f(5))\nmain()\n', True, 0, "11"),
 ("a call of the field's old value is typed by the field's function type", OP + 'fn main() Unit\n  o = Op(f: (x Int) -> x * 2, label: "a")\n  p = o.update\n    f: (x Int) -> &(x) + "s",\n  println(p.f(5))\nmain()\n', False, 2, "cannot apply `+`"),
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
