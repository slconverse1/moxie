"""User-defined type-level recursion: a self-cycle is reported at once, a growing one stops on fuel, a plain alias that refers to
itself is an error, a union may refer to itself, and a repeated call gives the same answer.  Run: python3 tests/run_typerec.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
LENGTH = 'type Length[T] = when T\n  () -> 0\n  (H, Rest*) -> 1 + Length[Rest]\n'
CASES = [
 ("a recursion that ends still works", LENGTH + 'x Array[Int][Length[(Int, Int, Int)]] = Array(1, 2, 3)\nprintln(len(x))\n', 0, "3"),
 ("a direct self-cycle is reported at once", 'type Loop[T] = when T\n  () -> Int\n  (H, Rest*) -> Loop[T]\nx Loop[(Int, Int)] = 1\nprintln(x)\n', 2, "applied to the same types inside its own arm"),
 ("a growing recursion stops on fuel", 'type Grow[T] = when T\n  () -> Int\n  (H, Rest*) -> Grow[(H, H, Rest*)]\nx Grow[(Int,)] = 1\nprintln(x)\n', 2, "did not finish in"),
 ("a plain alias that refers to itself is an error", 'type Bad[T] = Bad[(T, T)]\nx Bad[Int] = 1\nprintln(x)\n', 2, "refers to itself, and nothing ends that"),
 ("a union may refer to itself through its members", 'tuple Lit deriving show\n  value Int\ntuple Add[E] deriving show\n  left E\n  right E\nunion type Arith = Lit | Add[Arith]\nprintln(Add(left: Lit(value: 1), right: Lit(value: 2)))\n', 0, "Add(left: Lit(value: 1), right: Lit(value: 2))"),
 ("a memo type function reuses its results", "memo type Fan[T] = when T\n  () -> 0\n  (H, Rest*) -> 1 + Fan[Rest] + Fan[Rest]\n\nfn f(v Array[Int][Fan[(Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int)]]) Int = 1\nprintln(1)\n", 0, "1"),
 ("without memo the same doubling runs out of fuel", "type Fan[T] = when T\n  () -> 0\n  (H, Rest*) -> 1 + Fan[Rest] + Fan[Rest]\n\nfn f(v Array[Int][Fan[(Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int)]]) Int = 1\nprintln(1)\n", 2, "did not finish in"),
 ("memo on a type that does not call itself is an error", "memo type Pair[T] = (T, T)\nprintln(1)\n", 2, "`memo` is for a recursive `when` type function"),
 ("an accumulator-style type function reaches its answer", "type Count[N, Acc] = when N\n  0 -> Acc\n  _ -> Count[N - 1, Acc + 1]\nfn f(v Array[Int][Count[200, 0]]) Int = 1\nprintln(1)\n", 0, "1"),
 ("a type used as an array size is an error", "type Sz[N] = Array[Int][N]\nx Sz[Int] = Array(1, 2)\nprintln(len(x))\n", 2, "`Int` is a type, not a size"),
 ("a value used as an array size is an error", "type Sz[N] = Array[Int][N]\nk Int = 2\nx Sz[k] = Array(1, 2)\nprintln(len(x))\n", 2, "`k` is a value, not a size"),
 ("a type declared twice is an error", "type Sz[N] = Array[Int][2]\ntype Sz[N] = Array[Int][3]\nprintln(1)\n", 2, "is declared twice"),
 ("a type parameter no call can fix is an error", "fn h[N]() Int = 1\nprintln(h())\n", 2, "cannot work out `N` from this call"),
 ("the same parameter written at the call works", "fn h[N]() Int = 1\nprintln(h[3]())\n", 0, "1"),
 ("memo before a function is a syntax error", "memo fn f(x Int) Int\n  x\nprintln(f(1))\n", 2, "`memo` goes before `type`"),
 ("a repeated call inside one type gives the same answer", LENGTH + 'x Array[Int][Length[(Int, Int)]] = Array(1, 2)\ny Array[Int][Length[(Int, Int)]] = Array(3, 4)\nprintln(len(x) + len(y))\n', 0, "4"),
]
fails = []
for name, src, rc_want, word in CASES:
    for gc in (False, True):
        p = os.path.join(D, "t.mxi")
        open(p, "w").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["check" if rc_want == 2 else "run", p],
                           cwd=ROOT, capture_output=True, text=True, timeout=120)
        o = r.stdout + r.stderr
        if rc_want == 2:
            good = r.returncode != 0 and word in o
        else:
            good = r.returncode == 0 and word in o
        print(("ok    " if good else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
        if not good:
            fails.append(name)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
