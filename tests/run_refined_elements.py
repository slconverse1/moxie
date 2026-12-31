"""A value put into a `List[Alias]` is checked against the alias: a constant that can never meet it is a compile error, and
any other value is checked when the program runs (debug builds; `--release` removes the check). Covers the constructor,
`xs(i) = v`, `set(xs, i, v)`, `xs + List(v)`, a rebinding, and a list parameter. A list of another type is left alone.
Run: python3 tests/run_refined_elements.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = "type Pos = Int where self > 0\n\nfn id(n Int) Int\n  n\n\n"
CASES = [
 ("the constructor refuses a constant that can never meet the alias", H + "fn main2() Int\n  xs List[Pos] = List(-1)\n  1\n\nprintln(main2())\n", [], 2, "can never satisfy it"),
 ("index assignment refuses a constant", H + "fn main2() Int\n  xs List[Pos] = List(1)\n  xs(0) = -2\n  1\n\nprintln(main2())\n", [], 2, "can never satisfy it"),
 ("set refuses a constant", H + "fn main2() Int\n  xs List[Pos] = List(1)\n  set(xs, 0, -2)\n  1\n\nprintln(main2())\n", [], 2, "can never satisfy it"),
 ("plus refuses a constant in a list literal", H + "fn main2() Int\n  xs List[Pos] = List(1)\n  ys = xs + List(-3)\n  1\n\nprintln(main2())\n", [], 2, "can never satisfy it"),
 ("set aborts on a run-time value that breaks the alias", H + "fn main2(k Int) Int\n  xs List[Pos] = List(1)\n  set(xs, 0, id(k))\n  1\n\nprintln(main2(-2))\n", [], 1, "must satisfy `self > 0`"),
 ("a list parameter's element is checked when put in", H + "fn put(xs List[Pos], k Int) Int\n  xs(0) = id(k)\n  1\n\nfn main2() Int\n  put(List(1), -7)\n\nprintln(main2())\n", [], 1, "must satisfy `self > 0`"),
 ("plus checks a run-time value in a list literal", H + "fn main2(k Int) Int\n  xs List[Pos] = List(1)\n  ys = xs + List(id(k))\n  1\n\nprintln(main2(-5))\n", [], 1, "must satisfy `self > 0`"),
 ("a rebinding is checked", H + "fn main2(k Int) Int\n  xs List[Pos] = List(1)\n  xs = List(id(k))\n  1\n\nprintln(main2(-5))\n", [], 1, "must satisfy `self > 0`"),
 ("--release removes the run-time check", H + "fn main2(k Int) Int\n  xs List[Pos] = List(1)\n  set(xs, 0, id(k))\n  1\n\nprintln(main2(-2))\n", ["--release"], 0, "1"),
 ("valid values pass", H + "fn main2(k Int) Int\n  xs List[Pos] = List(1)\n  set(xs, 0, id(k))\n  xs(0) = 2\n  1\n\nprintln(main2(3))\n", [], 0, "1"),
 ("a list of another type is left alone", H + "fn main2() Int\n  ys List[Int] = List(1)\n  ys(0) = -4\n  1\n\nprintln(main2())\n", [], 0, "1"),
]
fails = []
for name, src, flags, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie"] + flags + ["run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
