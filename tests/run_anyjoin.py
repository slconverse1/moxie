"""When one type parameter is bound by two arguments, an `any I` and a type that implements I share the `any I`; two
different concrete types conflict, and a type that doesn't implement I conflicts with `any I`.
Run: python3 tests/run_anyjoin.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANIMALS = ("interface Animal\n  fn name(self) String\n\ntuple Cat\n  n String\n\nimpl Animal for Cat\n  override fn name(self) String\n"
           "    self.n\n\ntuple Dog\n  bark String\n\nimpl Animal for Dog\n  override fn name(self) String\n    self.bark\n\n"
           "tuple Rock\n  w Int\n\n")
PAIR = "fn pair[T](a T, b T) T\n  a\n\n"
SEND = "fn send[T](c ChanW[T], v T) Unit\n  \\write(c, v)\n\n"
CASES = [
    ("two different concrete types conflict", ANIMALS + PAIR + "println(pair(Cat(n: \"a\"), Dog(bark: \"b\")).name())\n",
     2, [], ["needs one type for `T`"]),
    ("an any value and a Cat share the any type", ANIMALS + PAIR + "x any Animal = Cat(n: \"c\")\n"
     "println(pair(x, Cat(n: \"a\")).name())\n", 0, ["c"], []),
    ("a Cat and an any value share the any type, in either order", ANIMALS + PAIR + "x any Animal = Cat(n: \"c\")\n"
     "println(pair(Cat(n: \"a\"), x).name())\n", 0, ["a"], []),
    ("an any value and a type that does not implement it conflict", ANIMALS + PAIR + "x any Animal = Cat(n: \"c\")\n"
     "println(pair(x, Rock(w: 1)).name())\n", 2, [], ["needs one type for `T`"]),
    ("a ChanW of any Animal takes a Dog", ANIMALS + SEND + "rx, tx = Chan[any Animal][2]()\nsend(tx, Dog(bark: \"woof\"))\n"
     "println(\"sent\")\n", 0, ["sent"], []),
    ("a ChanW of Cat is refused a Dog", ANIMALS + SEND + "rx, tx = Chan[Cat][2]()\nsend(tx, Dog(bark: \"woof\"))\n"
     "println(\"sent\")\n", 2, [], ["where `Dog` was fixed by another argument"]),
    ("a ChanW of any Animal is refused a Rock", ANIMALS + SEND + "rx, tx = Chan[any Animal][2]()\nsend(tx, Rock(w: 1))\n"
     "println(\"sent\")\n", 2, [], ["where `Rock` was fixed by another argument"]),
    ("a List of any Animal holds a Cat and a Dog", ANIMALS + "xs = List[any Animal](Cat(n: \"a\"), Dog(bark: \"b\"))\n"
     "println(xs.len())\n", 0, ["2"], []),
]
fails = []
for name, src, rc_want, outs, errs in CASES:
    d = tempfile.mkdtemp(prefix="mxanyjoin")
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    out = r.stdout + r.stderr
    ok = r.returncode == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[-300:]!r}"))
    if not ok:
        fails.append(name)
print("all any-join checks passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
