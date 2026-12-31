"""Contract conditions are checked at compile time: a `requires`/`ensures` (from a `where` on a parameter or the result) and a
tuple's `where` invariant name only things in scope and are Bool. Run: python3 tests/run_contract_names.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("undefined name in a parameter where", "fn f(n Int where m > 0) Int\n  n\n\nprintln(f(1))\n", 2, "undefined name `m`"),
 ("undefined name in a result where", "fn f(n Int) Int where result > m\n  n\n\nprintln(f(1))\n", 2, "undefined name `m`"),
 ("result where that is not Bool", "fn f(n Int) Int where n + 1\n  n\n\nprintln(f(1))\n", 2, "a condition must be `Bool`"),
 ("comparison of unlike types in a where", "fn f(n Int) Int where n > \"a\"\n  n\n\nprintln(f(1))\n", 2, "cannot compare"),
 ("valid result where", "fn f(n Int) Int where result > 0\n  n\n\nprintln(f(2))\n", 0, "2"),
 ("undefined name in a tuple invariant", "tuple P\n  x Int where q > 0\n\nprintln(P(1).x)\n", 2, "undefined name `q`"),
 ("tuple invariant that is not Bool", "tuple P\n  x Int where x + 1\n\nprintln(P(1).x)\n", 2, "an invariant must be `Bool`"),
 ("valid tuple invariant over a field", "tuple R\n  lo Int\n  hi Int where hi >= lo\n\nprintln(R(1, 2).hi)\n", 0, "2"),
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
