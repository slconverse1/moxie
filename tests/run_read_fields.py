"""`read[T]` takes a field with a default from the default when the text leaves it out, and reads a generic field at the type
the caller gives (`Box[Int]`). A required field left out is still an error. Run: python3 tests/run_read_fields.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = "tuple P deriving read\n  x Int\n  y Int = 5\n\n"
B = "tuple Box[T] deriving read\n  v T\n\n"
CASES = [
 ("a default fills a field left out", P + 'println(show(read[P]("P(x: 1)")))\n', 0, "Ok(P(x: 1, y: 5))"),
 ("a default fills a positional field left out", P + 'println(show(read[P]("P(1)")))\n', 0, "Ok(P(x: 1, y: 5))"),
 ("a given default field is kept", P + 'println(show(read[P]("P(x: 1, y: 2)")))\n', 0, "Ok(P(x: 1, y: 2))"),
 ("a required field left out is an error", P + 'println(show(read[P]("P(y: 2)")))\n', 0, "missing field `x`"),
 ("a generic field reads at its type", B + 'println(show(read[Box[Int]]("Box(v: 3)")))\n', 0, "Ok(Box(v: 3))"),
 ("a generic field of the wrong type is an error", B + 'println(show(read[Box[Int]]("Box(v: \\"x\\")")))\n', 0, "is not an Int"),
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
