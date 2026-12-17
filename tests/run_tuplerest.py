"""Tuple rest patterns: `(a, b, rest*)` on a tuple value.  Run: python3 tests/run_tuplerest.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
CASES = [
 ("the rest binds the others", '(first, rest*) = (1, 2, 3)\nprintln(first)\nprintln(rest(1))\n', 0, "1\n3"),
 ("the leading names take their fields", '(p, q, r*) = (1, 2, 3, 4)\nprintln(p + q)\nprintln(r(0) * 10 + r(1))\n', 0, "3\n34"),
 ("a when arm with a rest", 'fn f(t (Int, Int, Int)) Int\n  when t\n    (0, more*) -> 0\n    (a, b, more*) -> a + b\n\nprintln(f((4, 5, 6)))\nprintln(f((0, 9, 9)))\n', 0, "9\n0"),
 ("a rest arm as the whole cover", 'n = when (7, 8)\n  (a, more*) -> a\nprintln(n)\n', 0, "7"),
 ("a rest of mixed types keeps each type", '(x, xs*) = ("a", 1.5)\nprintln(xs(0))\n', 0, "1.5"),
 ("a rest is an error when it is not last", 't = (1, 2, 3)\n(a, r*, b) = t\n', 2, "must be its last item"),
 ("two rests are an error", '(a, r*, s*) = (1, 2)\n', 2, "must be its last item"),
 ("too few fields is an error", '(a, b, c, r*) = (1, 2)\nprintln(a)\n', 2, "names 3 fields before its `...rest`"),
 ("a missing arm is still reported", 'fn f(t (Int, Int, Int)) Int\n  when t\n    (0, more*) -> 0\n\nprintln(f((1, 2, 3)))\n', 2, "does not cover `(_, _, _)`"),
]
fails = []
for name, src, rc_want, word in CASES:
    for gc in (False, True):
        p = os.path.join(D, "t.mxi")
        open(p, "w").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["check" if rc_want == 2 else "run", p], cwd=ROOT, capture_output=True, text=True)
        o = r.stdout + r.stderr
        if rc_want == 2:
            good = r.returncode != 0 and word in o
        else:
            good = r.returncode == 0 and o.strip() == word
        print(("ok    " if good else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
        if not good: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
