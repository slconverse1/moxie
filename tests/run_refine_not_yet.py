"""Refinement facts from `when` arms and tuple invariants.  Run: python3 tests/run_refine_not_yet.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a guard in a when arm is a fact', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    k if k > 0 -> half(k)\n    _ -> 0\nprintln(via(4))\n", 'OK', '2'),
 ('a literal arm fixes the value', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    1 -> half(n)\n    _ -> 0\nprintln(via(1))\n", 'OK', '0'),
 ('a range arm gives its bounds', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    in 3..9 -> half(n)\n    _ -> 0\nprintln(via(5))\n", 'OK', '2'),
 ('an arm with no guard proves nothing', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    _ -> half(n)\n", 'BAD', "can't prove"),
 ('a later arm knows the earlier guard failed', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    k if k > 0 -> 0\n    _ -> half(n)\n", 'BAD', "can never be true"),
 ('a tuple parameter gives its field invariant', "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f(b Box) Int\n  half(b.w)\nprintln(f(Box(3, 4)))\n", 'OK', '1'),
 ('a built tuple gives its field invariant', "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f() Int\n  b = Box(3, 4)\n  half(b.w)\nprintln(f())\n", 'OK', '1'),
 ('a rebuilt tuple keeps the invariant', "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f(b Box) Int\n  c = Box(b.w, b.h)\n  half(c.w)\nprintln(f(Box(5, 1)))\n", 'OK', '2'),
 ('a field without an invariant is not a fact', "tuple Free(w Int, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f(b Free) Int\n  half(b.w)\n", 'BAD', "can't prove"),
 ("a bad value still fails at run time", "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f(n Int) Int\n  b = Box(n, 4)\n  half(b.w)\nprintln(f(0))\n", "RUN", "invariant of Box failed"),
 ('a rebuild keeps the fields it does not name', "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f(b Box) Int\n  c = Box(b*, h: 9)\n  half(c.w)\nprintln(f(Box(5, 1)))\n", 'OK', '2'),
 ('a rebuild that sets a refuted field is an error', "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn f(b Box) Box\n  Box(b*, w: -1)\n", 'BAD', 'can never satisfy it'),
 ('a field of a call result', "tuple Box(w Int where w > 0, h Int)\nfn half(n Int where n > 0) Int\n  n / 2\nfn grow(b Box) Box\n  Box(b.w + 1, b.h)\nprintln(half(grow(Box(3, 4)).w))\n", 'OK', '2'),
 ('a name bound by an arm is the scrutinee', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    k if k > 0 -> half(k)\n    _ -> 0\nprintln(via(4))\n", 'OK', '2'),
 ('a name arm after a guarded arm', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    k if k <= 0 -> 0\n    k -> half(k)\nprintln(via(4))\n", 'OK', '2'),
 ('an arm after a catch-all cannot be reached with a positive value', "fn half(n Int where n > 0) Int\n  n / 2\nfn via(n Int) Int\n  when n\n    k if k > 0 -> half(k)\n    k -> half(n)\n", 'BAD', 'can never be true'),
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
