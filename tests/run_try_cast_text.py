"""try_cast and cast on text: a text that is not a number is an Err (or an abort for cast), never an internal error.  Run: python3 tests/run_try_cast_text.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
CASES = [
 ("try_cast[Int] of a non-number is an Err", 'println(try_cast[Int]("x").is_err())\n', 0, "true"),
 ("try_cast[Int] of a number is Ok", 'println(try_cast[Int]("3").unwrap())\n', 0, "3"),
 ("try_cast[Int] of a float text is an Err", 'println(try_cast[Int]("2.5").is_err())\n', 0, "true"),
 ("try_cast[Double] of a non-number is an Err", 'println(try_cast[Double]("zz").is_err())\n', 0, "true"),
 ("try_cast[Double] of a number is Ok", 'println(try_cast[Double]("2.5").unwrap())\n', 0, "2.5"),
 ("cast[Int] of a number text works", 'println(cast[Int]("42"))\n', 0, "42"),
 ("cast[Int] of a non-number aborts with a message", 'println(cast[Int]("x"))\n', 1, "is not a whole number"),
]
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == (rc_want == 0)) and word in o and "ValueError" not in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
