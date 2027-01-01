"""Size-dependent types, the run-time side: a declared size is an Int in the body (`for i in 0..<n`), a result type may
do arithmetic on sizes (`Array[T][n + m]`), and a value whose length does not fit a declared size aborts.
The compile-time proof of a result size is not part of these checks yet.
Run: python3 tests/run_size_types.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONCAT = ("fn concat2[T, n, m](xs Array[T][n], ys Array[T][m]) Array[T][n + m]\n  xs + ys\n\n")
CASES = [
 ("a declared size is an Int in the body",
  "fn show_all[n](xs Array[Int][n]) Unit\n  for i in 0..<n\n    println(xs(i))\n\n"
  "fn main() Unit\n  nums = Array[Int][3](7, 8, 9)\n  show_all(nums)\n\nmain()\n",
  0, "7\n8\n9", None),
 ("a result of size n + m",
  CONCAT + "fn main() Unit\n  a = Array[Int][2](1, 2)\n  b = Array[Int][3](3, 4, 5)\n  println(concat2(a, b))\n\nmain()\n",
  0, "Array(1, 2, 3, 4, 5)", None),
 ("a result size the facts rule out is refused",
  "fn bad[T, n, m](xs Array[T][n], ys Array[T][m] where m > 0) Array[T][n]\n  xs + ys\n\n"
  "fn main() Unit\n  println(1)\n\nmain()\n",
  1, "can never be the size its result type declares", None),
 ("a correct result size is not warned about",
  CONCAT + "fn main() Unit\n  a = Array[Int][2](1, 2)\n  b = Array[Int][3](3, 4, 5)\n  println(concat2(a, b))\n\nmain()\n",
  0, "Array(1, 2, 3, 4, 5)", "can't prove that"),
 ("a result that does not fit its declared size aborts",
  "fn concat2[T, n, m](xs Array[T][n], ys Array[T][m]) Array[T][n]\n  xs + ys\n\n"
  "fn main() Unit\n  a = Array[Int][2](1, 2)\n  b = Array[Int][3](3, 4, 5)\n  println(concat2(a, b))\n\nmain()\n",
  1, "does not fit", None),
]
fails = []
for name, src, rc_want, word, absent in CASES:
    for gc in (True, False):
        f = make(src, gc)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
        drop(f)
        o = r.stdout + r.stderr
        bad_absent = absent is not None and absent in o
        ok = (r.returncode == rc_want or (rc_want == 1 and r.returncode != 0)) and word in o and not bad_absent
        label = name + (" (gc)" if gc else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
        if not ok: fails.append(label)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
