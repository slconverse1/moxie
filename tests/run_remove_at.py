"""remove and remove_at: each gives a List without one item, from a List, an Array or a DLList. Run: python3 tests/run_remove_at.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr

CASES = [
    ("a List loses the item at a position", "println(remove_at(List(1, 2, 3), 1))\n", 0, "List(1, 3)"),
    ("a DLList gives a List without the item", "println(remove_at(DLList(1, 2, 3), 1))\n", 0, "List(1, 3)"),
    ("remove on a DLList gives a List without the item", "println(remove(DLList(1, 2, 3), 2))\n", 0, "List(1, 3)"),
]
bad = 0
for name, src, want_code, want_text in CASES:
    code, out = run(src)
    ok = code == want_code and want_text in out and "TypeError" not in out
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        print(out)
print("remove_at checks bad", bad)
sys.exit(1 if bad else 0)
