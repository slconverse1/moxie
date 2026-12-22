"""A declared 2-d Array shape must match its literal: a single row (strict or keyword form) is a compile error.  Run: python3 tests/run_marr_shape.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr

CASES = [
    ("a shaped constructor keeps its shape", 'g = Array[Int][2, 3]((10, 20, 30, 40, 50, 60))\nprintln(g(1, 2))\n', 0, "60"),
    ("a shaped constructor without the element type keeps its shape", 'g = Array[2, 3](10, 20, 30, 40, 50, 60)\nprintln(g(1, 2))\n', 0, "60"),
    ("a shaped constructor with the wrong count aborts", 'g = Array[Int][2, 2](1, 2, 3)\nprintln(g)\n', 1, "needs 4 elements"),
    ("a single row for a 2-d shape is a compile error", 'grid Array[Int][2, 3] = (10, 20)\nprintln(grid(0, 0))\n', 2,
     "the declared shape [2, 3] does not match this literal, whose shape is [2]"),
    ("the keyword form of one value a line is a compile error", 'grid Array[Int][2, 3] =\nArray\n  10\n  20\nprintln(grid(0, 0))\n', 2,
     "the declared shape [2, 3] does not match this literal, whose shape is [2, 1]"),
    ("a ; grid of the declared shape runs", 'grid Array[Int][2, 3] = (\n  10, 20, 30 ;\n  40, 50, 60\n)\nprintln(grid(1, 2))\n', 0, "60"),
    ("fill still makes a shaped Array", 'm Array[Int][2, 3] = fill(0)\nprintln(len(m))\n', 0, "6"),
    ("fill on the next line still makes a shaped Array", 'm Array[Int][2, 3] =\n  fill(0)\nprintln(len(m))\n', 0, "6"),
    ("a 1-d Array with one indented value a line runs", 'numbers Array[Int] =\n  10\n  20\n  30\nprintln(numbers)\nprintln(len(numbers))\n', 0, "Array(10, 20, 30)\n3"),
    ("a 1-d Array whose declared size differs is an error", 'numbers Array[Int][4] =\n  10\n  20\n  30\nprintln(numbers)\n', 2,
     "the declared size 4 does not match the 3 elements"),
    ("a free-style grid, one row a line, runs", 'grid Array[Int][2, 3] =\n  10, 20, 30 ;\n  40, 50, 60\nprintln(grid(1, 2))\n', 0, "60"),
    ("a free-style grid with ; after every row runs", 'grid Array[Int][2, 3] =\n  10, 20, 30 ;\n  40, 50, 60 ;\nprintln(grid(1, 2))\n', 0, "60"),
    ("a free-style grid with rows of different lengths is an error", 'g Array[Int][2, 3] =\n  1, 2, 3 ;\n  4, 5\nprintln(g(0, 0))\n', 2,
     "the rows of this Array literal have different lengths"),
    ("a free-style grid of the wrong shape is an error", 'g Array[Int][2, 3] =\n  1, 2, 3 ;\n  4, 5, 6 ;\n  7, 8, 9\nprintln(g(0, 0))\n', 2,
     "the declared shape [2, 3] does not match this literal, whose shape is [3, 3]"),
]
fails = []
for name, src, rc_want, want in CASES:
    rc, out = run(src)
    ok = rc == rc_want and want in out
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:200]!r}"))
    if not ok:
        fails.append(name)
print("all array shape checks passed" if not fails else f"FAILURES: {len(fails)}")
sys.exit(1 if fails else 0)
