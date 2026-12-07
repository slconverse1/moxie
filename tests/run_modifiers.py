"""Modifiers that contradict each other are errors: `pure` with `impure`.  Run: python3 tests/run_modifiers.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/.."
CASES = [
 ("pure with impure is an error", "pure impure fn f(x Int) Int\n  x\nprintln(f(1))\n", "`pure` and `impure`"),
 ("pure with prints is an error", "pure prints fn f(x Int) Int\n  println(\"x\")\n  x\nprintln(f(1))\n", "can't also be declared prints"),
 ("a repeated modifier is an error", "pure pure fn f(x Int) Int\n  x\nprintln(f(1))\n", "`pure` twice"),
 ("export with internal is an error", "export internal fn f(x Int) Int\n  x\nprintln(f(1))\n", "`export` and `internal`"),
 ("impl member modifiers in any order", "interface I\n  static fn f() Int\nimpl I for Int\n  export override static fn f() Int\n    1\nprintln(\"ok\")\n", None),
 ("impure alone is fine", "impure fn f(x Int) Int\n  println(\"x\")\n  x\nprintln(f(1))\n", None),
 ("pure alone is fine", "pure fn f(x Int) Int\n  x\nprintln(f(1))\n", None),
]
fails = []
for name, src, word in CASES:
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "main.mxi")
        open(p, "w").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", p], cwd=ROOT, capture_output=True, text=True)
    o = (r.stdout + r.stderr).strip()
    ok = (r.returncode != 0 and word in o) if word else r.returncode == 0
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o[:240]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
