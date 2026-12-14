"""`forward name Type` at the top level: functions and lazy bindings may read the name before its definition; an eager
top-level read, or an eager call of a function that reads it, is a compile error; a forward with no definition is an error.
Run: python3 tests/run_forward.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
D = tempfile.mkdtemp(prefix="mxfwd")


def run(src, *flags):
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr


CASES = [
    ("a function reads a forward name", "forward b Int\nfn f() Int\n  b + 1\nb = 2\nprintln(f())\n", 0, ["3"], []),
    ("a lazy binding reads a forward name", "forward b Int\nlazy a = b + 1\nb = 2\nprintln(a)\n", 0, ["3"], []),
    ("an eager read is refused", "forward b Int\na = b + 1\nb = 2\nprintln(a)\n", 2, [], ["read before its definition"]),
    ("an eager call that reads the name is refused", "forward b Int\nfn f() Int\n  b + 1\na = f()\nb = 2\nprintln(a)\n", 2, [], ["reads the forward name `b` before its definition"]),
    ("a forward with no definition is refused", "forward b Int\nprintln(1)\n", 2, [], ["is never defined"]),
    ("a forward inside a function is refused", "fn f() Int\n  forward b Int\n  b = 1\n  b\nprintln(f())\n", 2, [], ["belongs at the top level"]),
    ("a forward read after its definition works", "forward b Int\nb = 2\nprintln(b)\n", 0, ["2"], []),
]
for name, src, rc_want, outs, errs in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
        if not ok:
            fails.append(label)
print(f"{len(fails)} failed" if fails else "all forward checks passed")
sys.exit(1 if fails else 0)
