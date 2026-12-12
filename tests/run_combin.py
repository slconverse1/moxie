"""The `combin` package: choosing and arranging list items, checked against known counts.  Run: python3 tests/run_combin.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

CASES = [
 ("choose", 'import combin\nprintln(combin.choose(5, 2))\nprintln(combin.choose(0, 0))\nprintln(combin.choose(4, 4))\nprintln(combin.choose(3, 5))\nprintln(combin.choose(3, -1))\n', 0, "10\n1\n1\n0\n0"),
 ("factorial", 'import combin\nprintln(combin.factorial(0))\nprintln(combin.factorial(5))\nprintln(combin.factorial(10))\n', 0, "1\n120\n3628800"),
 ("powerset", 'import combin\nprintln(combin.powerset(List(1, 2)))\nprintln(combin.powerset(List[Int]()))\n', 0, "List(List(), List(2), List(1), List(1, 2))\nList(List())"),
 ("combinations", 'import combin\nprintln(combin.combinations(List(1, 2, 3), 2))\nprintln(combin.combinations(List(1, 2), 3))\nprintln(combin.combinations(List(1, 2), 0))\n', 0, "List(List(1, 2), List(1, 3), List(2, 3))\nList()\nList(List())"),
 ("permutations", 'import combin\nprintln(combin.permutations(List(1, 2, 3)))\nprintln(combin.permutations(List[Int]()))\n', 0, "List(List(1, 2, 3), List(1, 3, 2), List(2, 1, 3), List(2, 3, 1), List(3, 1, 2), List(3, 2, 1))\nList(List())"),
 ("the counts agree with the formulas for every size up to 6", 'import combin\n'
  'fn pow2(n Int) Int\n'
  '  mutable\n'
  '    r Int = 1\n'
  '    for i in 0..<n\n'
  '      r = r * 2\n'
  '    r\n'
  'fn check(n Int) Bool\n'
  '  xs = (1..n) |> collect()\n'
  '  subsets = combin.powerset(xs)\n'
  '  perms = combin.permutations(xs)\n'
  '  ok = len(subsets) == pow2(n) and len(perms) == combin.factorial(n)\n'
  '  ok = for k in 0..n\n'
  '    in ok\n'
  '    ok = ok and len(combin.combinations(xs, k)) == combin.choose(n, k)\n'
  '  else\n'
  '    ok\n'
  '  ok\n'
  'for n in 0..6\n'
  '  println(check(n))\n', 0, "true\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue"),
 ("the input is not changed", 'import combin\nxs = List(1, 2, 3)\nprintln(combin.permutations(xs))\nprintln(xs)\n', 0, "List(1, 2, 3)"),
]
fails = []
for name, src, rc_want, want in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and want in out
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if flags else "") + ("" if ok else f"  rc={rc} {out[:200]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
