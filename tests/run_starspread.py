"""Postfix `*` spreads: `values*` at a call, `pair*` in a tuple, `numbers Int*` variadic, `[R, Ps*]` packs.  Run: python3 tests/run_starspread.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
TOTAL = 'fn total(base Int, numbers Int*) Int\n  base + sum(numbers)\n'
CASES = [
 ("a postfix spread at a call", TOTAL + 'values = Array(10, 20, 30)\nprintln(total(1, values*))\n', 0, "61"),
 ("the prefix spread is removed", TOTAL + 'values = Array(10, 20, 30)\nprintln(total(1, ...values))\n', 2, "is not a spread or a rest any more"),
 ("a postfix spread in a tuple", 'pair = (2, 3)\nt = (1, pair*)\nprintln(t(2))\n', 0, "3"),
 ("a variadic parameter takes Int*", TOTAL + 'println(total(1, 2, 3))\n', 0, "6"),
 ("a pack parameter is named with Ps*", 'fn apply[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  f(rest)\n\nfn add3(a Int, b Int, c Int) Int\n  a + b + c\n\nprintln(apply(add3, 1, 2, 3))\n', 0, "6"),
 ("a variadic with several arguments", 'fn total2(base Int, numbers Int*) Int\n  base + sum(numbers)\n\nprintln(total2(1, 2, 3))\n', 0, "6"),
 ("a lone postfix spread in parentheses is a spread, not a section", 'xs = List(1, 2)\nprintln((xs*))\n', 2, "a spread in a tuple takes the fields of a tuple"),
 ("a postfix spread of a scalar is an error", TOTAL + 'n = 5\nprintln(total(1, n*))\n', 2, "has no items to pass"),
 ("type-level arms with a postfix rest", 'type Concat[A, B] = when A\n  () -> B\n  (H, T*) -> (H, Concat[T, B]*)\n\ntype Length[T] = when T\n  () -> 0\n  (H, Rest*) -> 1 + Length[Rest]\n\njoined Concat[(Int, String), (Bool,)] = (1, "a", true)\nsized Array[Int][Length[(Int, String)]] = Array(1, 2)\nprintln("${joined(1)} ${sized(1)}")\n', 0, "a 2"),
 ("a function type over a pack with a postfix rest", 'fn apply[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  f(rest)\n\nfn add3(a Int, b Int, c Int) Int\n  a + b + c\n\nprintln(apply(add3, 1, 2, 3))\n', 0, "6"),
 ("a binary star is still multiplication", 'a = 3\nprintln(a * 2)\nprintln((a) * (a))\n', 0, "6\n9"),
]
fails = []
for name, src, rc_want, word in CASES:
    for gc in (False, True):
        p = os.path.join(D, "t.mxi")
        open(p, "w").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["check" if rc_want == 2 else "run", p], cwd=ROOT, capture_output=True, text=True)
        o = r.stdout + r.stderr
        if rc_want == 2:
            good = r.returncode != 0 and word in o
        else:
            good = r.returncode == 0 and o.strip() == word
        print(("ok    " if good else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
        if not good: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
