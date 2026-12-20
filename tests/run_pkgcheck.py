"""Imported packages are type-checked before the program runs, as `moxie check` checks them: a type error in a package's body
is reported at the import line (exit 2, nothing printed), and a package's own calls that need a pack copy (`swap` with an
empty pack) work when the package runs. Run: python3 tests/run_pkgcheck.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

CASES = [
    ("a type error in an imported package is reported before anything runs",
     "export fn bad() Int\n  x Int = \"text\"\n  x\n",
     "import lib\nprintln(\"start\")\nprintln(lib.bad())\n", 2, [], ["package 'lib'", "mismatched types"]),
    ("swap inside an imported package runs with its empty pack",
     "cell = Atom(0)\n\nexport fn bump() Unit\n  store = fn(_ Int) Int\n    7\n  swap(cell, store)\n  ()\n\n"
     "export fn read() Int\n  @cell\n",
     "import lib\nlib.bump()\nprintln(lib.read())\n", 0, ["7"], []),
    ("swap of a parameter atom inside an imported package",
     "export fn bump(c Atom[Int]) Unit\n  store = fn(_ Int) Int\n    7\n  swap(c, store)\n  ()\n",
     "import lib\nc = Atom(0)\nlib.bump(c)\nprintln(@c)\n", 0, ["7"], []),
]

for name, lib, main, rc_want, outs, errs in CASES:
    d = tempfile.mkdtemp(prefix="mxpkgcheck")
    open(os.path.join(d, "lib.mxi"), "w").write(lib)
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(main)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    out = r.stdout + r.stderr
    ok = r.returncode == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    if rc_want == 2 and "start" in r.stdout:
        ok = False                                   # nothing runs when the package does not check
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[-300:]!r}"))
    if not ok:
        fails.append(name)

print("all package-check tests passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
