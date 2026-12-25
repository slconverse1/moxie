"""`moxie check --report` (GC off) for the cases the report now covers: updates in nested blocks and at the top level, a
callee that only reads its argument, and the sharing that still makes an update copy. Where the report says copies, the
program's output must still be right, so an in-place update never changes an older value. Run: python3 tests/run_report_limits.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def project(src):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "Moxie.toml"), "w") as f:
        f.write('name = "r"\nentry = "main.mxi"\nmode = "gc-off"\n')
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(src)
    return d

def report(src):
    d = project(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "--report", "main.mxi"], cwd=d, capture_output=True,
                       text=True, timeout=120, env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr

def output(src):
    d = project(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, capture_output=True, text=True,
                       timeout=120, env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, (r.stdout + r.stderr).strip()

REPORT = [
    ("an update in an if, with nothing sharing the value, is in place",
     "fn f(k Int) Array[Int][3]\n  a Array[Int][3] = fill(0)\n  if k > 0\n    in a\n    a = set(a, 0, 1)\n  a\n",
     ["in place for an Array"], []),
    ("a loop update with no sharing is in place",
     "fn f() Array[Int][3]\n  a Array[Int][3] = fill(0)\n  for i in 0..2\n    in a\n    a = set(a, i, 1)\n  else\n    a\n",
     ["in place for an Array"], []),
    ("a copy made inside the loop makes the loop's update copy",
     "fn f() Array[Int][3]\n  a Array[Int][3] = fill(0)\n  for i in 0..2\n    in a\n    b = a\n    a = set(a, i, 1)\n  else\n    a\n",
     ["was shared earlier (line 5)"], []),
    ("a borrow by a callee that only reads its argument is not sharing",
     "fn borrow(a Array[Int][3]) Int\n  0\n\nfn passed() Array[Int][3]\n  a Array[Int][3] = fill(0)\n  n = borrow(a)\n  a = set(a, 0, n)\n  a\n",
     ["in place for an Array"], []),
    ("a recursive callee that only reads its argument is not sharing",
     "fn rec(a Array[Int][3], k Int) Int\n  if k == 0\n    0\n  else\n    rec(a, k - 1) + a(0)\n\nfn passed() Array[Int][3]\n  a Array[Int][3] = fill(0)\n  n = rec(a, 2)\n  a = set(a, 0, n)\n  a\n",
     ["in place for an Array"], []),
    ("a callee that keeps its argument makes the update copy",
     "fn keep(a Array[Int][3]) Array[Int][3]\n  a\n\nfn passed() Array[Int][3]\n  a Array[Int][3] = fill(0)\n  b = keep(a)\n  a = set(a, 0, 1)\n  a\n",
     ["was shared earlier (line 6)"], []),
    ("a closure made before the update makes it copy",
     "fn passed() Int\n  a Array[Int][3] = fill(0)\n  g = () -> a(0)\n  a = set(a, 0, 1)\n  g()\n",
     ["was shared earlier (line 3)"], []),
    ("a top-level update is in place when no function uses the name",
     "a Array[Int][3] = fill(0)\na = set(a, 0, 1)\n",
     ["in place for an Array"], []),
    ("a top-level update copies when a function uses the name",
     "a Array[Int][3] = fill(0)\nfn look() Int\n  a(0)\na = set(a, 0, 1)\n",
     ["is used by a function"], [], 1),
]

REPORT += [
    ("an alias taken before a conditional update makes a later update copy",
     "fn f(c Bool) Int\n  a Array[Int][3] = fill(0)\n  if c\n    in a\n    a = set(a, 0, 1)\n  keep = a\n  a = set(a, 1, 2)\n  println(keep(1))\n  0\n\nf(true)\n",
     ["was shared earlier (line 6)"], []),
    ("a value a callee passes on to a keeper makes the update copy",
     "fn keep(a Array[Int][3]) Array[Int][3]\n  a\n\nfn wrap(p Array[Int][3]) Array[Int][3]\n  keep(p)\n\nfn passed() Int\n  a Array[Int][3] = fill(0)\n  b = wrap(a)\n  a = set(a, 0, 1)\n  println(b(0))\n  0\n\npassed()\n",
     ["was shared earlier (line 9)"], []),
]

OUTPUT = [
    ("an earlier alias keeps its value after a copy in a loop",
     "fn f() Int\n  a Array[Int][3] = fill(0)\n  keep = a\n  for i in 0..2\n    in a\n    a = set(a, i, 1)\n  else\n    a\n  println(keep(0))\n  0\n\nf()\n",
     0, ["0"]),
    ("a value kept by a callee keeps its value after the update",
     "fn keep(a Array[Int][3]) Array[Int][3]\n  a\n\nfn passed() Int\n  a Array[Int][3] = fill(0)\n  b = keep(a)\n  a = set(a, 0, 1)\n  println(b(0))\n  0\n\npassed()\n",
     0, ["0"]),
]

bad = 0
for item in REPORT:
    name, src, wants, absent = item[:4]
    want_code = item[4] if len(item) > 4 else 0
    code, out = report(src)
    ok = code == want_code and all(w in out for w in wants) and not any(a in out for a in absent)
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        print(out)
for name, src, want_code, wants in OUTPUT:
    code, out = output(src)
    ok = code == want_code and all(w in out for w in wants)
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        print(out)
print("report limits checks bad", bad)
sys.exit(1 if bad else 0)
