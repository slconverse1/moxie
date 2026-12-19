"""`lazy` fields of a tuple: the argument is a thunk, run on the first read of that field; a cycle through a lazy field is finite;
an impure argument, a derived show or == on a recursive lazy field, and an eager cycle are errors. Run: python3 tests/run_lazyfields.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
D = tempfile.mkdtemp(prefix="mxlazy")


def run(src, *flags):
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr


open(os.path.join(D, "lzp.mxi"), "w").write(
    "export tuple Pair(name String, lazy v Int)\nexport enum Pick\n  Val(name String, lazy v Int)\n  Nil\n")

CASES = [
    ("a cycle through a lazy field is finite and reads on demand",
     "tuple Stream(value Int, lazy rest Stream)\nforward ones Stream\nones = Stream(1, ones)\n"
     "fn total(n Int, s Stream) Int\n  if n == 0\n    0\n  else\n    s.value + total(n - 1, s.rest)\nprintln(total(4, ones))\n", 0, ["4"], []),
    ("an unread argument is never evaluated",
     "tuple Box(name String, lazy v Int) deriving show\ni = 5\nb = Box(\"unused\", 10 / (i - 5))\nprintln(b.name)\n", 0, ["unused"], []),
    ("a read of the field gives its value",
     "tuple Box(name String, lazy v Int) deriving show\ni = 5\nc = Box(\"ok\", 10 / (i - 4))\nprintln(c.v)\nprintln(c)\n", 0, ["10", 'Box(name: "ok", v: 10)'], []),
    ("two types that refer to each other through lazy fields",
     "forward tuple Pal\ntuple Person(name String, lazy pal Pal)\ntuple Pal(name String, lazy who Person)\nforward a Person\nforward b Pal\n"
     "a = Person(\"ann\", b)\nb = Pal(\"bo\", a)\nprintln(a.pal.who.name)\n", 0, ["ann"], []),
    ("a lazy field's default is a thunk",
     "tuple Counter(n Int, lazy doubled Int = 2 * 3)\nc = Counter(3)\nprintln(c.doubled)\n", 0, ["6"], []),
    ("the body form of a lazy field",
     "tuple Node\n  value Int\n  lazy next Node\nforward a Node\na = Node(1, a)\nprintln(a.next.value)\n", 0, ["1"], []),
    ("a forward name can be the argument of a lazy field",
     "tuple Box(lazy v Int)\nforward x Int\nb = Box(x)\nx = 7\nprintln(b.v)\n", 0, ["7"], []),
    ("an impure argument is refused",
     "tuple Box(name String, lazy v Int) deriving show\nb = Box(\"x\", println(3))\nprintln(b.name)\n", 2, [],
     ["the argument of the lazy field of `Box` must be pure"]),
    ("derived show is refused for a recursive lazy field",
     "tuple Stream(value Int, lazy rest Stream) deriving show\nforward ones Stream\nones = Stream(1, ones)\nprintln(ones.value)\n", 2, [],
     ["`Stream` can't derive `show`"]),
    ("derived == is refused when the cycle goes through another type",
     "forward tuple Pal\ntuple Person(name String, lazy pal Pal) deriving eq\ntuple Pal(name String, lazy who Person)\n", 2, [],
     ["`Person` can't derive `eq`"]),
    ("derived show is allowed for a lazy field that doesn't recurse",
     "tuple Box(name String, lazy v Int) deriving show\nb = Box(\"x\", 2 + 3)\nprintln(b)\n", 0, ['Box(name: "x", v: 5)'], []),
    ("an eager cycle is still refused",
     "tuple Bad(value Int, next Bad)\n", 2, [], ["has no finite value"]),
    ("a lazy enum payload is a thunk, so a cycle through it is finite",
     "enum Stream\n  Cons(value Int, lazy rest Stream)\n  Nil\nforward ones Stream\nones = Cons(1, ones)\n"
     "when ones\n  Cons(v, _) -> println(v)\n  Nil -> println(0)\n", 0, ["1"], []),
    ("an unread failing enum payload is not evaluated",
     "enum Box deriving eq\n  Val(name String, lazy v Int)\ni = 5\nb = Val(\"unused\", 10 / (i - 5))\nprintln(\"done\")\n",
     0, ["done"], []),
    ("an impure enum payload argument is refused",
     "enum Box\n  Val(name String, lazy v Int)\nb = Val(\"x\", println(3))\nwhen b\n  Val(n, _) -> println(n)\n", 2, [],
     ["the argument of the lazy field of `Val` must be pure"]),
    ("derived show is refused for a recursive lazy enum payload",
     "enum Stream deriving show\n  Cons(value Int, lazy rest Stream)\n  Nil\n", 2, [], ["`Stream` can't derive `show`"]),
    ("an eager enum cycle with no base case is refused",
     "enum Bad\n  Cons(value Int, next Bad)\n", 2, [], ["has no finite value"]),
    ("an impure argument of an imported tuple is refused",
     "import names (Pair) from lzp\nb = Pair(\"x\", println(3))\nprintln(b.name)\n", 2, [],
     ["the argument of the lazy field of `Pair` must be pure"]),
    ("an impure argument of an imported enum case is refused",
     "import lzp\nb = lzp.Val(\"x\", println(3))\nprintln(\"ok\")\n", 2, [],
     ["the argument of the lazy field of `Val` must be pure"]),
    ("a variable pattern takes a lazy field without reading it",
     "tuple Box(name String, lazy v Int)\ni = 5\nb = Box(\"x\", 10 / (i - 5))\nwhen b\n  Box(n, _) -> println(n)\n", 0, ["x"], []),
    ("a pattern that inspects a lazy field reads it",
     "tuple Box(name String, lazy v Int)\ni = 5\nb = Box(\"x\", 10 / (i - 5))\nwhen b\n  Box(_, 0) -> println(0)\n  Box(_, _) -> println(1)\n",
     1, [], ["division by zero"]),
    ("a default can name an earlier field",
     "tuple Pair(a Int, b Int = a * 2)\np = Pair(3)\nprintln(p.b)\n", 0, ["6"], []),
    ("a lazy default can name a later field",
     "tuple T(lazy s Int = t + 1, t Int)\nx = T(t: 7)\nprintln(x.s)\n", 0, ["8"], []),
    ("a lazy field with a delegate is clamped when it is read",
     "tuple Percent\n  value Int\nimpl FieldHandler[Int] for Percent\n  fn get_value(self) Int\n    value\n"
     "  fn set_value(ref self, new_value Int) Unit\n    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value\n"
     "tuple Gauge\n  lazy level Int delegate as Percent\ng = Gauge(level: 150)\nprintln(\"${g.level}\")\ng.level = -20\nprintln(\"${g.level}\")\n",
     0, ["100", "0"], []),
    ("an eager definition that reads a lazy binding through a forward name is refused",
     "forward y Int\nlazy x = y + 1\ny = x\nprintln(y)\n", 2, [], ["`x` reads the forward name `y` before its definition"]),
    ("a lazy binding can read a forward name that is defined later",
     "forward y Int\nlazy x = y + 1\ny = 4\nprintln(x)\n", 0, ["5"], []),
    ("two lazy bindings that read each other fail with a circular-dependency message when read",
     "forward y Int\nlazy x = y + 1\nlazy y = x\nprintln(\"defined\")\nprintln(x)\n", 1, ["defined"], ["circular dependency: `x` reads itself"]),
    ("a lazy field that reads itself fails with a circular-dependency message when read",
     "tuple T(name String, lazy s Int = s + 1)\nt = T(\"a\")\nprintln(t.name)\nprintln(t.s)\n", 1, ["a"], ["circular dependency: `T.s` reads itself"]),
    ("a lazy field's delegate that rejects a value aborts when it is read",
     "tuple Percent\n  value Int\nimpl FieldHandler[Int] for Percent\n  fn get_value(self) Int\n    value\n"
     "  fn set_value(ref self, new_value Int) Result[Unit, Error]\n    if new_value < 0\n      fail(1, \"negative\")\n    else\n      value = new_value\n      Ok(())\n"
     "tuple Gauge\n  lazy level Int delegate as Percent\ng = Gauge(level: -1)\nprintln(\"ok\")\nprintln(\"${g.level}\")\n",
     1, ["ok"], ["can't fail"]),
]
for name, src, rc_want, outs, errs in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[-400:]!r}"))
        if not ok:
            fails.append(label)
print(f"{len(fails)} failed" if fails else "all lazy-field checks passed")
sys.exit(1 if fails else 0)
