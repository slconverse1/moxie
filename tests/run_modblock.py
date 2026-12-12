"""A modifier on a line of its own, followed by an indented block, applies to each declaration in the block.
Run: python3 tests/run_modblock.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("static over property lines", "tuple ErrorCode\n  static\n    property NotFound Int = 9\n    property Denied Int = 10\nprintln(ErrorCode.NotFound)\nprintln(ErrorCode.Denied)\n", "9\n10"),
 ("export over fn lines in impl", "tuple P\n  x Int\nimpl P\n  export\n    fn double(self) Int\n      x * 2\n    fn triple(self) Int\n      x * 3\nprintln(P(x: 2).double())\nprintln(P(x: 2).triple())\n", "4\n6"),
 ("static over static fn is one copy", "tuple P\n  x Int\nimpl P\n  static\n    static fn unit() P\n      P(x: 1)\nprintln(P.unit().x)\n", "1"),
 ("mixing: export block, static fn member", "tuple P\n  x Int\nimpl P\n  export\n    static fn origin() P\n      P(x: 0)\n    fn sum(self) Int\n      x\nprintln(P.origin().x)\nprintln(P(x: 7).sum())\n", "0\n7"),
 ("mixing: static block, plain lazy property outside it", "tuple P\n  x Int\n  static\n    property Z Int = 5\n  lazy property w Int\n    get\n      x + 1\nprintln(P.Z)\nprintln(P(x: 4).w)\n", "5\n5"),
 ("a static block cannot hold a lazy property", "tuple P\n  x Int\n  static\n    lazy property w Int\n      get\n        1\n", None),
 ("several modifiers on the header", "tuple P\n  x Int\n  lazy\n    property w Int\n      get\n        x + 1\nimpl P\n  export static\n    fn origin() P\n      P(x: 0)\n  export\n    fn sum(self) Int\n      x\nprintln(P(x: 4).w)\nprintln(P.origin().x)\nprintln(P(x: 7).sum())\n", "5\n0\n7"),
 ("a block with no declaration is not a block", "lazy\n  println(1)\n", None),
]
def run(src, flags):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src); path = f.name
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", path], cwd=ROOT, capture_output=True, text=True, timeout=60)
        return r.returncode, (r.stdout + r.stderr).strip()
    finally:
        os.unlink(path)
bad = 0
for name, src, want in CASES:
    for flags in ([], ["--gc"]):
        rc, out = run(src, flags)
        tag = " (gc)" if flags else ""
        if want is None:
            ok = rc != 0 and ("syntax error" in out or "static property" in out)
        else:
            ok = rc == 0 and out.strip() == want
        print(("ok    " if ok else "FAIL  ") + name + tag + ("" if ok else f"  -> rc={rc} {out[:200]!r}"))
        bad += not ok
print("all passed" if not bad else f"{bad} failed")
sys.exit(1 if bad else 0)
