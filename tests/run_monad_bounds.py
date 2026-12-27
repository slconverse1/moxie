"""A type-constructor bound (`F[_] Monad`) is checked: a type with no Monad impl is an error, one with `impl Monad[Box]` (or an embedding) passes.  Run: python3 tests/run_monad_bounds.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOX = "tuple Box[A](v A)\n"
IMPL = ("impl Monad[Box]\n  static fn pure[A](x A) Box[A] = Box(x)\n  fn flat_map[B](self, f (A) -> Box[B]) Box[B] = f(self.v)\n")
BIND = "fn bind_it[F[_] Monad, A, B](m F[A], f (A) -> F[B]) F[B] = m.flat_map(f)\n"
CALL = "b = bind_it(Box(1), (x) -> Box(x + 1))\nprintln(b.v)\n"
CASES = [
 ("a type with no Monad impl is an error", BOX + BIND + CALL, 1, "doesn't implement `Monad`, which `bind_it` requires of `F`"),
 ("a type with impl Monad[Box] runs", BOX + IMPL + BIND + CALL, 0, "2"),
 ("a partly applied constructor takes its hole where its impl writes _", "tuple Pair[A, B](a A, b B)\nimpl Monad[Pair[_, String]]\n  static fn pure[A](x A) Pair[A, String] = Pair(x, \"\")\n  fn flat_map[B](self, f (A) -> Pair[B, String]) Pair[B, String] = f(self.a)\nfn bind_it[F[_] Monad, A, B](m F[A], f (A) -> F[B]) F[B] = m.flat_map(f)\nq = bind_it(Pair(1, \"x\"), (x) -> Pair(x + 1, \"y\"))\nprintln(q.a)\n", 0, "2"),
 ("a whole type given to `M Monad` is an error", BOX + IMPL + "fn bind_twice[M Monad](m M) M = m\nb = bind_twice(Box(1))\nprintln(b.v)\n", 1, "doesn't implement `Monad`, which `bind_twice` requires of `M`"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == (rc_want == 0)) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
