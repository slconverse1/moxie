"""Array + Array is typed: the result is an Array of the element type, so a mismatch is caught where the sum is used.
Run: python3 tests/run_array_plus.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr

CASES = [
    ("the sum is an Array of the element type",
     "a Array[Int] = (1, 2)\nb Array[Int] = (3, 4)\nc Array[Int] = a + b\nprintln(c)\n", 0, "Array(1, 2, 3, 4)"),
    ("the sum has the element type, so a String use is refused",
     "a Array[Int] = (1, 2)\nb Array[Int] = (3, 4)\nc = a + b\nprintln(c + \"x\")\n", 1, "cannot add a `String` to a `Array[Int]`"),
    ("the sum is not declared as the wrong element type",
     "a Array[Int] = (1, 2)\nb Array[Int] = (3, 4)\nd Array[String] = a + b\n", 1, "mismatched types: expected `Array[String]`"),
    ("adding Arrays of different element types is refused",
     "a Array[Int] = (1, 2)\nb Array[String] = (\"x\", \"y\")\nc = a + b\n", 1, "cannot add a `String`"),
    ("Int and Float arrays don't add silently, as Int and Double don't mix",
     "a Array[Int] = (1, 2)\nb Array[Float] = (3.0, 4.0)\nprintln(a + b)\n", 1, "don't mix silently"),
    ("Int and Float lists don't add silently either",
     "a List[Int] = List(1, 2)\nb List[Float] = List(3.0, 4.0)\nprintln(a + b)\n", 1, "don't mix silently"),
    ("Array + Array inside a typed function",
     "fn total(xs Array[Int]) Int\n  s = xs + xs\n  len(s)\n\nprintln(total((1, 2)))\n", 0, "4"),
]
bad = 0
for name, src, want_rc, want in CASES:
    rc, out = run(src)
    ok = (rc == 0) == (want_rc == 0) and want in out
    if not ok:
        bad += 1
        print("FAIL:", name, "| rc", rc, "|", out.strip()[:200])
print("array plus checks", len(CASES), "bad", bad)
sys.exit(1 if bad else 0)
