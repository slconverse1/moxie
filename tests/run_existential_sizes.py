"""Existential result sizes (`Array[Int][?k]`): a result's `where` may name its size `k` (the length of the result), the
caller's value is a size of its own, and two values from different calls are different sizes, so a function that needs
one size for two arguments refuses them. Two arguments of different known sizes are refused the same way, and at run
time a function value that is called with different sizes aborts.
Run: python3 tests/run_existential_sizes.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = ("fn is_even(x Int) Bool\n  x % 2 == 0\n\n"
        "fn is_odd(x Int) Bool\n  x % 2 == 1\n\n"
        "fn evens[n](xs Array[Int][n]) Array[Int][?k] where k <= n\n  filter(is_even, xs).collect()\n\n"
        "fn odds[n](xs Array[Int][n]) Array[Int][?k] where k <= n\n  filter(is_odd, xs).collect()\n\n"
        "fn pair[n](xs Array[Int][n], ys Array[Int][n]) Int\n  n\n\n")
CASES = [
 ("a result is the size its condition allows",
  HEAD + "fn main() Unit\n  nums = Array[Int][6](1, 2, 3, 4, 5, 6)\n  println(evens(nums))\n\nmain()\n",
  0, "Array(2, 4, 6)", None),
 ("the same existential value may be passed twice",
  HEAD + "fn main() Unit\n  nums = Array[Int][6](1, 2, 3, 4, 5, 6)\n  e = evens(nums)\n  println(pair(e, e))\n\nmain()\n",
  0, "3", None),
 ("two values from different calls are refused for one size",
  HEAD + "fn main() Unit\n  nums = Array[Int][5](1, 2, 3, 4, 5)\n  e = evens(nums)\n  o = odds(nums)\n  println(pair(e, o))\n\nmain()\n",
  1, "two different calls", None),
 ("arguments of known, different sizes are refused for one size",
  HEAD + "fn main() Unit\n  a = Array[Int][2](1, 2)\n  b = Array[Int][3](1, 2, 3)\n  println(pair(a, b))\n\nmain()\n",
  1, "can never be the same size", None),
 ("a result that breaks its own condition aborts",
  "fn is_even(x Int) Bool\n  x % 2 == 0\n\n"
  "fn evens[n](xs Array[Int][n]) Array[Int][?k] where k <= 1\n  filter(is_even, xs).collect()\n\n"
  "fn main() Unit\n  nums = Array[Int][6](1, 2, 3, 4, 5, 6)\n  println(evens(nums))\n\nmain()\n",
  1, "postcondition failed in evens", None),
 ("the caller learns the result's where: a smaller size is proved, not checked at run time",
  HEAD + "fn short(xs Array[Int] where len(xs) <= 4) Int\n  len(xs)\n\n"
  "fn main() Unit\n  nums = Array[Int][4](1, 2, 3, 4)\n  small = evens(nums)\n  println(short(small))\n\nmain()\n",
  0, "2", "can't prove"),
 ("a size type parameter's where is proved from a caller's fact",
  HEAD + "fn small_only[m where m <= 4](xs Array[Int][m]) Int\n  m\n\n"
  "fn main() Unit\n  nums = Array[Int][4](1, 2, 3, 4)\n  small = evens(nums)\n  println(small_only(small))\n\nmain()\n",
  0, "2", "can't prove"),
 ("a size type parameter's where that can never hold is refused",
  HEAD + "fn small_only[m where m <= 3](xs Array[Int][m]) Int\n  m\n\n"
  "fn main() Unit\n  nums = Array[Int][4](1, 2, 3, 4)\n  println(small_only(nums))\n\nmain()\n",
  1, "can never satisfy", None),
 ("a top-level binding's length is a fact for the calls after it",
  "nums = Array[Int][4](1, 2, 3, 4)\nfn show[n](xs Array[Int][n] where n <= 3) Int\n  n\n\nprintln(show(nums))\n",
  1, "can never be true", None),
 ("a name bound to another keeps its size",
  "fn show[n](xs Array[Int][n] where n <= 3) Int\n  n\n\nfn main() Unit\n  a = Array[Int][4](1, 2, 3, 4)\n  b = a\n  println(show(b))\n\nmain()\n",
  1, "can never be true", None),
 ("a moved name keeps its size",
  "fn show[n](xs Array[Int][n] where n <= 4) Int\n  n\n\nfn main() Unit\n  a = Array[Int][4](1, 2, 3, 4)\n  b = move a\n  println(show(b))\n\nmain()\n",
  0, "4", None),
 ("a call whose result has its argument's size keeps that size",
  "fn same[n](xs Array[Int][n]) Array[Int][n]\n  xs\n\nfn show[n](xs Array[Int][n] where n <= 3) Int\n  n\n\nfn main() Unit\n  a = Array[Int][4](1, 2, 3, 4)\n  b = same(a)\n  println(show(b))\n\nmain()\n",
  1, "can never be true", None),
 ("a call whose result has its argument's size is proved at a larger bound",
  "fn same[n](xs Array[Int][n]) Array[Int][n]\n  xs\n\nfn show[n](xs Array[Int][n] where n <= 4) Int\n  n\n\nfn main() Unit\n  a = Array[Int][4](1, 2, 3, 4)\n  b = same(a)\n  println(show(b))\n\nmain()\n",
  0, "4", None),
 ("a sum size keeps the sum of its arguments' sizes, refused when it can never hold",
  "fn concat2[n, m](xs Array[Int][n], ys Array[Int][m]) Array[Int][n + m]\n  xs + ys\n\nfn show[n](xs Array[Int][n] where n <= 4) Int\n  n\n\nfn main() Unit\n  a = Array[Int][2](1, 2)\n  c = Array[Int][3](3, 4, 5)\n  b = concat2(a, c)\n  println(show(b))\n\nmain()\n",
  1, "can never be true", None),
 ("a sum size keeps the sum of its arguments' sizes, proved when it holds",
  "fn concat2[n, m](xs Array[Int][n], ys Array[Int][m]) Array[Int][n + m]\n  xs + ys\n\nfn show[n](xs Array[Int][n] where n <= 5) Int\n  n\n\nfn main() Unit\n  a = Array[Int][2](1, 2)\n  c = Array[Int][3](3, 4, 5)\n  b = concat2(a, c)\n  println(show(b))\n\nmain()\n",
  0, "5", None),
 ("an if whose branches have one size keeps it, refused when it can never hold",
  "fn show[n](xs Array[Int][n] where n <= 3) Int\n  n\n\nfn main() Unit\n  a = Array[Int][4](1, 2, 3, 4)\n  b = if true\n    a\n  else\n    a\n  println(show(b))\n\nmain()\n",
  1, "can never be true", None),
 ("an if whose branches have one size keeps it, proved when it holds",
  "fn show[n](xs Array[Int][n] where n <= 4) Int\n  n\n\nfn main() Unit\n  a = Array[Int][4](1, 2, 3, 4)\n  b = if true\n    a\n  else\n    a\n  println(show(b))\n\nmain()\n",
  0, "4", None),
 ("a function value given different sizes aborts at run time",
  "fn pair[n](xs Array[Int][n], ys Array[Int][n]) Int\n  n\n\n"
  "fn main() Unit\n  a = Array[Int][2](1, 2)\n  b = Array[Int][3](1, 2, 3)\n  f = pair\n  println(f(a, b))\n\nmain()\n",
  1, "the arguments have different sizes for `n`", None),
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
