"""A size parameter of a generic function needs a size the compiler knows. An argument whose array size is bound to a
call the compiler cannot run is refused and the message names that call; a pure call, a literal, or a size that is a
parameter of the enclosing function is accepted.
Run: python3 tests/run_runtime_size_arg.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOW = "fn show(n Int) Int\n  println(n)\n  n\n\n"
FIB = "fn fib(n Int) Int\n  if n < 2 then n else fib(n - 1) + fib(n - 2)\n\n"
SIZE_OF = "fn size_of[N](a Array[Int][N]) Int\n  N\n\n"
CASES = [
 ("an impure call cannot size a generic size parameter", SHOW + SIZE_OF + "fn main2() Int\n  N = show(3)\n  a Array[Int][N] = fill(0)\n  size_of(a)\n\nprintln(main2())\n", 2, "the compiler cannot run that call"),
 ("a pure call can", FIB + SIZE_OF + "fn main2() Int\n  N = fib(3)\n  a Array[Int][N] = fill(0)\n  size_of(a)\n\nprintln(main2())\n", 0, "2"),
 ("a literal can", SIZE_OF + "fn main2() Int\n  a Array[Int][4] = fill(0)\n  size_of(a)\n\nprintln(main2())\n", 0, "4"),
 ("a size that is a parameter of the enclosing function is left alone", SIZE_OF + "fn main2(n Int) Int\n  a Array[Int][n] = fill(0)\n  size_of(a)\n\nprintln(main2(3))\n", 0, "3"),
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
