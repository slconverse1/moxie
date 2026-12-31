"""A method that a built-in type lacks is a compile error: a built-in scalar or String, a built-in collection with a program's
interface it does not implement, and a union none of whose members has the method. Valid cases still run: an interface default,
a field holding a function, and an impl for a scalar. Run: python3 tests/run_missing_methods.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZED = "interface Sized\n  fn size(self) Int\n\n"
CASES = [
 ("size on Int, a prelude tuple has a size field", "fn total(x Int) Int\n  x.size()\n\nprintln(total(3))\n", 2, "no method or function `size` for a `Int`"),
 ("size on String", "fn total(s String) Int\n  s.size()\n\nprintln(total(\"a\"))\n", 2, "no method or function `size` for a `String`"),
 ("program's interface not implemented by Int", SIZED + "fn total(x Int) Int\n  x.size()\n\nprintln(total(3))\n", 2,
  "no method or function `size` for a `Int`"),
 ("program's interface not implemented by List", SIZED + "fn total(x List[Int]) Int\n  x.size()\n\nprintln(total(List(1)))\n", 2,
  "no method or function `size` for a `List[Int]`"),
 ("interface implemented by Int runs", SIZED + "impl Sized for Int\n  override fn size(self) Int\n    self\n\nfn total(x Int) Int\n  x.size()\n\nprintln(total(3))\n", 0, "3"),
 ("union of an interface and a type without its method", "interface Named\n  fn label(self) String\n\nfn show_it(x Named | Option[Int]) String\n  x.label()\n\nprintln(show_it(Some(3)))\n", 2,
  "may be a `Option`, which has no method `label`"),
 ("union of an interface and a type with its method", "interface Named\n  fn label(self) String\n\ntuple A\n  x Int\n\nimpl Named for A\n  override fn label(self) String\n    \"a\"\n\nfn show_it(x Named | Int) String\n  x.label()\n\nprintln(show_it(A(1)))\n", 2,
  "may be a `Int`"),
 ("union where no member has the method", "fn total(x Int | Float) Int\n  x.zzqq()\n\nprintln(total(3))\n", 2,
  "none of them has a method `zzqq`"),
 ("union where a member has a default method", "interface Named\n  fn label(self) String\n    \"default\"\n\ntuple A\n  x Int\n\nimpl Named for A\n\nimpl Named for Int\n\n"
  "fn show_it(v A | Int) String\n  v.label()\n\nprintln(show_it(A(1)))\nprintln(show_it(2))\n", 0, "default"),
 ("union where both members hold a function field", "tuple A\n  f (Int) -> Int\n\ntuple B\n  f (Int) -> Int\n\nfn ident(n Int) Int\n  n\n\n"
  "fn total(v A | B) Int\n  v.f(2)\n\nprintln(total(A(ident)))\n", 0, "2"),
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
