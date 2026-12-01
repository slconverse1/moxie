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
     "interface Named\n  fn name(self) String\ntuple Dog(n String)\nimpl Named for Dog\n  override fn name(self) String\n    self.n\nfn show(x Named) String = x.name()\nprintln(show(Dog(\"Rex\")))\n",
     "Rex\n", None),
    ("a shape embeds a shape and the type must satisfy it",
     "shape Named\n  fn name(self) String\nshape Tagged\n  Named\n  fn tag(self) String\n"
     "tuple Dog(n String)\nimpl Dog\n  fn name(self) String\n    self.n\n  fn tag(self) String\n    \"dog\"\n"
     "fn show(t Tagged) String = t.name() + \" \" + t.tag()\nprintln(show(Dog(\"Rex\")))\n",
     "Rex dog\n", None),
    ("an embedded shape the type lacks is an error",
     "shape Named\n  fn name(self) String\nshape Tagged\n  Named\n  fn tag(self) String\n"
     "tuple Cat(n String)\nimpl Cat\n  fn tag(self) String\n    \"cat\"\n"
     "fn show[T Tagged](t T) String = t.tag()\nprintln(show(Cat(\"Tom\")))\n",
     None, ["`Cat` doesn't implement `Tagged`"]),
    ("a shape with an associated type matches through the type's own",
     "shape Source\n  type Item\n  fn next(self) Item\n"
     "tuple Counter(n Int)\nimpl Counter\n  type Item = Int\n  fn next(self) Int\n    self.n\n"
     "fn first[S Source](s S) S.Item = s.next()\nprintln(first(Counter(7)))\n",
     "7\n", None),
    ("a shape type parameter is found from the method",
     "shape Getter[T]\n  fn get(self) T\n"
     "tuple Box(v Int)\nimpl Box\n  fn get(self) Int\n    self.v\n"
     "fn read[G Getter[Int]](g G) Int = g.get()\nprintln(read(Box(9)))\n",
     "9\n", None),
    ("a shape type parameter can bind to a generic instance such as List[Int]",
     "shape Getter[T]\n  fn get(self) T\n"
     "tuple Box(v List[Int])\nimpl Box\n  fn get(self) List[Int]\n    self.v\n"
     "fn read[G Getter[List[Int]]](g G) List[Int] = g.get()\nprintln(read(Box(List(1, 2))))\n"
     "fn read2[G Getter[T]](g G) T = g.get()\nprintln(read2(Box(List(3))))\n",
     "List(1, 2)\nList(3)\n", None),
    ("a shape property matches a field of the same name and type",
     "shape Named\n  name String\n"
     "tuple User(name String, age Int)\nfn show(n Named) String = n.name\nprintln(show(User(\"Al\", 3)))\n",
     "Al\n", None),
    ("a shape property with the wrong type is not satisfied",
     "shape Named\n  name String\n"
     "tuple Code(name Int)\nfn show[T Named](n T) String = n.name\nprintln(show(Code(1)))\n",
     None, ["`Code` doesn't implement `Named`"]),
    ("a type that matches a shape and also has an explicit impl of it is an error",
     DRAW + "tuple Card(name String)\nimpl Card\n  fn draw(self) String\n    \"card\"\n"
     "impl Drawable for Card\n  fn draw(self) String\n    \"impl\"\nfn show(d Drawable) String = d.draw()\nprintln(show(Card(\"a\")))\n",
     None, ["already satisfies `Drawable` by its own methods", "is redundant and would be ignored"]),
    ("a shape embeds several shapes",
     "shape Drawable\n  fn draw(self) String\nshape Sized\n  fn size(self) Int\nshape Thing\n  Drawable\n  Sized\n"
     "tuple C(n Int)\nimpl C\n  fn draw(self) String\n    \"c\"\n  fn size(self) Int\n    self.n\n"
     "fn f[T Thing](t T) String = \"${t.draw()} ${t.size()}\"\nprintln(f(C(3)))\n",
     "c 3\n", None),
    ("a + bound may not mix a shape with an interface",
     "interface Aged2\n  fn age(self) Int\nshape Named\n  fn name(self) String\n"
     "fn mixed[T Named + Aged2](t T) String = t.name()\n",
     None, ["joins the shape `Named` and the interface `Aged2`"]),
    ("a shape may not embed an interface",
     "interface Aged2\n  fn age(self) Int\nshape Thing\n  Aged2\n  fn name(self) String\n",
     None, ["a shape embeds only shapes"]),
    ("an interface may not embed a shape",
     "shape Named\n  fn name(self) String\ninterface Thing\n  Named\n  fn age(self) Int\n",
     None, ["an interface embeds only interfaces"]),
    ("a shape default body is used when the type has no such method",
     "shape Named\n  fn name(self) String\n  fn greet(self) String\n    \"hi ${self.name()}\"\n"
     "tuple P(n String)\nimpl P\n  fn name(self) String\n    self.n\n"
     "fn show[T Named](x T) String = x.greet()\nprintln(show(P(\"Al\")))\n",
     "hi Al\n", None),
    ("a type's own method overrides a shape default",
     "shape Named\n  fn name(self) String\n  fn greet(self) String\n    \"hi ${self.name()}\"\n"
     "tuple P(n String)\nimpl P\n  fn name(self) String\n    self.n\n  fn greet(self) String\n    \"yo\"\n"
     "fn show[T Named](x T) String = x.greet()\nprintln(show(P(\"Al\")))\n",
     "yo\n", None),
    ("a shape default works through a plain parameter",
     "shape Named\n  fn name(self) String\n  fn greet(self) String\n    \"hi ${self.name()}\"\n"
     "tuple P(n String)\nimpl P\n  fn name(self) String\n    self.n\n"
     "fn show(x Named) String = x.greet()\nprintln(show(P(\"Bo\")))\n",
     "hi Bo\n", None),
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
