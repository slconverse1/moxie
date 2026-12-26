"""A closure held in a variable: its captured names are known while their types are still open.  Run: python3 tests/run_closure_open.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
CASES = [
 ('a closure held in a variable with an open captured type is refused', 'fn begin() Unit\n  xs = List()\n  f = (i Int) -> i + len(xs)\n  t Dict[String, (Int) -> Int] = Dict("a" -> f)\nbegin()\n', False, 2, 'closure captures `xs`'),
 ('a plain function value is accepted in a plain slot', 'fn use(h (Int) -> Int) Unit\n  t Dict[String, (Int) -> Int] = Dict("a" -> h)\n  println(t("a").unwrap()(1))\nfn plainf(v Int) Int\n  v * 2\nuse(plainf)\n', False, 0, '2'),
 ('a closure with no captures is accepted in a plain slot', 'fn begin() Unit\n  f = (i Int) -> i * 2\n  t Dict[String, (Int) -> Int] = Dict("a" -> f)\n  println(t("a").unwrap()(4))\nbegin()\n', False, 0, '8'),
 ('a later plain value clears the captures of a variable', 'fn begin() Unit\n  xs = List()\n  f = (i Int) -> i + len(xs)\n  f = (i Int) -> i * 3\n  t Dict[String, (Int) -> Int] = Dict("a" -> f)\n  println(t("a").unwrap()(4))\nbegin()\n', False, 0, '12'),
]
for name, src, gc, rc_want, word in CASES:
    f = make(src, gc)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == (rc_want == 0)) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
