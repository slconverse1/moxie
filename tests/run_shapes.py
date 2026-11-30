"""Shapes (ANONYMOUS-RECORDS.md, decision 4): a `shape` is a structural interface. A tuple or enum that has the methods it names
implements it with no `impl`; a tuple that lacks one does not; the rest of the checker (bounds, `any`) sees an ordinary
implementation. Run: python3 tests/run_shapes.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/.."
DRAW = "shape Drawable\n  fn draw(self) String\n"
CARD = "tuple Card(name String)\nimpl Card\n  fn draw(self) String\n    \"card ${self.name}\"\n"

CASES = [
    ("a type with the method satisfies a shape with no impl",
     DRAW + CARD + "fn show(d Drawable) String = d.draw()\nprintln(show(Card(\"ace\")))\n",
     "card ace\n", None),
    ("a type without the method does not satisfy the shape",
     DRAW + "tuple Deck(n Int)\nfn show[T Drawable](d T) String = d.draw()\nprintln(show(Deck(1)))\n",
     None, ["`Deck` doesn't implement `Drawable`"]),
    ("a method with a different result type does not match",
     DRAW + "tuple Card(name String)\nimpl Card\n  fn draw(self) Int\n    1\nfn show[T Drawable](d T) String = d.draw()\nprintln(show(Card(\"x\")))\n",
     None, ["doesn't implement `Drawable`"]),
    ("a shape also works as any",
     DRAW + CARD + "fn one(d any Drawable) String = d.draw()\nprintln(one(Card(\"q\")))\n",
     "card q\n", None),
    ("the shape's own interface is still explicit: an impl also works",
     "interface Named\n  fn name(self) String\ntuple Dog(n String)\nimpl Named for Dog\n  fn name(self) String\n    self.n\n"
     "fn show(x Named) String = x.name()\nprintln(show(Dog(\"Rex\")))\n",
     "Rex\n", None),
    ("a shape can't embed another interface",
     "interface I\n  fn f(self) Int\nshape S\n  I\n", None, ["lists method signatures only"]),
    ("a shape member has no body",
     "shape S\n  fn f(self) Int = 1\n", None, ["lists method signatures with no body"]),
    ("shape as an ordinary name still works",
     "shape = 3\nprintln(shape + 1)\n", "4\n", None),
]

def run(src):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "prog.mxi")
        open(path, "w", encoding="utf-8").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", path], cwd=ROOT, capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout, r.stderr

def main():
    bad = 0
    for name, src, want_out, want_err in CASES:
        rc, out, err = run(src)
        text = out + err
        if want_err is not None:
            ok = rc != 0 and all(w in text for w in want_err)
        else:
            ok = rc == 0 and out == want_out
        if ok:
            print(f"ok    {name}")
        else:
            bad += 1
            print(f"FAIL  {name}: rc {rc}\n{text[-600:]}")
    print(f"{len(CASES) - bad} of {len(CASES)} passed")
    return 1 if bad else 0

sys.exit(main())
