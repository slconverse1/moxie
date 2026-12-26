"""`when` on relation patterns (`> 0`, `<= 5`) inside enum fields and list elements.  Run: python3 tests/run_relation_fields.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a relation in an enum field must cover the field', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nfn f(x Shape) Int\n  when x\n    Circle(> 0) -> 1\n    Square(_) -> 2\nprintln(f(Circle(1)))\n', 'BAD', 'does not cover `Circle(..0)`'),
 ('complementary relations in an enum field cover it', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nfn f(x Shape) Int\n  when x\n    Circle(> 0) -> 1\n    Circle(<= 0) -> 0\n    Square(_) -> 2\nprintln(f(Circle(-1)))\n', 'OK', '0'),
 ('a relation on a bounded field covers its range', 'enum Pix\n  Gray(v Int[0..9])\n  Dark\n\nfn f(x Pix) Int\n  when x\n    Gray(>= 5) -> 1\n    Gray(< 5) -> 2\n    Dark -> 3\nprintln(f(Gray(3)))\n', 'OK', '2'),
 ('a gap between relations is named', 'enum Pix\n  Gray(v Int[0..9])\n  Dark\n\nfn f(x Pix) Int\n  when x\n    Gray(>= 6) -> 1\n    Gray(< 5) -> 2\n    Dark -> 3\nprintln(f(Dark))\n', 'BAD', 'does not cover `Gray(5)`'),
 ('a relation inside a list is checked by element', 'fn f(xs List[Int]) Int\n  when xs\n    List(> 0, rest*) -> 1\n    List(<= 0, rest*) -> 2\n    List() -> 3\nprintln(f(List(7)))\n', 'OK', '1'),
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
