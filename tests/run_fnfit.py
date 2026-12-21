"""A function value fits a function-typed parameter when its parameters are wider than or equal to the expected ones (a
function that takes any Animal fits where a Cat is passed), and a function of another number of parameters never fits.
Run: python3 tests/run_fnfit.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANIMALS = ("interface Animal\n  fn name(self) String\n\ntuple Cat\n  n String\n\nimpl Animal for Cat\n  override fn name(self) String\n"
           "    self.n\n\ntuple Dog\n  bark String\n\nimpl Animal for Dog\n  override fn name(self) String\n    self.bark\n\n")
CHECK = "fn check_animal(f (any Animal) -> Bool, c any Animal) Bool\n  f(c)\n\n"
CASES = [
    ("a function of any Animal fits where a Cat function is expected", ANIMALS +
     "fn is_named_animal(a any Animal) Bool\n  a.name() == \"Tom\"\n\nfn check_cat(f (Cat) -> Bool, c Cat) Bool\n  f(c)\n\n"
     "println(check_cat(is_named_animal, Cat(n: \"Tom\")))\n", 0, ["true"], []),
    ("a function of only Cat is refused where an any Animal function is expected", ANIMALS +
     "fn is_named_cat(c Cat) Bool\n  c.n == \"Tom\"\n\n" + CHECK + "println(check_animal(is_named_cat, Cat(n: \"Tom\")))\n",
     2, [], ["expected `(any Animal) -> Bool`"]),
    ("a Dog cannot reach a Cat-only function", ANIMALS + "fn is_named_cat(c Cat) Bool\n  c.n == \"Tom\"\n\n" + CHECK +
     "println(check_animal(is_named_cat, Dog(bark: \"woof\")))\n", 2, [], ["expected `(any Animal) -> Bool`"]),
    ("a function of another number of parameters is refused", "fn log2(f (Int) -> Int) Int\n  f(1)\n\n"
     "fn two(a Int, b Int) Int\n  a + b\n\nprintln(log2(two))\n", 2, [], ["another number of parameters"]),
    ("a bound lambda with the wrong arity is refused", "fn apply1(f (Int) -> Int, b Int) Int\n  f(b)\n\n"
     "fn at(k Int) Int\n  lam = fn(b Int, j Int) Int\n    b\n  apply1(lam, k)\n\nprintln(at(1))\n", 2, [],
     ["another number of parameters"]),
    ("a generic callee refuses a bound lambda of the wrong arity", "tuple Box[T]\n  v T\n\nfn apply1[T](f (Box[T]) -> T, b Box[T]) T\n"
     "  f(b)\n\nfn at[T](b Box[T]) T\n  lam = fn(c Box[T], j Int) T\n    c.v\n  apply1(lam, b)\n\nprintln(at(Box(v: 5)))\n",
     2, [], ["another number of parameters"]),
    ("a function returning any Animal is refused where a Cat is expected", ANIMALS +
     "fn make_animal() any Animal\n  Cat(n: \"Tom\")\n\nfn need_cat(f () -> Cat) String\n  f().n\n\n"
     "println(need_cat(make_animal))\n", 2, [], ["expected `() -> Cat`, found `() -> any Animal`"]),
    ("a function returning a Cat fits where any Animal is expected", ANIMALS +
     "fn make_cat() Cat\n  Cat(n: \"Tom\")\n\nfn show(f () -> any Animal) String\n  f().name()\n\n"
     "println(show(make_cat))\n", 0, ["Tom"], []),
    ("a function that returns a Dog as any Animal runs", ANIMALS +
     "fn make_animal() any Animal\n  Dog(bark: \"woof\")\n\nfn show(f () -> any Animal) String\n  f().name()\n\n"
     "println(show(make_animal))\n", 0, ["woof"], []),
    ("an Atom of Cat is refused where an Atom of any Animal is expected", ANIMALS +
     "fn to_dog(_ any Animal) any Animal\n  Dog(bark: \"woof\")\n\nfn put_dog(c Atom[any Animal]) Int\n  swap(c, to_dog)\n  0\n\n"
     "cat_cell = Atom[Cat](Cat(n: \"a\"))\nput_dog(cat_cell)\nprintln((@cat_cell).name())\n",
     2, [], ["expected `Atom[any Animal]`, found `Atom[Cat]`"]),
    ("an Atom of any Animal is passed where it is expected", ANIMALS +
     "fn to_dog(_ any Animal) any Animal\n  Dog(bark: \"woof\")\n\nfn put_dog(c Atom[any Animal]) Int\n  swap(c, to_dog)\n  0\n\n"
     "cell = Atom[any Animal](Cat(n: \"a\"))\nput_dog(cell)\nprintln((@cell).name())\n", 0, ["woof"], []),
    ("an Atom of Cat is refused where it is read as an Atom of any Animal", ANIMALS +
     "fn read_it(c Atom[any Animal]) String\n  (@c).name()\n\ncat_cell = Atom[Cat](Cat(n: \"a\"))\nprintln(read_it(cat_cell))\n",
     2, [], ["expected `Atom[any Animal]`, found `Atom[Cat]`"]),
    ("a ChanW of Cat is refused where a ChanW of any Animal is expected", ANIMALS +
     "fn feed(c ChanW[any Animal]) Unit\n  ()\n\nrx, tx = Chan[Cat][2]()\nfeed(tx)\nprintln(\"sent\")\n",
     2, [], ["expected `ChanW[any Animal]`, found `ChanW[Cat]`"]),
    ("a ChanW of any Animal is accepted where a ChanW of Cat is expected", ANIMALS +
     "fn feed(c ChanW[Cat]) Unit\n  \\write(c, Cat(n: \"a\"))\n\nrx, tx = Chan[any Animal][2]()\nfeed(tx)\nprintln(\"sent\")\n",
     0, ["sent"], []),
    ("a ChanR of any Animal is refused where a ChanR of Cat is expected", ANIMALS +
     "fn take_cat(r ChanR[Cat]) Int\n  0\n\nrx, tx = Chan[any Animal][2]()\ntake_cat(rx)\nprintln(\"got\")\n",
     2, [], ["expected `ChanR[Cat]`, found `ChanR[any Animal]`"]),
    ("a ChanR of Cat is accepted where a ChanR of any Animal is expected", ANIMALS +
     "fn take_wide(r ChanR[any Animal]) Int\n  0\n\nrx, tx = Chan[Cat][2]()\ntake_wide(rx)\nprintln(\"got\")\n",
     0, ["got"], []),
    ("a write of a Cat into a ChanW of any Animal runs", ANIMALS +
     "fn send_cat(c ChanW[any Animal]) Unit\n  \\write(c, Cat(n: \"a\"))\n\nrx, tx = Chan[any Animal][2]()\nsend_cat(tx)\nprintln(\"sent\")\n",
     0, ["sent"], []),
    ("the prelude's Contravariant needs no declaration", 
     "tuple Pred[A]\n  test (A) -> Bool\n\nimpl Contravariant for Pred\n  override fn contramap[A, B](self Pred[A], f (B) -> A) Pred[B]\n"
     "    Pred(test: (b B) -> self.test(f(b)))\n\nlong_text = Pred(test: (s String) -> s.len() > 3)\n"
     "by_len = long_text.contramap((n Int) -> \"${n}\")\nprintln(by_len.test(12345))\nprintln(by_len.test(2))\n",
     0, ["true", "false"], []),
    ("an undefined interface in a List of any is an error", "crowd = List[any Voice][4]()\nprintln(crowd.len())\n",
     2, [], ["unknown interface `Voice`"]),
    ("an undefined interface in a parameter's any type is an error", "fn f(x any Voice) Int\n  0\nprintln(f(3))\n",
     2, [], ["unknown interface `Voice`"]),
    ("a defined interface in a List of any is fine", ANIMALS + "crowd = List[any Animal][2](Cat(n: \"a\"))\nprintln(crowd.len())\n",
     0, ["1"], []),
    ("a bound lambda with the right arity is fine", "fn apply1(f (Int) -> Int, b Int) Int\n  f(b)\n\n"
     "fn at(k Int) Int\n  lam = fn(b Int) Int\n    b + 1\n  apply1(lam, k)\n\nprintln(at(1))\n", 0, ["2"], []),
]
fails = []
for name, src, rc_want, outs, errs in CASES:
    d = tempfile.mkdtemp(prefix="mxfnfit")
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    out = r.stdout + r.stderr
    ok = r.returncode == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[-300:]!r}"))
    if not ok:
        fails.append(name)
print("all function-fit checks passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
