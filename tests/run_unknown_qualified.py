"""A qualified type name the checker cannot resolve (no package, type, interface or parameter of that name) is an unknown type,
as a plain name is. Run: python3 tests/run_unknown_qualified.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("an unknown qualified parameter type is an error", "fn f(x nosuch.Thing) Int\n  1\n\nprintln(1)\n", 2, "unknown type `nosuch.Thing`"),
 ("an unknown qualified union member is an error", "fn f(x Int | nosuch.Thing) Int\n  1\n\nprintln(1)\n", 2, "unknown type `nosuch.Thing`"),
 ("an imported interface as a parameter type is accepted", "import io\nfn f(x io.Reader) Int\n  1\n\nprintln(1)\n", 0, "1"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
