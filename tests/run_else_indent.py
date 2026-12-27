"""An `else` lined up with a `when` under an indented value (`name =` then the `when` on indented lines).  Run: python3 tests/run_else_indent.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('else lined up with a when under an indented value runs', 'day = 3\n\nname =\n  when day\n    1 -> "Monday"\n    3 -> "Wed"\n  else "another day"\n\nprintln(name)\n', 'OK', 'Wed'),
 ('else indented under the arms is still an error', 'day = 3\n\nname =\n  when day\n    1 -> "Monday"\n    3 -> "Wed"\n    else "another day"\n\nprintln(name)\n', 'BAD', 'lined up with its `when`'),
 ('_ arm under an indented value still runs', 'day = 3\n\nname =\n  when day\n    1 -> "Monday"\n    _ -> "another day"\n\nprintln(name)\n', 'OK', 'another day'),
 ('else after a same-line when still runs', 'name = when 3\n  1 -> "a"\n  3 -> "c"\nelse "other"\nprintln(name)\n', 'OK', 'c'),
 ('a multi-line value under = still runs', 'total =\n  1 +\n  2\nprintln(total)\n', 'OK', '3'),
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
