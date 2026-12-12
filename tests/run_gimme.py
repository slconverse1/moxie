"""`name@label` and `name@` (labels read down, globals), and the `@N` rejection.  Run: python3 tests/run_gimme.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("a loop starts its copy with in and hands the sum back", 'fn sumOf(xs List[Int]) Int\n  total = 0\n  r = for s in xs\n    in total\n    total += s\n  else\n    total\n  r\nprintln(sumOf(List(70, 85, 90)))\n', 0, "245"),
 ("reduce carries the state with no outer write", 'total = List(70, 85, 90) |> reduce(0, (acc, s) -> acc + s)\nprintln(total)\n', 0, "245"),
 ("a plain += on an outer name in a loop is an error", 'total = 0\nfor s in List(1, 2, 3)\n  total += s\nprintln(total)\n', 2, "needs a `total` to start from"),
 ("@N is rejected in an assignment", 'n = 1\nif true\n  n = 2\n  n@1 = 10\nprintln("$n")\n', 2, "a layer number is not allowed"),
 ("@N is rejected in a read", 'n = 1\nif true\n  n = 2\n  println(n@1)\n', 2, "a layer number is not allowed"),
 ("@N is rejected in an in line", 'n = 1\nif true\n  in n@1\n  n += 1\n', 2, "a layer number is not allowed"),
 ("a label read in an expression", 'f: fn g() Int\n  n = 7\n  if true\n    n@f + n\n  else\n    0\nprintln(g())\n', 0, "14"),
 ("a label reads past two blocks", 'n = 9\nf: fn g() Int\n  n = 1\n  if true\n    n = 2\n    println("${n} ${n@f} ${n@}")\n  n\nprintln(g())\n', 0, "2 1 9\n1"),
 ("a label read of a tuple field", 'tuple P deriving show\n  a Int\nf: fn g() Int\n  p = P(a: 4)\n  if true\n    p = P(a: 9)\n    println(p@f.a + p.a)\n  0\nprintln(g())\n', 0, "13"),
 ("a function accumulates its own total through in and else", 'fn tally(scores List[Int]) Int\n  total = 0\n  r = for s in scores\n    in total\n    doubled = s * 2\n    total += doubled\n  else\n    total\n  r\nprintln(tally(List(1, 2, 3)))\n', 0, "12"),
 ("a label write to a module-level name is an error", 'rate = 3\nfn bump() Int\n  rate@ = 4\n  rate\nprintln(bump())\n', 2, "expected a pattern"),
 ("a closure reads an enclosing name", 'fn f() Int\n  x = 1\n  g = () -> x\n  g()\nprintln(f())\n', 0, "1"),
 ("a function reads a module-level name without @", 'rate = 3\nfn price(n Int) Int\n  n * rate\nprintln(price(5))\n', 0, "15"),
 ("a label write is an error", 'fn f() Int\n  total = 0\n  serve: for x in List(1, 2, 3)\n    total@serve += x\n  total\nprintln(f())\n', 2, "labels are read-only"),
 ("a label reads the loop body's own local", 'fn f() Int\n  total = 100\n  outer: for i in List(1, 2)\n    total = 5\n    for j in List(1, 2)\n      println("${total} ${total@outer}")\n  total\nprintln(f())\n', 0, "5 5\n5 5\n5 5\n5 5\n100"),
 ("a labelled while-style loop with in and else", 'fn f() Int\n  count = 0\n  r = w: for count < 3\n    in count\n    count += 1\n  else\n    count\n  r\nprintln(f())\n', 0, "3"),
 ("an unknown label is an error", 'total = 0\nfor x in List(1)\n  y = total@nope\nprintln(total)\n', 2, "no enclosing scope is labeled"),
 ("a label read with nothing outside it", 'serve: for x in List(1)\n  y = z@serve\n', 2, "no"),
 ("an as-pattern is not a label", 'tuple P deriving show\n  a Int\n  b Int\nq = P(a: 1, b: 2)\nr@P(a, b) = q\nprintln("${r} ${a}")\n', 0, "P(a: 1, b: 2) 1"),
]
fails = []
for name, src, rc_want, word in CASES:
    for gc in (False, True):
        with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
            f.write(src)
        cmd = [sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["check" if rc_want == 2 else "run", f.name]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        os.unlink(f.name)
        o = r.stdout + r.stderr
        ok = (r.returncode == rc_want or (rc_want == 2 and r.returncode != 0)) and word in o
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
        if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
