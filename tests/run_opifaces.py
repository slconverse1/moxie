"""Operator interfaces with a right-hand type: `interface Sub[R, O]` and `impl Sub[Stamp, Gap] for Stamp`, in both dialects.
Run: python3 tests/run_opifaces.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, gc=False, check=True):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    cmd = [sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["run", f.name] + ([] if check else ["--no-check"])
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr

METERS = """tuple Meters deriving show
  v Int

tuple Feet deriving show
  v Int

interface Add[R]
  fn +(self, other R) Self

impl Add[Feet] for Meters
  override fn +(self, other Feet) Meters
    Meters(v: self.v + other.v * 3)

"""
STAMPS = """tuple Stamp deriving show
  t Int

tuple Gap deriving show
  n Int

interface Sub[R, O]
  fn -(self, other R) O

impl Sub[Stamp, Gap] for Stamp
  override fn -(self, other Stamp) Gap
    Gap(n: self.t - other.t)

impl Sub[Gap, Stamp] for Stamp
  override fn -(self, other Gap) Stamp
    Stamp(t: self.t - other.n)

"""
CASES = [
 ("a heterogeneous operator runs", METERS + "println(Meters(v: 1) + Feet(v: 2))\n", "Meters(v: 7)"),
 ("two impls of one operator, by right-hand type", STAMPS + "println(Stamp(t: 10) - Stamp(t: 4))\nprintln(Stamp(t: 10) - Gap(n: 4))\n", "Gap(n: 6)"),
 ("the second impl's result", STAMPS + "println(Stamp(t: 10) - Gap(n: 4))\n", "Stamp(t: 6)"),
 ("a wrong result type is an error", STAMPS + "x Stamp = Stamp(t: 10) - Stamp(t: 4)\nprintln(x)\n", "mismatched types: expected `Stamp`, found `Gap`"),
 ("a right-hand type no impl takes is an error", METERS + "println(Meters(v: 1) + 5)\n", "no `+` for `Meters` taking an Int: the impl takes a Feet"),
 ("the same type on the right as the impl's is an error", METERS + "println(Meters(v: 1) + Meters(v: 2))\n", "no `+` for `Meters` taking a Meters"),
 ("a second impl with the same arguments is an error", METERS + "impl Add[Feet] for Meters\n  override fn +(self, other Feet) Meters\n    self\n", "already implements"),
 ("a generic function bounded by the interface", STAMPS + "fn gap[T Sub[T, Gap]](a T, b T) Gap\n  a - b\n\nprintln(gap(Stamp(t: 10), Stamp(t: 3)))\n", "Gap(n: 7)"),
 ("without the checker, a wrong right-hand type still aborts", METERS + "println(Meters(v: 1) + Meters(v: 2))\n", "cannot apply '+' to Meters and Meters"),
]
fails = []
for name, body, want in CASES:
    for gc in (False, True):
        rc, out = run(body, gc, check="without the checker" not in name)
        good = want in out
        print(("ok    " if good else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if good else f"  -> rc={rc} {out.strip()[:300]!r}"))
        if not good:
            fails.append(name)
print(f"{len(CASES) * 2 - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
