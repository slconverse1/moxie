"""`Instant` is not a Moxie type (a moment is a Duration), so a program that writes it is an unknown type. A Cancel token shows as
`Cancel()` and meets Show. Run: python3 tests/run_instant_cancel.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = [
 ("an Instant annotation is an unknown type", "v Instant = now()\nprintln(v)\n", 2, "unknown type `Instant`"),
 ("an Instant parameter is an unknown type", "fn f(x Instant) Int\n  1\n\nprintln(f(now()))\n", 2, "unknown type `Instant`"),
 ("a Duration still takes now()", "fn f(x Duration) Int\n  1\n\nprintln(f(now()))\n", 0, "1"),
 ("a Cancel prints as Cancel()", "c = Cancel()\nprintln(c)\nprintln(show(c))\n", 0, "Cancel()\nCancel()"),
 ("a Cancel meets the prelude Show bound", "fn needs[T Show](x T) String\n  show(x)\n\nprintln(needs(Cancel()))\n", 0, "Cancel()"),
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
