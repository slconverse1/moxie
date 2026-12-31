"""`is` tests on enum cases and aliases.  Run: python3 tests/run_is_cases.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('an enum case tested on an Int warns', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nfn f(n Int) Int\n  if n is Circle(r) then r else 0\nprintln(f(3))\n', 'ERR', 'is a case of another type'),
 ('an enum case tested on its enum works', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nfn area(x Shape) Int\n  if x is Circle(r) then r * r else 0\nprintln(area(Circle(3)))\nprintln(area(Square(2)))\n', 'OK', '9'),
 ('an enum case of another enum is an error', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nenum Color\n  Red\n  Blue\n\nfn f(x Shape) Int\n  if x is Red then 1 else 0\nprintln(f(Square(1)))\n', 'BAD', 'a case of another type'),
 ('an alias of a scalar, never true', 'type Id = Int\nfn f(x String) Int\n  if x is Id then 1 else 0\nprintln(f("a"))\n', 'ERR', 'can never match'),
 ('an alias of a scalar, always true', 'type Id = Int\nfn f(x Int) Int\n  if x is Id then 1 else 0\nprintln(f(3))\n', 'WARN', 'always an `Int`'),
 ('an alias of a tuple is not judged', 'type Pair = (Int, Int)\nfn f(x Int) Int\n  if x is Pair then 1 else 0\nprintln(f(3))\n', 'ERR', 'can never match'),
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
    elif want == "ERR":                       # the `is` test can never match: a refusal, not a warning
        cmd = [sys.executable, "-m", "moxie", "check", p]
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
