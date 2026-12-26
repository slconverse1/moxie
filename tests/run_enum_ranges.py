"""`when` on enum cases with integer or Bool fields: the field's ranges must cover its type.  Run: python3 tests/run_enum_ranges.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a range in an enum field must cover the field', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nfn f(x Shape) Int\n  when x\n    Circle(in 0..4) -> 1\n    Square(_) -> 2\nprintln(f(Circle(1)))\n', 'BAD', 'does not cover `Circle(..-1)`'),
 ('ranges that cover an enum field are fine', 'enum Shape\n  Circle(r Int)\n  Square(s Int)\n\nfn f(x Shape) Int\n  when x\n    Circle(in ..-1) -> 0\n    Circle(in 0..4) -> 1\n    Circle(in 5..) -> 3\n    Square(_) -> 2\nprintln(f(Circle(9)))\n', 'OK', '3'),
 ("a bounded field's gap is named", 'enum Pix\n  Gray(v Int[0..9])\n  Dark\n\nfn f(x Pix) Int\n  when x\n    Gray(in 0..4) -> 1\n    Gray(in 5..8) -> 2\n    Dark -> 3\nprintln(f(Dark))\n', 'BAD', 'does not cover `Gray(9)`'),
 ("a Bool field's literals cover both values", 'enum Flag\n  On(b Bool)\n  Off\n\nfn f(x Flag) Int\n  when x\n    On(true) -> 1\n    On(false) -> 2\n    Off -> 3\nprintln(f(On(false)))\n', 'OK', '2'),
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
