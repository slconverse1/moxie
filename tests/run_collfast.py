"""Lists of records are not rebuilt when they already have the parameter's element type; a wrong element type is still
refused. Run: python3 tests/run_collfast.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).strip()

PT = "tuple Pt\n  x Int,\n  y Int\n\ntuple Other\n  x Int,\n  y Int\n\n"
CASES = [
    ("a record list is passed many times and sums right",
     PT + "fn total(ps List[Pt]) Int\n  len(ps)\n\nbase = List()\nps = for i in 0..50\n  in base\n  base = base.put(Pt(x: i, y: i))\nelse\n  base\nn = 0\nn = for k in 0..30\n  in n\n  n = n + total(ps)\nelse\n  n\nprintln(n)\n",
     0, "1581"),
    ("a list of Int is still refused where records are expected",
     PT + "fn total(ps List[Pt]) Int\n  len(ps)\n\nprintln(total(List(1, 2)))\n",
     1, "Pt"),
    ("a list of Int passed to a List[Float] parameter still converts",
     "fn avg(xs List[Float]) Float\n  xs(0)\n\nprintln(avg(List(1, 2)))\n",
     0, "1"),
    ("the caller's list is unchanged after the call",
     PT + "fn first_x(ps List[Pt]) Int\n  ps(0).x\n\nbase = List()\nbase = base.put(Pt(x: 7, y: 8))\nprintln(first_x(base))\nprintln(len(base))\n",
     0, "7"),
]
bad = 0
for name, src, want_rc, want in CASES:
    rc, out = run(src)
    if not ((rc == 0) == (want_rc == 0) and want in out):
        bad += 1
        print("FAIL:", name, "| rc", rc, "|", out[:200])
print("collection fast-path checks", len(CASES), "bad", bad)
sys.exit(1 if bad else 0)
