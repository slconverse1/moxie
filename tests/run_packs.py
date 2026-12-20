"""Pack parameters (`...Ps` in a type list, `rest Ps*` as a parameter, forwarded by passing `rest` last).
Each case runs with GC off and with GC on. Run: python3 tests/run_packs.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
D = tempfile.mkdtemp(prefix="mxpack")

MUL3 = "fn mul3(x Int, a Int, b Int) Int\n  x * a + b\n"
APPLY = "fn apply[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  f(rest)\n"


def run(src, *flags):
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr


CASES = [
    ("several extras of one type", MUL3 + APPLY + "println(apply(mul3, 2, 1, 3))\n", 0, ["5"], []),
    ("mixed argument types", "fn tag(x Int, label String, k Int) Int\n  x + k * label.len()\n" + APPLY +
     "println(apply(tag, 3, \"abc\", 2))\n", 0, ["9"], []),
    ("an empty pack", "fn zero() Int\n  42\n" + APPLY + "println(apply(zero))\n", 0, ["42"], []),
    ("one extra argument", "fn inc(x Int) Int\n  x + 1\n" + APPLY + "println(apply(inc, 9))\n", 0, ["10"], []),
    ("a fixed argument before the pack", MUL3 + "fn logged[R, Ps*](name String, f (Ps*) -> R, rest Ps*) R\n"
     "  println(\"calling $name\")\n  f(rest)\nprintln(logged(\"mul3\", mul3, 2, 1, 3))\n", 0, ["calling mul3", "5"], []),
    ("a list written in the call", MUL3 + APPLY + "println(apply(mul3, List(2, 1, 3)*))\n", 0, ["5"], []),
    ("a list held in a name", MUL3 + APPLY + "xs = List(2, 1, 3)\nprintln(apply(mul3, xs*))\n", 0, ["5"], []),
    ("an array of known size", MUL3 + APPLY + "arr = Array(2, 1, 3)\nprintln(apply(mul3, arr*))\n", 0, ["5"], []),
    ("a wrong count is a compile error", MUL3 + APPLY + "println(apply(mul3, 2, 1))\n", 2, [],
     ["binds 2 pack arguments, but `(Int, Int, Int) -> Int` takes 3"]),
    ("a list literal with the wrong count is a compile error", MUL3 + APPLY + "println(apply(mul3, List(2, 1)*))\n", 2, [],
     ["binds 2 pack arguments"]),
    ("a wrong type is a compile error", MUL3 + APPLY + "println(apply(mul3, 2, \"x\", 3))\n", 2, [], ["mismatched types"]),
    ("a list held in a name is counted when the call runs", MUL3 + APPLY + "zs = List(2, 1)\nprintln(apply(mul3, zs*))\n",
     1, [], ["missing argument 'b'"]),
    ("the pack is forwarded more than once on a path", "fn twice[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  f(rest)\n  f(rest)\n"
     "println(1)\n", 2, [], ["forwarded more than once on one path"]),
    ("forwarding in both branches of an if is accepted", MUL3 + "fn choose[R, Ps*](c Bool, f (Ps*) -> R, rest Ps*) R\n"
     "  if c\n    f(rest)\n  else\n    f(rest)\nprintln(choose(true, mul3, 2, 1, 3))\n", 0, ["5"], []),
    ("a pack used without forwarding is refused", "fn pick[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  x = rest\n  f(rest)\n"
     + MUL3 + "println(pick(mul3, 2, 1, 3))\n", 2, [], ["may only be forwarded"]),
    ("a pack function passed as a value is refused", MUL3 + APPLY + "g = apply\nprintln(g(mul3, 1, 2, 3))\n", 2, [],
     ["can only be called, not passed as a value"]),
    ("a default before the pack is a syntax error", "fn bad[R, Ps*](n Int = 2, rest Ps*) Int\n  n\nprintln(1)\n", 2, [],
     ["a default may not come before a pack parameter"]),
    ("a function that takes the wrong count is refused", "fn one(x Int) Int\n  x + 1\n" + APPLY + "println(apply(one, 1, 2))\n",
     2, [], ["binds 2 pack arguments, but `(Int) -> Int` takes 1"]),
    ("a recursion that keeps growing the pack stops", "fn g[R, Ps*](n Int, rest Ps*) Int\n  g(n, 1, rest)\nprintln(g(0, 5))\n",
     2, [], ["expanded more than 64 times"]),
    ("a recursive call that splices the pack is checked", "fn grow[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  grow(f, 1, rest)\n"
     + MUL3 + "println(grow(mul3, 2, 1, 3))\n", 2, [], ["binds 4 pack arguments"]),
    ("a copy of a pack function that calls another", MUL3 + APPLY + "fn outer[R, Ps*](f (Ps*) -> R, rest Ps*) R\n  apply(f, rest)\n"
     + "println(outer(mul3, 2, 1, 3))\n", 0, ["5"], []),
    ("a pack bound by a function argument", MUL3 + "fn same[R, Ps*](f (Ps*) -> R) (Ps*) -> R\n  f\n"
     + "w = same(mul3)\nprintln(w(2, 1, 3))\nprintln(same(mul3)(2, 1, 3))\n", 0, ["5", "5"], []),
    ("a function that takes no arguments binds an empty pack", "fn same[R, Ps*](f (Ps*) -> R) (Ps*) -> R\n  f\n"
     "fn zero() Int\n  7\nprintln(same(zero)())\n", 0, ["7"], []),
    ("a bound pack refuses a call with the wrong count", "fn same[R, Ps*](f (Ps*) -> R) (Ps*) -> R\n  f\n"
     "fn one(a Int) Int\n  a\nw = same(one)\nprintln(w(2, 3))\n", 2, [], ["takes 1 argument, but 2 given"]),
    ("an anonymous fn forwards its own pack", "fn log_calls[Ps*, R](f (Ps*) -> R) (Ps*) -> R\n  inner = fn(args Ps*) R\n"
     "    println(\"Entering\")\n    result = f(args)\n    println(\"Exiting\")\n    result\n  inner\n"
     + MUL3 + "wrapped = log_calls(mul3)\nprintln(wrapped(2, 1, 3))\n", 0, ["Entering", "Exiting", "5"], []),
    ("an anonymous fn with an empty pack", "fn keep[R, Ps*](f (Ps*) -> R) (Ps*) -> R\n  inner = fn(args Ps*) R\n"
     "    f(args)\n  inner\nfn zero() Int\n  9\nprintln(keep(zero)())\n", 0, ["9"], []),
    ("a pack forwarded to a two-parameter function", "fn two(a Int, b Int) Int\n  a * 10 + b\nfn show[Ps*](rest Ps*) Int\n"
     "  two(rest)\nprintln(show(1, 2))\n", 0, ["12"], []),
]
for name, src, rc_want, outs, errs in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
        if not ok:
            fails.append(label)
print(f"{len(fails)} failed" if fails else "all pack checks passed")
sys.exit(1 if fails else 0)
