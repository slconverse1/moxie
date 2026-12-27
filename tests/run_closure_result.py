"""A closure takes its parameter types from the function's declared result.  Run: python3 tests/run_closure_result.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a closure returned as the value takes its types from the result', 'fn g(n Int) (Int) -> String\n  (x) -> x + "a"\n\nprintln(g(3)(0))\n', 'BAD', 'cannot apply `+` to `Int` and `String`'),
 ('a closure returned inside a loop is checked', 'fn gen(n Int) (Int) -> String\n  for i in 0..<n\n    if i == 1 then\n      return (x) -> x + "a"\n  (x) -> "none"\n\nprintln(gen(3)(0))\n', 'BAD', 'cannot apply `+` to `Int` and `String`'),
 ('a closure with the right types runs', 'fn g(n Int) (Int) -> Int\n  (x) -> x + n\n\nprintln(g(3)(4))\n', 'OK', '7'),
 ('a closure with an unannotated result still runs', 'fn make(n Int) (Int) -> Int\n  f = (x) -> x + n\n  f\n\nprintln(make(2)(3))\n', 'OK', '5'),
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
