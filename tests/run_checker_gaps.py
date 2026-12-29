"""Checker gaps found by probing: an alias named in an `is` test, and a static call `T.m()` on a bounded type parameter
where `m` is not in the bound. Run: python3 tests/run_checker_gaps.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def chk(name, src, errors, run_out=None, flags=()):
    d = tempfile.mkdtemp(prefix="mxcg")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", *flags, "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    out = r.stdout.decode() + r.stderr.decode()
    n = out.count(": error:")
    ok = n == errors and (r.returncode == 0) == (errors == 0)
    if ok and run_out is not None:
        r2 = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
        ok = r2.returncode == 0 and r2.stdout.decode() == run_out
        out = f"run output {r2.stdout.decode()!r}"
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  ({n} errors) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("an alias of the matching type in an is test runs as that type",
    'type Id = Int\nx = 5\nif x is Id\n  println("int")\n', 0, "int\n")
chk("an alias of another type in an is test is an error",
    'type Id = Int\nx = "s"\nif x is Id\n  println("int")\n', 1)
chk("a static call on a bounded type parameter, from its bound, is fine",
    'interface Maker\n  static fn make() Int\nfn f[T Maker]() Int\n  T.make()\nprintln("x")\n', 0)
chk("a static call on a bounded type parameter, not in its bound, is an error",
    'interface Maker\n  static fn make() Int\nfn f[T Maker]() Int\n  T.nothere()\nprintln("x")\n', 1)
chk("a method missing from a prelude bound (Ordered) is an error",
    'fn f[T Ordered](x T) String\n  x.nope()\nprintln("x")\n', 1)
chk("a method missing from a prelude bound (Numeric) is an error",
    'fn f[T Numeric](x T) String\n  x.nope()\nprintln("x")\n', 1)
chk("an element of a List of T is T, so its missing method is an error",
    'interface Named\n  fn name(self) String\nfn f[T Named](xs List[T]) String\n  x = xs(0)\n  x.nope()\nprintln("x")\n', 1)
chk("a loop variable over a List of T is T, so its missing method is an error",
    'interface Named\n  fn name(self) String\nfn f[T Named](xs List[T]) String\n  for x in xs\n    x.nope()\n  "a"\nprintln("x")\n', 1)
chk("an Ordered function over a List of T with an element compare runs",
    'fn f[T Ordered](xs List[T]) T\n  best = xs(0)\n  r = for x in xs\n    in best\n    best = if x > best then x else best\n  else\n    best\n  r\nprintln(f(List(3, 9, 2)))\n', 0, "9\n")
chk("--types warns for a binding whose type the checker cannot work out",
    'price = 19.99d\nqty = 3\ntotal = price * cast[Decimal[2, 0]](qty)\nprintln(total)\n', 0, flags=("--types",))
chk("without --types the same binding is silent",
    'price = 19.99d\nqty = 3\ntotal = price * cast[Decimal[2, 0]](qty)\nprintln(total)\n', 0)
chk("--types --strict turns that warning into an error",
    'price = 19.99d\nqty = 3\ntotal = price * cast[Decimal[2, 0]](qty)\nprintln(total)\n', 1, flags=("--types", "--strict"))
chk("--strict alone leaves an ordinary program ok",
    'x = 3\nprintln(x)\n', 0, flags=("--strict",))
chk("a static call missing from a prelude Monad bound is an error",
    'fn f[M Monad](x M[Int]) M[Int]\n  M.nope()\n  x\nprintln("x")\n', 1)
chk("a static call provided by a prelude Monad bound is fine",
    'fn f[M Monad](x M[Int]) M[Int]\n  M.pure(1)\n  x\nprintln("x")\n', 0)
chk("a method missing from a Monad bound, called on a value of type M[Int], is an error",
    'fn f[M Monad](x M[Int]) M[Int]\n  x.nope()\n  x\nprintln("x")\n', 1)
chk("a method provided by a Monad bound, called on a value of type M[Int], is fine",
    'fn f[M Monad](x M[Int]) M[Int]\n  g = fn (v Int) M[Int]\n    M.pure(v)\n  x.flat_map(g)\nprintln("x")\n', 0)
chk("a refined result returned from a constant struct field is an error",
    'type Pos = Int where self > 0\ntuple R deriving show\n  n Int\nfn f() Pos\n  r = R(n: -2)\n  r.n\nprintln(f())\n', 1)
chk("a refined result returned from a constant struct field that fits is fine",
    'type Pos = Int where self > 0\ntuple R deriving show\n  n Int\nfn f() Pos\n  r = R(n: 2)\n  r.n\nprintln(f())\n', 0, "2\n")
chk("a reassigned struct binding uses the new field value",
    'type Pos = Int where self > 0\ntuple R deriving show\n  n Int\nfn f() Pos\n  r = R(-2)\n  r = R(n: 4)\n  r.n\nprintln(f())\n', 0, "4\n")
chk("a result from a pure call with no arguments that is out of range is an error",
    'type Pos = Int where self > 0\nfn g() Int\n  -1\nfn f() Pos\n  g()\nprintln(f())\n', 1)
chk("a result from a pure call on constant arguments that is out of range is an error",
    'type Pos = Int where self > 0\nfn sq(n Int) Int\n  n * n\nfn f() Pos\n  x = 3\n  sq(x) - 10\nprintln(f())\n', 1)
chk("a result from a pure call on constant arguments that is in range is fine",
    'type Pos = Int where self > 0\nfn sq(n Int) Int\n  n * n\nfn f() Pos\n  x = 3\n  sq(x) - 5\nprintln(f())\n', 0, "4\n")
chk("a loop's else value that is out of range is an error",
    'type Pos = Int where self > 0\nfn f() Pos\n  x = -10\n  r = for i in 0..3\n    in x\n    x += 2\n  else\n    x\n  r\nprintln(f())\n', 1)
chk("a loop's else value that is in range is fine",
    'type Pos = Int where self > 0\nfn f() Pos\n  x = 0\n  r = for i in 0..3\n    in x\n    x += 2\n  else\n    x\n  r\nprintln(f())\n', 0, "8\n")
chk("an outer name a loop only copies keeps its value, so returning it is checked on that value",
    'type Pos = Int where self > 0\nfn f() Pos\n  x = 0\n  for i in 0..3\n    in x\n    x += 2\n  x\nprintln(f())\n', 1)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
