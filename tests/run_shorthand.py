"""Field shorthand (`Point(x:, y:)`, `Point(p*, y:)`, `x:` alone on a free-style line) and the keyword error.  Run: python3 tests/run_shorthand.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", f.name], cwd=ROOT, capture_output=True, timeout=60)
        rc, out = r.returncode, r.stdout.decode() + r.stderr.decode()
    except subprocess.TimeoutExpired:
        rc, out = -9, "TIMEOUT"
    os.unlink(f.name)
    return rc, out

fails = []
def chk(name, src, rc_want, *wants):
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and all(w in out for w in wants)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
        if not ok: fails.append(label)

P = 'tuple Point deriving show\n  x Int\n  y Int\nx = 1\ny = 2\n'
chk("shorthand builds a value from locals", P + 'p = Point(x:, y:)\nprintln(p)\n', 0, "Point(x: 1, y: 2)")
chk("shorthand in an update", P + 'p = Point(x:, y:)\nq = Point(p*, y:)\nprintln(q)\n', 0, "Point(x: 1, y: 2)")
chk("shorthand on its own free-style line", P + 'z = Point\n  x:\n  y: 5\nprintln(z)\n', 0, "Point(x: 1, y: 5)")
chk("shorthand with an undefined name is an error", 'tuple Point deriving show\n  x Int\n  y Int\np = Point(x:, y: 2)\n', 2, "undefined name `x`")
chk("a keyword as a name says it is a keyword", 'move = 3\nprintln(move)\n', 2, "`move` is a keyword, so it cannot name a value")
chk("a loop keyword as a pattern says it is a keyword", 'when 3\n  for -> println(1)\n  _ -> println(2)\n', 2, "`for` is a keyword")
chk("a keyword as a parameter name says it is a keyword", 'fn f(move Int) Int\n  1\nprintln(f(1))\n', 2, "`move` is a keyword")
chk("a modifier before a name still works", 'fn g(ref n Int) Int\n  n\nx = 4\nprintln(g(ref x))\n', 0, "4")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
