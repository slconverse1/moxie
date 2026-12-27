"""Receivers and static functions (spec section 13): an instance function takes `self`; `static fn` is called on the type;
a plain `fn` without `self` is called by its bare name inside its impl. The four mistakes are compile errors.
Run: python3 tests/run_receivers.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = ("tuple Point(x Int, y Int)\n\nimpl Point\n  fn norm(self) Int\n    self.x + self.y\n\n"
        "  static fn origin() Point\n    Point(x: 0, y: 0)\n\n  fn helper() Int\n    3\n\n")
CASES = [
 ("self in a function that declares none", BASE + "  fn bad() Int\n    self.x\n\nprintln(1)\n", 2, "declares no `self` parameter"),
 ("self in a static function", "tuple Point(x Int, y Int)\n\nimpl Point\n  static fn bad(self) Int\n    3\n\nprintln(Point.bad())\n", 2, "is `static`, so it has no `self`"),
 ("a static function through an instance", BASE + "p = Point(x: 1, y: 2)\nprintln(p.origin())\n", 2, "is static, so it is called on the type"),
 ("a non-static function through the type name", BASE + "println(Point.helper())\n", 2, "is not static, and it has no `self`"),
 ("a valid use", BASE + "println(Point.origin().norm())\n", 0, "0"),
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
