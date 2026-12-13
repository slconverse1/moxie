"""Built-in types and shapes (item 6, decided 2026-12-01): the prelude's functions are the built-in methods, so a change to the
prelude can change which built-in values satisfy a shape.  This table is the golden record; a change here is a decision, not a fix.
Run: python3 tests/run_prelude_shapes.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHAPES = {
    "Upper": "shape Upper\n  fn upper(self) String\n",       # prelude: upper(String) String
    "Trimmed": "shape Trimmed\n  fn trim(self) String\n",    # prelude: trim(String) String
    "Sized": "shape Sized\n  fn len(self) Int\n",             # prelude: len(String) Int and len(Collection[T]) Int
    "Counted": "shape Counted\n  fn count(self) Int\n",       # prelude: count(Collection[T]) Int
    "Sized2": "shape Sized2\n  fn size(self) Int\n",          # no prelude `size`: never matches
    "Showy": "shape Showy\n  fn show(self) String\n",         # built-in Show interface, for scalars
}
VALUES = {"String": '"ace"', "Int": "7", "Char": "'a'", "List[Int]": "List(1, 2)", "Bool": "true"}
# golden: shape -> value type -> does the value satisfy the shape
GOLDEN = {
    "Upper":   {"String": True,  "Int": False, "Char": False, "List[Int]": False, "Bool": False},
    "Trimmed": {"String": True,  "Int": False, "Char": False, "List[Int]": False, "Bool": False},
    "Sized":   {"String": True,  "Int": False, "Char": False, "List[Int]": True,  "Bool": False},
    "Counted": {"String": False, "Int": False, "Char": False, "List[Int]": True,  "Bool": False},
    "Sized2":  {"String": False, "Int": False, "Char": False, "List[Int]": False, "Bool": False},
    "Showy":   {"String": True,  "Int": True,  "Char": True,  "List[Int]": False, "Bool": True},
}

def satisfies(shape, value):
    src = SHAPES[shape] + f'fn f[T {shape}](x T) String = "ok"\nprintln(f({VALUES[value]}))\n'
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as fh:
        fh.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", "check", fh.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(fh.name)
    return r.returncode == 0

fails = []
for shape, row in GOLDEN.items():
    for value, want in row.items():
        got = satisfies(shape, value)
        ok = got == want
        if not ok:
            fails.append(f"{shape}/{value}")
        print(("ok    " if ok else "FAIL  ") + f"{value} {'satisfies' if want else 'does not satisfy'} {shape}" + ("" if ok else f"  (got {got})"))

print()
print("FAILURES: " + ", ".join(fails) if fails else "all built-in shape matches as recorded")
sys.exit(1 if fails else 0)
