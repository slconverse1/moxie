"""A closure is never a value of a declared value type: fields and constructor arguments.  Run: python3 tests/run_lambda_fields.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a closure assigned to a field of a value type is an error', 'tuple Box(v Int, w Int)\n\nfn bump(b Box) Box\n  b.v = (x) -> x\n  b\n\nprintln(bump(Box(1, 2)).w)\n', 'BAD', 'expected `Int`, found a function'),
 ('a closure passed to a field of a value type is an error', 'tuple Holder(f Int, n Int)\n\nprintln(Holder((x) -> x + 1, 3).n)\n', 'BAD', 'expected `Int`'),
 ('a closure in a function-typed field is fine', 'tuple Holder(f (Int) -> Int, n Int)\n\nprintln(Holder((x) -> x + 1, 3).f(4))\n', 'OK', '5'),
 ('a closure into a field of a generic type instantiated as Int', 'tuple Slot[T](v T, n Int)\n\nfn set_it(s Slot[Int]) Slot[Int]\n  s.v = (x) -> x * 2\n  s\n\nprintln(set_it(Slot(1, 1)).n)\n', 'BAD', 'expected `Int`, found a function'),
 ('a closure into a generic function-typed field', 'tuple Slot[F](f F, n Int)\n\nfn set_it(s Slot[(Int) -> Int]) Slot[(Int) -> Int]\n  s.f = (x) -> x * 2\n  s\n\nprintln(set_it(Slot((x) -> x, 1)).f(4))\n', 'OK', '8'),
]

fails = []
for name, src, want, word in CASES:
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    if want == "WARN":
        cmd = [sys.executable, "-m", "moxie", "check", p]
        good_rc = lambda rc: rc == 0
    elif want == "BAD":
        cmd = [sys.executable, "-m", "moxie", "--prove", "check", p]
        good_rc = lambda rc: rc != 0
    elif want == "RUN":
        cmd = [sys.executable, "-m", "moxie", "run", p]
        good_rc = lambda rc: rc != 0
    else:
        cmd = [sys.executable, "-m", "moxie", "run", p]
        good_rc = lambda rc: rc == 0
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    o = r.stdout + r.stderr
    good = good_rc(r.returncode) and (word in o if word else True)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
    if not good:
        fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
