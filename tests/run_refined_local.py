"""A local declared with a refined alias (`p Pos = id(k)`) is checked when the program runs, and once bound it meets
its condition for the rest of its scope: a later call that needs the condition is not warned about. A reassignment
drops that fact, and a constant that can never meet the condition is refused.
Run: python3 tests/run_refined_local.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = "type Pos = Int where self > 0\n\nfn half(n Pos) Int\n  n / 2\n\nfn id(n Int) Int\n  n\n\n"
CASES = [
 ("a checked local is a fact for a later call", HEAD + "fn main2(k Int) Int\n  p Pos = id(k)\n  half(p)\n\nprintln(main2(4))\n", 0, "2", "for the call to `half`"),
 ("a constant that can never meet the condition is refused", HEAD + "fn main2() Int\n  p Pos = -1\n  p\n\nprintln(main2())\n", 2, "can never satisfy it", None),
 ("a reassignment drops the fact", HEAD + "fn main2(k Int) Int\n  mutable\n    p Pos = id(k)\n    p = id(0 - k)\n    half(p)\n\nprintln(main2(4))\n", 1, "precondition failed in half", None),
]
fails = []
for name, src, rc_want, word, absent in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want or (rc_want == 1 and r.returncode != 0)) and word in o and (absent is None or absent not in o)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
