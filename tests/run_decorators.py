"""Decorators on top-level functions: `decorate w1, w2` above a `fn` (docs/decorators-proposal.md).
Each case runs with GC off and with GC on. Run: python3 tests/run_decorators.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
D = tempfile.mkdtemp(prefix="mxdec")

LOG = ("fn log_calls(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"in\")\n"
       "    r = f(x)\n    println(\"out\")\n    r\n  inner\n")
TAG_A = ("fn tag_a(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"a in\")\n"
         "    r = f(x)\n    println(\"a out\")\n    r\n  inner\n")
TAG_B = TAG_A.replace("tag_a", "tag_b").replace("a in", "b in").replace("a out", "b out")
COUNT = ("fn count_calls(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"call ${x}\")\n"
         "    f(x)\n  inner\n")
TRACED = ("fn traced(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    trace(\"in\")\n    f(x)\n  inner\n")
CHATTY = ("fn chatty(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    println(\"hi\")\n    f(x)\n  inner\n")


def run(src, *flags):
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr


CASES = [
    ("a decorated function is called through its decorator",
     LOG + "decorate log_calls\nfn double(x Int) Int\n  x * 2\nprintln(double(4))\n", 0, ["in", "out", "8"], []),
    ("the first decorator listed is the outermost",
     TAG_A + TAG_B + "decorate tag_a, tag_b\nfn inc(x Int) Int\n  x + 1\nprintln(inc(1))\n", 0,
     ["a in\nb in\n", "b out\na out\n"], []),
    ("a self-call goes through the decorator",
     COUNT + "decorate count_calls\nfn fact(n Int) Int\n  if n <= 1\n    1\n  else\n    n * fact(n - 1)\nprintln(fact(3))\n",
     0, ["call 3\ncall 2\ncall 1\n6"], []),
    ("a trace-only decorator keeps a pure function pure",
     TRACED + "decorate traced\npure fn sq(x Int) Int\n  x * x\npure fn use(x Int) Int\n  sq(x) + 1\nprintln(use(3))\n",
     0, ["10"], []),
    ("a decorator that prints makes a pure function an error",
     CHATTY + "decorate chatty\npure fn sq(x Int) Int\n  x * x\nprintln(sq(2))\n", 2, [],
     ["pure fn 'sq' prints (calls 'println')"]),
    ("a printing decorator on a pure fn says what to write instead", CHATTY + "decorate chatty\npure fn sq(x Int) Int\n  x * x\nprintln(sq(2))\n",
     2, [], ["a timing or printing version can't wrap a pure function, so use a decorator that does no timing or printing"]),
    ("a timing decorator on a pure fn says what to write instead", "fn timed(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n"
     "    t0 = monotonic()\n    f(x)\n  inner\ndecorate timed\npure fn sq(x Int) Int\n  x * x\nprintln(sq(2))\n",
     2, [], ["uses the system (calls 'monotonic')", "a timing or printing version can't wrap a pure function"]),
    ("a decorator on a generic function works",
     "fn id_dec(f (Int) -> Int) (Int) -> Int\n  f\ndecorate id_dec\nfn h[T](x T) T\n  x\nprintln(h(1))\n", 0, ["1"], []),
    ("decorate must come before a fn", "decorate log_calls\ntuple P\n  x Int\n", 2, [],
     ["`decorate` goes on the line above a `fn` declaration"]),
    ("a decorator factory is called once, when the file loads",
     "fn retry_with(n Int, f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    r = f(x)\n"
     "    println(\"attempt ${n}\")\n    r\n  inner\n"
     "fn retry(n Int) ((Int) -> Int) -> (Int) -> Int\n  (f (Int) -> Int) -> retry_with(n, f)\n"
     "decorate retry(2)\nfn dbl(x Int) Int\n  x * 2\nprintln(dbl(5))\n", 0, ["attempt 2\n10"], []),
    ("the factory's own body runs once, when the file loads",
     "fn retry_with(n Int, f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    f(x)\n  inner\n"
     "fn retry(n Int) ((Int) -> Int) -> (Int) -> Int\n  println(\"factory ran\")\n  (f (Int) -> Int) -> retry_with(n, f)\n"
     "decorate retry(2)\nfn dbl(x Int) Int\n  x * 2\nprintln(dbl(1))\nprintln(dbl(2))\n", 0, ["factory ran\n2\n4"], []),
    ("a decorated method is called through its decorator",
     "tuple C\n  n Int\n\n" + LOG.replace("Int) -> Int", "C, Int) -> Int").replace("(x Int) Int", "(c C, x Int) Int")
     .replace("f(x)", "f(c, x)") + "impl C\n  decorate log_calls\n  fn add(self, x Int) Int\n    self.n + x\nprintln(C(n: 10).add(5))\n",
     0, ["in\nout\n15"], []),
    ("a ref self method keeps its mutation through the wrapper",
     "tuple C\n  n Int\n\nfn log_calls(f (ref C, Int) -> Unit) (ref C, Int) -> Unit\n  inner = fn(ref c C, x Int) Unit\n"
     "    f(ref c, x)\n  inner\n\nimpl C\n  decorate log_calls\n  fn put(ref self, x Int) Unit\n    self.n = x\n"
     "c = C(n: 1)\nref c.put(7)\nprintln(c.n)\n", 0, ["7"], []),
    ("a self-call in a decorated method goes through the decorator",
     "tuple C\n  n Int\n\nfn count_calls(f (C, Int) -> Int) (C, Int) -> Int\n  inner = fn(c C, k Int) Int\n"
     "    println(\"call ${k}\")\n    f(c, k)\n  inner\n\nimpl C\n  decorate count_calls\n  fn down(self, k Int) Int\n"
     "    if k <= 0\n      self.n\n    else\n      self.down(k - 1)\nprintln(C(n: 9).down(2))\n", 0, ["call 2\ncall 1\ncall 0\n9"], []),
    ("a printing decorator on a pure method is an error",
     "tuple C\n  n Int\n\nfn chatty(f (C) -> Int) (C) -> Int\n  inner = fn(c C) Int\n    println(\"hi\")\n    f(c)\n"
     "  inner\n\nimpl C\n  decorate chatty\n  pure fn get(self) Int\n    self.n\nprintln(C(n: 2).get())\n", 2, [],
     ["pure fn 'get' prints (calls 'println')"]),
    ("a decorator on a method of an impl for a generic type works",
     "tuple Box[T]\n  v T\n\nfn id_dec(f (Box[Int], Int) -> Int) (Box[Int], Int) -> Int\n  f\n\nimpl Box[Int]\n"
     "  decorate id_dec\n  fn pick(self, k Int) Int\n    k\nprintln(Box(v: 1).pick(7))\n", 0, ["7"], []),
    ("two decorate lines on one fn are refused", "fn a(x Int) Int\n  x\ndecorate a\ndecorate a\nfn b(x Int) Int\n  x\nprintln(b(1))\n",
     2, [], ["put all the decorators of a fn on one `decorate` line"]),
    ("a wrong decorator names the function, not its generated name", "fn wrong(x Int) Int\n  x\ndecorate wrong\nfn f(x Int) Int\n  x\n"
     "println(f(1))\n", 2, [], ["`f` (decorated) is Int, not a function"]),
    ("a printing decorator works on a fn declared prints", "fn log_calls(f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n"
     "    println(\"in\")\n    f(x)\n  inner\ndecorate log_calls\nprints fn io_fn(x Int) Int\n  x + 1\nprintln(io_fn(1))\n",
     0, ["in\n2"], []),
    ("a decorator factory that takes an output function prints on a prints fn", "fn log_with(sink (String) -> Unit, f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    sink(\"in\")\n    f(x)\n  inner\n\nfn sink_factory(sink (String) -> Unit) ((Int) -> Int) -> (Int) -> Int\n  (f (Int) -> Int) -> log_with(sink, f)\n\nprints fn out(s String) Unit\n  println(s)\ndecorate sink_factory(out)\nprints fn io_fn(x Int) Int\n  x + 1\nprintln(io_fn(1))\n", 0, ["in\n2"], []),
    ("the same factory on a pure fn is an error", "fn log_with(sink (String) -> Unit, f (Int) -> Int) (Int) -> Int\n  inner = fn(x Int) Int\n    sink(\"in\")\n    f(x)\n  inner\n\nfn sink_factory(sink (String) -> Unit) ((Int) -> Int) -> (Int) -> Int\n  (f (Int) -> Int) -> log_with(sink, f)\n\nprints fn out(s String) Unit\n  println(s)\ndecorate sink_factory(out)\npure fn p(x Int) Int\n  x + 1\nprintln(p(1))\n", 2, [], ["pure fn 'p' prints"]),
    ("decorate is still an ordinary name", "decorate = 3\nprintln(decorate + 1)\n", 0, ["4"], []),
]
for name, src, rc_want, outs, errs in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
        if not ok:
            fails.append(label)
print(f"{len(fails)} failed" if fails else "all decorator checks passed")
sys.exit(1 if fails else 0)
