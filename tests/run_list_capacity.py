"""`+` on a List or DLList with GC off: a capacity the program wrote aborts when full, even if it equals the length; a
literal-sized List grows. With GC on, `+` grows. Run: python3 tests/run_list_capacity.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, gc_off):
    d = tempfile.mkdtemp()
    if gc_off:
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('name = "c"\nentry = "main.mxi"\nmode = "gc-off"\n')
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, capture_output=True, text=True,
                       timeout=120, env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, (r.stdout + r.stderr).strip()

CASES = [
    ("GC off: a literal List grows past its length", "ys = List(1, 2)\nys = ys + 3\nprintln(ys)\n", True, 0, "List(1, 2, 3)"),
    ("GC off: a List with a written capacity aborts when full", "xs List[Int][2] = List[Int][2](1, 2)\nxs = xs + 3\n",
     True, 1, "List capacity 2 exceeded"),
    ("GC off: a written capacity fills to its limit", "z = List[Int][3](1, 2)\nz = z + 3\nprintln(z)\n", True, 0, "List(1, 2, 3)"),
    ("GC off: the written capacity holds after a copy", "z = List[Int][3](1, 2)\nz = z + 3\nz = z + 4\n", True, 1,
     "List capacity 3 exceeded"),
    ("GC off: a type's written capacity counts too", "xs List[Int][2] = List(1, 2)\nxs = xs + 3\n", True, 1,
     "List capacity 2 exceeded"),
    ("GC off: a DLList with a written capacity aborts when full", "d = DLList[Int][2](1, 2)\nd2 = d + 3\nprintln(d2)\n",
     True, 1, "DLList capacity 2 exceeded"),
    ("GC on: + grows a full List", "xs List[Int][2] = List[Int][2](1, 2)\nxs = xs + 3\nprintln(xs)\n", False, 0, "List(1, 2, 3)"),
]
bad = 0
for name, src, gc_off, want_code, want_text in CASES:
    code, out = run(src, gc_off)
    ok = code == want_code and want_text in out
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        print(out)
print("list capacity checks bad", bad)
sys.exit(1 if bad else 0)
