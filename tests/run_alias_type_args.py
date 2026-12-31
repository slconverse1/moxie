"""A refined alias given as a type argument is checked like a parameter declared with it: `wrap[Pos](-1)` with `fn wrap[T](x T)`
and `Box[Pos](-1)` with `tuple Box[T]` whose field has type `T`. A constant that can never meet the condition is a compile error;
other values are checked at run time. Run: python3 tests/run_alias_type_args.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POS = "type Pos = Int where self > 0\n\n"
WRAP = POS + "fn wrap[T](x T) T\n  x\n\n"
BOX = POS + "tuple Box[T]\n  v T\n\n"
CASES = [
 ("a constant that can never meet the alias, function", WRAP + "println(wrap[Pos](-1))\n", 2, "wrap` takes `Pos` for `x`"),
 ("a value that meets the alias, function", WRAP + "println(wrap[Pos](3))\n", 0, "3"),
 ("a run-time value that fails the alias, function", WRAP + "n = -1\nprintln(wrap[Pos](n))\n", 1, "precondition failed in wrap"),
 ("a constant that can never meet the alias, tuple", BOX + "println(Box[Pos](-1).v)\n", 2, "Box` takes `Pos` for `v`"),
 ("a value that meets the alias, tuple", BOX + "println(Box[Pos](4).v)\n", 0, "4"),
 ("a run-time value that fails the alias, tuple", BOX + "n = -1\nprintln(Box[Pos](n).v)\n", 1, "precondition failed in Box"),
 ("a plain type argument is not checked", "fn wrap[T](x T) T\n  x\n\nprintln(wrap[Int](-1))\n", 0, "-1"),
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
