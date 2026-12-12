"""Return types from an argument's type: a GADT mode `Mode[R]` picks the result of a generic function, and a bare case name
used as a value has the type it states, so a wrong annotation is an error.  Run: python3 tests/run_gadtmode.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
MODE = ('enum Mode[R]\n  Wrap Mode[Int]\n  Checked Mode[Result[Int, Error]]\n\n'
        'fn add[R](a Int, b Int, overflow Mode[R]) R\n  when overflow\n    Wrap -> a + b\n    Checked -> Ok(a + b)\n')
CASES = [
 ("a Wrap call is an Int", MODE + 'println(add(2, 3, Wrap))\n', "5", True),
 ("a Checked call is a Result", MODE + 'println(add(2, 3, Checked))\n', "Ok(5)", True),
 ("a mode passed through a generic function", MODE + 'fn twice[R](a Int, m Mode[R]) R\n  add(a, a, m)\nprintln(twice(4, Checked))\n', "Ok(8)", True),
 ("a Checked result annotated as Int is an error", MODE + 'y Int = add(2, 3, Checked)\n', "mismatched types", False),
 ("int_add wraps at the Int limit", 'println(int_add(Int.MAX, 1, overflow: Overflow.Wrap))\n', "-9223372036854775808", True),
 ("int_add saturates at the Int limit", 'println(int_add(Int.MAX, 1, overflow: Overflow.Saturate))\n', "9223372036854775807", True),
 ("int_add checked gives an Err at the limit", 'println(int_add(Int.MAX, 1, overflow: Overflow.Checked))\n', "code: 6", True),
 ("int_mul checked on small numbers gives Ok", 'println(int_mul(3, 4, overflow: Overflow.Checked))\n', "Ok(12)", True),
 ("a checked int_add annotated as Int is an error", 'y Int = int_add(2, 3, overflow: Overflow.Checked)\n', "mismatched types", False),
 ("a plain enum case annotated as Int is an error", 'enum Color\n  Red\n  Green\nx Int = Red\n', "mismatched types", False),
]
fails = []
for name, src, word, want_ok in CASES:
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], cwd=ROOT, capture_output=True, text=True)
    o = r.stdout + r.stderr
    good = (r.returncode == 0 and word in o) if want_ok else (r.returncode != 0 and word in o)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
    if not good: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
