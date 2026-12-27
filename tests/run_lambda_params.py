"""A lambda's parameter declared with a refined alias, or with its own `where`, is checked on entry, as a function value's parameter is.
Run: python3 tests/run_lambda_params.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POS = "type Pos = Int where self > 0\n\n"
CASES = [
 ("alias parameter of a lambda, bad value", POS + "g = (k Pos) -> k * 2\nprintln(g(-1))\n", 1, "precondition failed in a function value: k > 0"),
 ("alias parameter of a lambda, good value", POS + "g = (k Pos) -> k * 2\nprintln(g(3))\n", 0, "6"),
 ("inline where on a lambda parameter, bad value", "g = (k Int where k > 0) -> k * 2\nprintln(g(-1))\n", 1, "precondition failed in a function value: k > 0"),
 ("alias lambda inside map, bad value", POS + "xs = List(1, -1)\nprintln(xs.map((k Pos) -> k * 2).collect())\n", 1, "precondition failed in a function value"),
 ("alias lambda inside map, good values", POS + "xs = List(1, 2)\nprintln(xs.map((k Pos) -> k * 2).collect())\n", 0, "List(2, 4)"),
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
