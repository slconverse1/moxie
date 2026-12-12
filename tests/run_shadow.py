"""Shadowing: a plain `=` in a deeper block is a silent shadow; `in` starts from the outer value; compound updates need a local.  Run: python3 tests/run_shadow.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def check(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.stdout.decode() + r.stderr.decode()

WARN = []
ERR = [
 ("+= in a loop", 'total = 0\nfor i in List(1, 2)\n  total += i\nprintln(total)\n', "needs a `total` to start from"),
 ("= reading itself in a loop", 'total = 0\nfor i in List(1, 2)\n  total = total + i\nprintln(total)\n', "needs a `total` to start from"),
 ("= reading itself in an if", 'n = 1\nif true\n  n = n + 1\nprintln(n)\n', "needs a `n` to start from"),
 ("a while counter used after the loop", 'fn f(c Int) Int\n  i = 0\n  for i < c\n    i += 1\n  i\n', "only for the loop's own condition"),
]
QUIET = [
 ("a while loop whose condition reads the counter", 'fn f(c Int) Int\n  i = 0\n  for i < c\n    i += 1\n  c\nprintln(f(3))\n'),
 ("a while counter given back by else", 'fn f(c Int) Int\n  i = 0\n  for i < c\n    i += 1\n  else\n    i\nprintln(f(3))\n'),
 ("rebinding in the same block", "x = 1\nx = x + 1\nprintln(x)\n"),
 ("in reaches the outer name", 'total = 0\nfor i in List(1, 2)\n  in total\n  total += i\nprintln(total)\n'),
 ("a plain = in an if is a silent shadow", 'j = 0\nif true\n  j = 9\nprintln(j)\n'),
 ("a plain = in a when arm is a silent shadow", 'i = 0\nwhen 1\n  1 -> i = 2\n  _ -> i = 5\nprintln(i)\n'),
 ("a plain = shadowing a parameter is silent", 'fn f(n Int) Int\n  if n > 0\n    n = 1\n  n\n'),
 ("a function local named like a global", 'n = 1\nfn f() Int\n  n = 2\n  n\nprintln(f() + n)\n'),
 ("a lambda local named like an outer name", 'n = 1\nf = (a) -> a + 1\nprintln(f(n))\n'),
 ("a parameter rebound at the top of its function", 'fn f(xs List[Int]) List[Int]\n  xs += 1\n  xs\nprintln(f(List(1)))\n'),
 ("a while loop whose else reads the carried name", 'fn count(n Int) Int\n  j = 0\n  for j < n\n    j = j + 1\n  else\n    j\nprintln(count(3))\n'),
 ("an underscore name", '_t = 0\nfor i in List(1)\n  _t = i\nprintln(1)\n'),
]
fails = []
for name, src in WARN:
    out = check(src)
    ok = "warning" in out and "hides the outer one" in out and "error" not in out
    print(("ok    " if ok else "FAIL  ") + "warns: " + name + ("" if ok else f"  {out.strip()[:160]!r}"))
    if not ok: fails.append(name)
for name, src, word in ERR:
    out = check(src)
    ok = "error" in out and word in out
    print(("ok    " if ok else "FAIL  ") + "error: " + name + ("" if ok else f"  {out.strip()[:200]!r}"))
    if not ok: fails.append(name)
for name, src in QUIET:
    out = check(src)
    ok = "hides the outer one" not in out
    print(("ok    " if ok else "FAIL  ") + "quiet: " + name + ("" if ok else f"  {out.strip()[:160]!r}"))
    if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
