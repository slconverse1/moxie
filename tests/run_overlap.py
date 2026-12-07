"""Overlapping impls are errors: a generic impl and a specific one for the same type, and two operator impls that take the same right-hand type.
Impls for different types, or for different right-hand types, are fine.  Run: python3 tests/run_overlap.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/.."
BOX = '''tuple Box[E]
  v E
interface Show[E]
  fn show(self) String
'''
STAMP = '''tuple Stamp deriving show
  t Int
tuple Gap deriving show
  n Int
tuple Mark deriving show
  m Int
interface Sub[R, O]
  fn -(self, other R) O
'''
CASES = [
 ("a generic impl and a specific impl for the same type overlap",
  BOX + 'impl[E] Show[E] for Box[E]\n  override fn show(self) String\n    "generic"\nimpl Show[Int] for Box[Int]\n  override fn show(self) String\n    "int"\n', "overlap"),
 ("two operator impls taking the same right-hand type are ambiguous",
  STAMP + 'impl Sub[Stamp, Gap] for Stamp\n  override fn -(self, other Stamp) Gap\n    Gap(n: self.t - other.t)\nimpl Sub[Stamp, Mark] for Stamp\n  override fn -(self, other Stamp) Mark\n    Mark(m: 0)\n', "ambiguous"),
 ("the same generic shape on different targets is fine", "tuple Lit deriving show\n  value Int\ntuple Add[E] deriving show\n  left E\n  right E\ninterface Eval[E]\n  fn eval(self) Int\nimpl[E] Eval[E] for Lit\n  override fn eval(self) Int\n    self.value\nimpl[E] Eval[E] for Add[E]\n  override fn eval(self) Int\n    0\nimpl Eval[Int] for Add[String]\n  override fn eval(self) Int\n    1\nprintln(Lit(2).eval())\n", None),
 ("operators with different right-hand types are fine", STAMP + 'impl Sub[Stamp, Gap] for Stamp\n  override fn -(self, other Stamp) Gap\n    Gap(n: self.t - other.t)\nimpl Sub[Gap, Mark] for Stamp\n  override fn -(self, other Gap) Mark\n    Mark(m: self.t - other.n)\nprintln(Stamp(t: 10) - Gap(n: 4))\n', None),
]
CASES += [
 ("the same generic impl twice is an error", BOX + 'impl[E] Show[E] for Box[E]\n  override fn show(self) String\n    "a"\nimpl[E] Show[E] for Box[E]\n  override fn show(self) String\n    "b"\n', "already implements"),
 ("one generic impl is fine", BOX + 'impl[E] Show[E] for Box[E]\n  override fn show(self) String\n    "a"\nprintln(Box(3).show())\n', None),
]
fails = []
for name, src, word in CASES:
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "main.mxi")
        open(p, "w").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "check" if word else "run", p], cwd=ROOT, capture_output=True, text=True)
    o = (r.stdout + r.stderr).strip()
    ok = (r.returncode != 0 and word in o) if word else r.returncode == 0
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o[:240]}"))
    if not ok: fails.append(name)
# an interface named through a package (`impl lib.Show for lib.Plain`): overrides are checked against it, and a second impl is a duplicate
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "lib"))
    open(os.path.join(d, "lib", "lib.mxi"), "w").write("export tuple Plain\n  n Int\nexport interface Show\n  fn show(self) String\n")
    one = 'import lib\nimpl lib.Show for lib.Plain\n  override fn show(self) String\n    "a"\nprintln(lib.Plain(1).show())\n'
    two = one + 'impl lib.Show for lib.Plain\n  override fn show(self) String\n    "b"\n'
    bad = 'import lib\nimpl lib.Show for lib.Plain\n  override fn bogus(self) String\n    "a"\n'
    for name, src, word in [("a qualified interface's override is checked", one, None),
                            ("a second impl of a qualified interface is a duplicate", two, "already implements"),
                            ("a misspelled override of a qualified interface is an error", bad, "has no member `bogus`")]:
        open(os.path.join(d, "main.mxi"), "w").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "check", os.path.join(d, "main.mxi")], cwd=ROOT, capture_output=True, text=True)
        o = (r.stdout + r.stderr).strip()
        ok = (r.returncode != 0 and word in o) if word else r.returncode == 0
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o[:240]}"))
        if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
