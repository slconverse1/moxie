"""A parameter declared `i Int[0..<n]` with a symbolic bound (a size or another parameter) becomes the condition
`0 <= i < n`, proved at each call from the argument's size. A call that can never meet it is refused; a call
with a proved index compiles without a warning. A literal range keeps its old behaviour.
Run: python3 tests/run_index_range.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = "fn get[T, n](xs Array[T][n], i Int[0..<n]) T\n  xs(i)\n\n"
CASES = [
 ("a proved index compiles with no warning",
  HEAD + "fn main() Unit\n  nums = Array[Int][5](1, 2, 3, 4, 5)\n  println(get(nums, 2))\n\nmain()\n",
  0, "3", ["can't prove", "needs"]),
 ("an index past the size is refused",
  HEAD + "fn main() Unit\n  nums = Array[Int][5](1, 2, 3, 4, 5)\n  println(get(nums, 7))\n",
  1, "needs `i in Int[0..<n]` for `i`, but here it can never be true", None),
 ("an index equal to the size is refused",
  HEAD + "fn main() Unit\n  nums = Array[Int][5](1, 2, 3, 4, 5)\n  println(get(nums, 5))\n",
  1, "can never be true", None),
 ("a literal range keeps its old check",
  "fn first(i Int[0..4]) Int\n  i\n\nfn main() Unit\n  println(first(2))\n\nmain()\n",
  0, "2", None),
]
fails = []
for name, src, rc_want, word, absent in CASES:
    for gc in (True, False):
        f = make(src, gc)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
        drop(f)
        o = r.stdout + r.stderr
        bad_absent = absent is not None and any(a in o for a in absent)
        ok = (r.returncode == rc_want or (rc_want == 1 and r.returncode != 0)) and word in o and not bad_absent
        label = name + (" (gc)" if gc else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
        if not ok: fails.append(label)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
