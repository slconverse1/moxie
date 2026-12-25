"""`in` on a collection: the value has to be the element type.  Run: python3 tests/run_in_element.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a String value in a Set of Int is an error', 'fn f(s Set[Int], x String) Bool\n  x in s\nprintln(f(Set(1), "a"))\n', 'BAD', 'the elements are `Int`'),
 ('a Char in a Set of String is an error', 'fn f(s Set[String], c Char) Bool\n  c in s\nprintln(f(Set("a"), \'a\'))\n', 'BAD', 'the elements are `String`'),
 ('an Int in a List of Float is allowed', 'fn f(s List[Float], n Int) Bool\n  n in s\nprintln(f(List(1.0), 1))\n', 'OK', 'true'),
 ('a matching element type is fine', 'fn f(s Set[Int], x Int) Bool\n  x in s\nprintln(f(Set(1), 1))\n', 'OK', 'true'),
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
