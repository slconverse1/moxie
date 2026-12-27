"""`when` on List patterns with integer ranges: empty and rest lists, and element gaps by length.  Run: python3 tests/run_list_ranges.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('an empty list must be covered', 'fn f(xs List[Int]) Int\n  when xs\n    List(in 0..4) -> 1\n    List(_, _) -> 2\nprintln(f(List(1)))\n', 'BAD', 'does not cover `List()`'),
 ('a rest list needs its elements covered', 'fn f(xs List[Int]) Int\n  when xs\n    List() -> 0\n    List(in 0..4, rest*) -> 1\n    List(_, _, _, rest*) -> 2\nprintln(f(List(1)))\n', 'BAD', 'does not cover `List(..-1)`'),
 ('lists of every length and element are covered', 'fn f(xs List[Int]) Int\n  when xs\n    List() -> 0\n    List(in ..-1, rest*) -> 1\n    List(in 0..4, rest*) -> 2\n    List(in 5.., rest*) -> 5\nprintln(f(List(7)))\n', 'OK', '5'),
 ('a length gap past the elements is named', 'fn f(xs List[Int]) Int\n  when xs\n    List() -> 0\n    List(in ..-1, rest*) -> 1\n    List(in 0..4, rest*) -> 2\n    List(_, _, _, rest*) -> 3\n    List(_, _, rest*) -> 4\nprintln(f(List(1)))\n', 'BAD', 'does not cover `List(5..)`'),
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
