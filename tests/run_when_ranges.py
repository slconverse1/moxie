"""`when` on tuples with integer ranges: each range column is cut into intervals and checked.  Run: python3 tests/run_when_ranges.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('ranges on Int and Bool cover every value', 'fn f(p (Int[0..9], Bool)) Int\n  when p\n    (in 0..4, true) -> 1\n    (in 0..4, false) -> 2\n    (in 5..9, _) -> 3\nprintln(f((1, true)))\n', 'OK', '1'),
 ('Bool columns cover both values', 'fn f(p (Bool, Bool)) Int\n  when p\n    (true, true) -> 1\n    (true, false) -> 2\n    (false, _) -> 3\nprintln(f((true, true)))\n', 'OK', '1'),
 ('an open range covers the negatives', 'fn f(p (Int, Bool)) Int\n  when p\n    (in 0..4, true) -> 1\n    (in 0..4, false) -> 2\n    (in ..-1, _) -> 4\n    (in 5.., _) -> 3\nprintln(f((1, true)))\n', 'OK', '1'),
 ('a wildcard row after ranges', 'fn f(p (Int, Int)) Int\n  when p\n    (in 0..4, _) -> 1\n    (_, _) -> 0\nprintln(f((1, 2)))\n', 'OK', '1'),
 ('a missing range of negatives is an error', 'fn f(p (Int, Bool)) Int\n  when p\n    (in 0..4, true) -> 1\n    (in 0..4, false) -> 2\n    (in 5.., _) -> 3\nprintln(f((1, true)))\n', 'BAD', 'does not cover `(..-1, _)`'),
 ('a gap at the top of a bounded range', 'fn f(p (Int[0..9], Bool)) Int\n  when p\n    (in 0..4, true) -> 1\n    (in 0..4, false) -> 2\n    (in 5..8, _) -> 3\nprintln(f((1, true)))\n', 'BAD', 'does not cover `(9, _)`'),
 ('a Bool pair with a missing case', 'fn f(p (Bool, Bool)) Int\n  when p\n    (true, true) -> 1\n    (false, _) -> 3\nprintln(f((true, true)))\n', 'BAD', 'does not cover `(true, false)`'),
]

fails = []
for name, src, want, word in CASES:
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    if want == "BAD":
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
