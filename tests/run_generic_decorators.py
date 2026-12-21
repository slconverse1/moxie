"""Decorators on generic functions: a decorated generic fn works at several types, takes explicit type arguments, recurses through
its wrapper, takes a decorator factory, crosses packages, and keeps the effect checks. Run: python3 tests/run_generic_decorators.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = ("fn log_calls[T](f (T) -> T) (T) -> T\n  inner = fn(x T) T\n    println(\"in\")\n    r = f(x)\n"
       "    println(\"out\")\n    r\n  inner\n\n")
CASES = [
    ("a generic decorated fn works at two types", LOG + "decorate log_calls\nfn id[T](x T) T\n  x\n\n"
     "println(id(3))\nprintln(id(\"s\"))\n", 0, ["in\nout\n3\nin\nout\ns"], []),
    ("explicit type arguments reach the decorated fn", LOG + "decorate log_calls\nfn id[T](x T) T\n  x\n\n"
     "println(id[Int](4))\n", 0, ["in\nout\n4"], []),
    ("a generic decorated fn recurses through its wrapper", "fn log2[T](f (Int, T) -> T) (Int, T) -> T\n  inner = fn(n Int, x T) T\n"
     "    f(n, x)\n  inner\n\ndecorate log2\nfn count[T](n Int, x T) T\n  if n <= 0\n    x\n  else\n    count(n - 1, x)\n\n"
     "println(count(2, \"z\"))\n", 0, ["z"], []),
    ("a decorator factory works on a generic fn", "fn tag_with[T](s String, f (T) -> T) (T) -> T\n  inner = fn(x T) T\n"
     "    println(s)\n    f(x)\n  inner\n\nfn tag[T](s String) ((T) -> T) -> (T) -> T\n  (f (T) -> T) -> tag_with(s, f)\n\n"
     "decorate tag(\"hi\")\nfn id[T](x T) T\n  x\n\nprintln(id(7))\n", 0, ["hi\n7"], []),
    ("a pure generic decorated fn stays pure in a pure caller", "fn traced[T](f (T) -> T) (T) -> T\n  inner = fn(x T) T\n"
     "    trace(\"in\")\n    f(x)\n  inner\n\ndecorate traced\npure fn id[T](x T) T\n  x\n\n"
     "pure fn use(x Int) Int\n  id(x) + 1\nprintln(use(3))\n", 0, ["4"], []),
    ("a printing decorator on a pure generic fn is an error", LOG + "decorate log_calls\npure fn id[T](x T) T\n  x\n\n"
     "println(id(3))\n", 2, [], ["pure fn 'id' prints"]),
    ("a generic method of a concrete impl works", "tuple Box\n  v Int\n\nfn log_calls[T](f (Box, T) -> T) (Box, T) -> T\n"
     "  inner = fn(b Box, x T) T\n    println(\"in\")\n    f(b, x)\n  inner\n\nimpl Box\n"
     "  decorate log_calls\n  fn pick[T](self, x T) T\n    x\n\nprintln(Box(v: 1).pick(\"s\"))\n", 0, ["in\ns"], []),
    ("a method of a generic impl works at two types", "tuple Box[T]\n  v T\n\nfn log_calls[T](f (Box[T]) -> T) (Box[T]) -> T\n"
     "  inner = fn(b Box[T]) T\n    println(\"in\")\n    f(b)\n  inner\n\nimpl Box[T]\n  decorate log_calls\n"
     "  fn get(self) T\n    self.v\n\n  fn twice(self) T\n    self.get()\n\n"
     "println(Box(v: 5).get())\nprintln(Box(v: \"s\").twice())\n", 0, ["in\n5\nin\ns"], []),
    ("a ref self method of a generic impl changes its receiver", "tuple Box[T]\n  v T\n\nfn put_dec[T](f (ref Box[T], T) -> Unit) (ref Box[T], T) -> Unit\n"
     "  inner = fn(ref b Box[T], x T) Unit\n    f(ref b, x)\n  inner\n\nimpl Box[T]\n  decorate put_dec\n"
     "  fn put(ref self, x T) Unit\n    self.v = x\n\nb = Box(v: 1)\nref b.put(9)\nprintln(b.v)\n", 0, ["9"], []),
    ("a printing decorator on a pure method of a generic impl is an error", "tuple Box[T]\n  v T\n\nfn log_calls[T](f (Box[T]) -> T) (Box[T]) -> T\n"
     "  inner = fn(b Box[T]) T\n    println(\"in\")\n    f(b)\n  inner\n\nimpl Box[T]\n  decorate log_calls\n  pure fn get(self) T\n    self.v\n",
     2, [], ["pure fn 'get' prints"]),
    ("a trace decorator keeps a pure method of a generic impl pure", "tuple Box[T]\n  v T\n\nfn traced[T](f (Box[T]) -> T) (Box[T]) -> T\n"
     "  inner = fn(b Box[T]) T\n    trace(\"in\")\n    f(b)\n  inner\n\nimpl Box[T]\n  decorate traced\n  pure fn get(self) T\n    self.v\n\n"
     "pure fn use(b Box[Int]) Int\n  b.get() + 1\nprintln(use(Box(v: 2)))\n", 0, ["3"], []),
]
fails = []
for name, src, rc_want, outs, errs in CASES:
    d = tempfile.mkdtemp(prefix="mxgendec")
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    out = (r.stdout + r.stderr)
    ok = r.returncode == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[-300:]!r}"))
    if not ok:
        fails.append(name)
print("all generic decorator checks passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
