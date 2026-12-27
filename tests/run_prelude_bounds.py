"""Bounds on constructor parameters (spec section 10 and 13): `F[_] Monad` is checked through an impl or an
embedding; a whole-type `M Monad` is refused; a `where` bound after a result type is refused, naming the brackets.
Run: python3 tests/run_prelude_bounds.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOX = ("tuple Box[T]\n  v T\n\nimpl Monad[Box]\n  fn fmap[A, B](self Box[A], f (A) -> B) Box[B]\n    Box(f(self.v))\n"
       "  static fn pure[A](a A) Box[A]\n    Box(a)\n  fn ap[A, B](self Box[(A) -> B], x Box[A]) Box[B]\n    Box(self.v(x.v))\n"
       "  fn flat_map[A, B](self Box[A], f (A) -> Box[B]) Box[B]\n    f(self.v)\n\n")
CASES = [
 ("constructor bound met by an impl", BOX + "fn twice[F[_] Monad](x F[Int]) F[Int]\n  x\n\nprintln(twice(Box(1)).v)\n", 0, "1"),
 ("constructor bound met by an embedding", "tuple Box[T]\n  v T\n\ninterface Chain[F[_]]\n  Monad[F]\n  fn noop(self F[Int]) Int\n\n"
   "impl Chain[Box]\n  fn fmap[A, B](self Box[A], f (A) -> B) Box[B]\n    Box(f(self.v))\n  static fn pure[A](a A) Box[A]\n    Box(a)\n"
   "  fn ap[A, B](self Box[(A) -> B], x Box[A]) Box[B]\n    Box(self.v(x.v))\n  fn flat_map[A, B](self Box[A], f (A) -> Box[B]) Box[B]\n    f(self.v)\n"
   "  fn noop(self Box[Int]) Int\n    7\n\nfn twice[F[_] Monad](x F[Int]) F[Int]\n  x\n\nprintln(twice(Box(1)).v)\n", 0, "1"),
 ("constructor bound with no impl", "tuple Pair[T]\n  v T\n\nfn twice[F[_] Monad](x F[Int]) F[Int]\n  x\n\nprintln(twice(Pair(1)).v)\n", 2, "doesn't implement `Monad`"),
 ("whole-type bound given a constructor application", BOX + "fn needs[M Monad](x M) M\n  x\n\nprintln(needs(Box(3)).v)\n", 2, "doesn't implement `Monad`"),
 ("bound after the result type, type parameter declared", "fn show_it[T](x T) T where T Show\n  x\n\nprintln(show_it(1))\n", 2, "a bound goes in the brackets"),
 ("size condition after the result type, type parameter declared", "fn pick[N](n Int) Int where N > 0\n  n\n\nprintln(pick(1))\n", 2, "goes in the brackets"),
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
