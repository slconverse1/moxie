"""The `fp.combinators` package: I, K, S, B, C, on and the fixpoint fix, in both dialects.  Run: python3 tests/run_fpcombinators.py"""
import os, re, subprocess, sys, tempfile
from modeproj import make, drop, cli_flags
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NAMES = ["I", "K", "S", "B", "C", "on", "fix"]

def run(src, flags=()):
    if src.startswith(HEAD):                 # import only the names this snippet uses: an unused import is an error
        body = src[len(HEAD):]
        used = [n for n in NAMES if re.search(r"\b%s\b" % n, body)]
        src = (f"import names ({', '.join(used)}) from fp.combinators\n" if used else "") + body
    f = make(src, "--gc" in flags)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *cli_flags(flags), f], cwd=ROOT, capture_output=True, timeout=120)
    drop(f)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = "import names (I, K, S, B, C, on, fix) from fp.combinators\n"
CASES = [
 ("I gives its argument back", HEAD + "println(I(5))\n", 0, "5"),
 ("K ignores its second argument", HEAD + 'println(K(7)("x"))\n', 0, "7"),
 ("S shares its argument between two functions", HEAD + "println(S((a) -> (b) -> a + b)((x) -> x * 2)(10))\n", 0, "30"),
 ("B composes two functions", HEAD + "println(B((n) -> n + 1)((x) -> x * 3)(4))\n", 0, "13"),
 ("C swaps the arguments of a curried function", HEAD + "println(C((a) -> (b) -> a - b)(1)(10))\n", 0, "9"),
 ("on compares by a key", HEAD + 'println(on((a, b) -> a + b, (s) -> s.len())("abc", "de"))\n', 0, "5"),
 ("fix makes a recursive function without a name", HEAD + "fact = fix((self) -> (n) -> if n <= 1 then 1 else n * self(n - 1))\nprintln(fact(5))\n", 0, "120"),
]
fails = []
for name, src, rc_want, want in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and want in out
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if flags else "") + ("" if ok else f"  rc={rc} {out[:200]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
