"""`xs = set(xs, i, v)` on a flat List (GC off) writes in place only when no other value shares the List's buffer.
Each case checks that the older values are unchanged, and the result is the same with GC on. Run: python3 tests/run_listset_inplace.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SRC = '''xs = List(1, 2, 3)
ys = xs
xs = set(xs, 0, 9)
println(ys)
println(xs)

a = List[Int][5](1, 2)
b = a + 3
c = b + 4
c = set(c, 0, 9)
println(a)
println(b)
println(c)

fn bump(l List[Int][3]) List[Int][3]
  l = set(l, 0, 5)
  l

q = List(1, 2, 3)
r = bump(q)
println(q)
println(r)

w = List(1, 2, 3)
w = set(w, 2, 7)
println(w)
'''
WANT = ["List(1, 2, 3)", "List(9, 2, 3)", "List(1, 2)", "List(1, 2, 3)", "List(9, 2, 3, 4)",
        "List(1, 2, 3)", "List(5, 2, 3)", "List(1, 2, 7)"]

def run(extra):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(SRC)
    r = subprocess.run([sys.executable, "-m", "moxie"] + extra + ["run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).splitlines()

bad = 0
code, out = run([])
ok = code == 0 and out == WANT
bad += 0 if ok else 1
print(("ok    " if ok else "FAIL  ") + "GC off: older values unchanged, updates correct")
if not ok:
    print(out)
code, out = run(["--gc"])
ok = code == 0 and out == WANT
bad += 0 if ok else 1
print(("ok    " if ok else "FAIL  ") + "GC on: same results")
print("listset in-place checks bad", bad)
sys.exit(1 if bad else 0)
