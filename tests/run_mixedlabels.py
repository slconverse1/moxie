"""Tuples that mix labeled and positional fields: `(x: 1, 2)`.  Run: python3 tests/run_mixedlabels.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
CASES = [
 ("print keeps the positional field bare", 'println((x: 1, y: 2, 3))\n', 0, "(x: 1, y: 2, 3)"),
 ("a positional field is numbered by its place", 't = (x: 1, 2)\nprintln(t(1))\nprintln(t.x)\n', 0, "2\n1"),
 ("a positional field after named ones", 't = (x: 1, y: 2, 3)\nprintln(t(2))\n', 0, "3"),
 ("a positional pattern item takes its place", '(x: a, b) = (x: 7, 8)\nprintln(a + b)\n', 0, "15"),
 ("a labeled pattern with a rest", 'when (x: 1, 2, 3)\n  (x: 1, n, r*) -> println(n)\n  _ -> println("other")\n', 0, "2"),
 ("a declared-type parameter takes a mixed tuple", 'fn g(p (x Int, Int)) String\n  "${p.x} ${p(1)}"\n\nprintln(g((x: 5, 6)))\n', 0, "5 6"),
 ("a label written twice is an error", 'd = (x: 1, x: 2)\nprintln(d)\n', 2, "written twice"),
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
