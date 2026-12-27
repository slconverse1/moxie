"""An inline fiber's parameters take their types from what it is given: the arguments of `go fn (args)(params)`,
or the outer names of the short form `go fn (tx)`. A wrong type is a compile-time error.
Run: python3 tests/run_inline_fiber_types.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
CASES = [
 ("the short form hands over a channel", 'rx, tx = Chan[Int][1]()\n\\go fn (tx)\n  \\write(tx, 5)\nprintln(read(rx))\n', 0, "Ok(5)"),
 ("the full form takes a channel as an argument", 'rx, tx = Chan[Int][1]()\n\\go fn (tx)(c)\n  \\write(c, 6)\nprintln(read(rx))\n', 0, "Ok(6)"),
 ("a parameter of an argument's type is checked", 'rx, tx = Chan[Int][1]()\n\\go fn (5)(t)\n  println(t + "x")\nprintln(read(rx))\n', 2, "cannot apply `+` to `Int` and `String`"),
 ("a channel parameter given an Int is refused", 'rx, tx = Chan[Int][1]()\n\\go fn (5)(t)\n  \\write(t, 6)\nprintln(read(rx))\n', 2, "`write` can't take (Int, Int)"),
]
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=60)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
