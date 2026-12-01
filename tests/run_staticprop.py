"""Static properties in interfaces, shapes and impls: `static property max Int`, given by `impl ... static property max Int = 10`,
read as `Names.max` or through a bounded parameter `B.max`.  Run: python3 tests/run_staticprop.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def run(src, cmd="run"):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", cmd, f.name], cwd=ROOT, capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr
IFACE = ("interface Bounded\n  static property max Int\ntuple Names(s String)\nimpl Bounded for Names\n  override static property max Int = 10\ntuple Dots(n Int)\nimpl Bounded for Dots\n  override static property max Int = 3\n")
CASES = [
 ("concrete read", IFACE + "println(Names.max)\n", 0, "10\n"),
 ("bounded read picks each type's value", IFACE + "fn cap[B Bounded](x Int) Int\n  if x > B.max\n    B.max\n  else\n    x\nprintln(cap[Names](20))\nprintln(cap[Dots](2))\n", 0, "10\n2\n"),
 ("shape gives the static property", "shape Bounded\n  static property max Int\ntuple Names(s String)\n  static property max Int = 10\n"
  "fn cap[B Bounded](x Int) Int\n  if x > B.max\n    B.max\n  else\n    x\nprintln(cap[Names](20))\n", 0, "10\n"),
 ("missing static property is an error", "interface Bounded\n  static property max Int\ntuple Names(s String)\nimpl Bounded for Names\n  fn other() Int\n    1\nprintln(1)\n", 2, "missing the static property `max`"),
 ("wrong type is an error", "interface Bounded\n  static property max Int\ntuple Names(s String)\nimpl Bounded for Names\n  override static property max String = \"x\"\nprintln(1)\n", 2, "`max` in `impl Bounded for Names` returns `String`"),
]
fails = []
for name, src, rc_want, want in CASES:
    rc, out = run(src, "run" if rc_want == 0 else "check")
    good = (rc == 0) == (rc_want == 0) and (out == want if rc_want == 0 else want in out)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={rc} {out.strip()[:200]!r}"))
    if not good:
        fails.append(name)
sys.exit(1 if fails else 0)
