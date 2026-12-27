"""Union members that are built-in collections (List, Array, Dict, Set) are checked for a missing method and for a bound that a
program's own interface sets. Prelude interfaces such as Show are not checked for them. Run: python3 tests/run_union_members.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZED = "interface Sized\n  fn size(self) Int\n\nimpl Sized for Int\n  override fn size(self) Int\n    self\n\n"
CASES = [
 ("a List member has no such method", SIZED + "fn total(x Int | List[Int]) Int\n  x.size()\n\nprintln(total(3))\n", 2,
  "`x` may be a `List`, which has no method `size`"),
 ("a program's impl gives List the method", SIZED + "impl Sized for List[Int]\n  override fn size(self) Int\n    len(self)\n\n"
  "fn total(x Int | List[Int]) Int\n  x.size()\n\nprintln(total(3))\nprintln(total(List(1, 2)))\n", 0, "2"),
 ("a bound that a List member does not meet", SIZED + "fn needs[T Sized](x T) Int\n  x.size()\n\nfn pass(x Int | List[Int]) Int\n  needs(x)\n\nprintln(pass(3))\n",
  2, "`List`, a member of the union `Int | List[Int]`, doesn't implement `Sized`"),
 ("a scalar member meets a prelude bound by its kind", "fn needs[T Ordered](x T) Int\n  1\n\nfn pass(x Int | String) Int\n  needs(x)\n\nprintln(pass(3))\n", 0, "1"),
 ("a declared tuple member does not meet a prelude bound", "fn needs[T Ordered](x T) Int\n  1\n\ntuple A\n  x Int\n\nfn pass(x Int | A) Int\n  needs(x)\n\nprintln(pass(3))\n",
  2, "`A`, a member of the union `Int | A`, doesn't implement `Ordered`"),
 ("a List does not meet the Ordered bound", "fn needs[T Ordered](x T) Int\n  1\n\nprintln(needs(List(1)))\n", 2, "`List` doesn't implement `Ordered`"),
 ("a Dict member does not meet the Hashable bound", "fn needs[T Hashable](x T) Int\n  1\n\nfn pass(x Int | Dict[String, Int]) Int\n  needs(x)\n\nprintln(pass(3))\n",
  2, "`Dict`, a member of the union `Int | Dict[String, Int]`, doesn't implement `Hashable`"),
 ("a List of a tuple without show does not meet Show", "fn needs[T Show](x T) Int\n  1\n\ntuple P\n  x Int\n\nprintln(needs(List(P(1))))\n", 2, "`List` doesn't implement `Show`"),
 ("a List meets Show and Equatable", "fn needs[T Show](x T) Int\n  1\n\nfn needs2[T Equatable](x T) Int\n  1\n\nprintln(needs(List(1)) + needs2(List(1)))\n", 0, "2"),
 ("a union List member whose element lacks Show", "fn needs[T Show](x T) Int\n  1\n\ntuple P\n  x Int\n\nfn pass(x Int | List[P]) Int\n  needs(x)\n\nprintln(pass(3))\n",
  2, "`List`, a member of the union `Int | List[P]`, doesn't implement `Show`"),
 ("a union List member whose element derives show", "fn needs[T Show](x T) Int\n  1\n\ntuple P deriving show\n  x Int\n\nfn pass(x Int | List[P]) Int\n  needs(x)\n\nprintln(pass(3))\n", 0, "1"),
 ("a Ring member does not meet Ordered", "fn needs[T Ordered](x T) Int\n  1\n\nfn pass(x Int | Ring[Int]) Int\n  needs(x)\n\nprintln(pass(3))\n", 2, "`Ring`, a member of the union `Int | Ring[Int]`, doesn't implement `Ordered`"),
 ("an Option member whose element lacks Show", "fn needs[T Show](x T) Int\n  1\n\ntuple P\n  x Int\n\nfn pass(x Int | Option[P]) Int\n  needs(x)\n\nprintln(pass(3))\n", 2, "`Option`, a member of the union `Int | Option[P]`, doesn't implement `Show`"),
 ("an Option member of an integer meets Show", "fn needs[T Show](x T) Int\n  1\n\nfn pass(x Int | Option[Int]) Int\n  needs(x)\n\nprintln(pass(3))\n", 0, "1"),
 ("a Stream member does not meet Show", "fn needs[T Show](x T) Int\n  1\n\nfn pass(x Int | Stream[Int]) Int\n  needs(x)\n\nprintln(pass(3))\n", 2, "`Stream`, a member of the union `Int | Stream[Int]`, doesn't implement `Show`"),
 ("an Option does not meet Ordered directly", "fn needs[T Ordered](x T) Int\n  1\n\nprintln(needs(Some(1)))\n", 2, "`Option` doesn't implement `Ordered`"),
 ("a Ring member has no such method", "fn pass(x Int | Ring[Int]) Int\n  x.zzqq()\n\nprintln(pass(3))\n", 2, "none of them has a method `zzqq`"),
 ("an Option member has no such method", "fn pass(x Int | Option[Int]) Int\n  x.zzqq()\n\nprintln(pass(3))\n", 2, "none of them has a method `zzqq`"),
 ("a Duration member has no such method", "fn pass(x Int | Duration) Int\n  x.zzqq()\n\nprintln(pass(3))\n", 2, "none of them has a method `zzqq`"),
 ("a Keyword member has no such method", "fn pass(x Int | Keyword) Int\n  x.zzqq()\n\nprintln(pass(3))\n", 2, "none of them has a method `zzqq`"),
 ("a Unit member has no such method", "fn pass(x Int | Unit) Int\n  x.zzqq()\n\nprintln(pass(3))\n", 2, "none of them has a method `zzqq`"),
 ("a Duration member meets the prelude Show bound", "fn needs[T Show](x T) String\n  show(x)\n\nfn pass(x Int | Duration) String\n  needs(x)\n\nprintln(pass(3))\nprintln(pass(5s))\n", 0, "5s"),
 ("a Keyword member meets the prelude Equatable bound", "fn needs[T Equatable](x T) Bool\n  x == x\n\nfn pass(x Int | Keyword) Bool\n  needs(x)\n\nprintln(pass(3))\nprintln(pass(#a))\n", 0, "true"),
 ("a Duration member with a program impl meets its interface", "interface Sized\n  fn size(self) Int\n\nimpl Sized for Int\n  override fn size(self) Int\n    self\n\nimpl Sized for Duration\n  override fn size(self) Int\n    1\n\nfn needs[T Sized](x T) Int\n  x.size()\n\nfn pass(x Int | Duration) Int\n  needs(x)\n\nprintln(pass(3))\nprintln(pass(5s))\n", 0, "1"),
 ("a Secret member has no such method", "fn pass(x Int | Secret[String]) Int\n  x.zzqq()\n\nprintln(pass(3))\n", 2, "none of them has a method `zzqq`"),
 ("a method every member has runs on a Duration member", "fn pass(x Int | Duration) String\n  x.show()\n\nprintln(pass(3))\nprintln(pass(5s))\n", 0, "5s"),
 ("a Duration member does not meet Numeric", "fn needs[T Numeric](x T) Int\n  1\n\nfn pass(x Int | Duration) Int\n  needs(x)\n\nprintln(pass(3))\n", 2, "`Duration`, a member of the union `Int | Duration`, doesn't implement `Numeric`"),
 ("a Unit member does not meet Ordered", "fn needs[T Ordered](x T) Int\n  1\n\nfn pass(x Int | Unit) Int\n  needs(x)\n\nprintln(pass(3))\n", 2, "`Unit`, a member of the union `Int | Unit`, doesn't implement `Ordered`"),
 ("a Duration variable does not meet Numeric", "fn needs[T Numeric](x T) Int\n  1\n\nd Duration = 5s\nprintln(needs(d))\n", 2, "`Duration` doesn't implement `Numeric`"),
 ("a Unit variable does not meet Ordered", "fn needs[T Ordered](x T) Bool\n  x < x\n\nu Unit = ()\nprintln(needs(u))\n", 2, "`Unit` doesn't implement `Ordered`"),
 ("a Duration variable meets the prelude Show bound", "fn needs[T Show](x T) String\n  show(x)\n\nd Duration = 5s\nprintln(needs(d))\n", 0, "5s"),
 ("a Secret variable does not meet Equatable", "fn needs[T Equatable](x T) Bool\n  x == x\n\ns Secret[String] = secret(\"x\")\nprintln(needs(s))\n", 2, "`Secret` doesn't implement `Equatable`"),
 ("a Timer variable does not meet Hashable", "fn needs[T Hashable](x T) Int\n  1\n\nt Timer = Timer()\nprintln(needs(t))\n", 2, "`Timer` doesn't implement `Hashable`"),
 ("an Atom member does not meet Ordered", "fn needs[T Ordered](x T) Int\n  1\n\nfn pass(x Int | Atom[Int]) Int\n  needs(x)\n\nprintln(pass(3))\n", 2, "`Atom`, a member of the union `Int | Atom[Int]`, doesn't implement `Ordered`"),
 ("a Range variable meets the prelude Hashable bound", "fn needs[T Hashable](x T) Int\n  1\n\nr Range = 1..3\nprintln(needs(r))\n", 0, "1"),
 ("a List member meets the prelude Show bound", "fn pass(x Int | List[Int]) String\n  show(x)\n\nprintln(pass(3))\n", 0, "3"),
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
