"""Multiple dispatch, stage 1 (MULTIPLE-DISPATCH.md): same-name top-level functions whose parameters are all typed, with different
types, are overloads. A call picks the one whose parameter types match its argument types exactly; no match and an ambiguous
match are compile errors that name the candidates; a literal argument takes its default type (`1` is an `Int`); and a piped value
goes where the `&` is, or in front. Multi-definition clauses keep their rules. Run: python3 tests/run_overloads.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/.."
BALL = "tuple Ball(x Int)\ntuple Wall(x Int)\ntuple Pad(x Int)\n"

CASES = [
    ("adjacent overloads pick by type",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(collide(Ball(1), Ball(1)))\nprintln(collide(Ball(1), Wall(2)))\n",
     "true\nfalse\n", None),
    ("non-adjacent overloads pick by type",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn other() Int = 1\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(collide(Ball(1), Wall(1)))\nprintln(other())\n",
     "true\n1\n", None),
    ("a literal takes its default type, so Int beats Int8",
     "fn f(a Int, b Int) Int = a + b\nfn f(a Int8, b Int) Int = 0\nprintln(f(1, 2))\n",
     "3\n", None),
    ("an Int8 value picks the Int8 method",
     "fn f(a Int, b Int) Int = a + b\nfn f(a Int8, b Int) Int = 0\nx Int8 = 4\nprintln(f(x, 2))\n",
     "0\n", None),
    ("the piped value goes to the & placeholder",
     BALL + "fn hit(a Ball, b Ball) Bool = a.x == b.x\nfn hit(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(Ball(1) |> hit(&, Ball(1)))\nprintln(Ball(1) |> hit(Wall(2)))\n",
     "true\nfalse\n", None),
    ("no method names the argument types and the candidates",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(collide(Ball(1), Pad(2)))\n",
     None, ["no method of `collide` takes (Ball, Pad)", "collide(Ball, Ball)   line 4", "collide(Ball, Wall)   line 5"]),
    ("a union argument runs the method for each member",
     BALL + "union type Shape = Ball | Wall\n"
            "fn hit(a Ball, b Ball) Bool = a.x == b.x\nfn hit(a Ball, w Wall) Bool = a.x == w.x\n"
            "fn hit(w Wall, b Ball) Bool = w.x == b.x\nfn hit(w Wall, v Wall) Bool = w.x == v.x\n"
            "fn both(s Shape, t Shape) Bool = hit(s, t)\n"
            "println(both(Ball(1), Wall(1)))\nprintln(both(Wall(2), Wall(1)))\nprintln(both(Ball(3), Ball(3)))\n",
     "true\nfalse\ntrue\n", None),
    ("a union combination with no method is a compile error",
     BALL + "union type Shape = Ball | Wall\n"
            "fn hit(a Ball, b Ball) Bool = a.x == b.x\nfn hit(a Ball, w Wall) Bool = a.x == w.x\n"
            "fn hit(w Wall, b Ball) Bool = w.x == b.x\n"
            "fn both(s Shape, t Shape) Bool = hit(s, t)\nprintln(both(Ball(1), Wall(1)))\n",
     None, ["can reach (Wall, Wall), which has no method"]),
    ("named arguments pick by their parameter names",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(collide(b: Ball(1), a: Ball(1)))\nprintln(collide(w: Wall(2), a: Ball(2)))\n",
     "true\ntrue\n", None),
    ("a labeled argument with no such parameter is a compile error",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(collide(b: Ball(1), z: Ball(1)))\n",
     None, ["no method of `collide` takes (b: Ball, z: Ball)"]),
    ("a trailing function goes to the method that takes one",
     BALL + "fn apply(a Ball, f (Int) -> Int) Int = f(a.x)\nfn apply(w Wall, f (Int) -> Int) Int = f(w.x)\n"
            "println(apply(Ball(2))(n) -> n * 10)\nprintln(apply(Wall(3))(n) -> n + 1)\n",
     "20\n4\n", None),
    ("a trailing function with a union argument runs for each member",
     BALL + "union type Shape = Ball | Wall\n"
            "fn apply(a Ball, f (Int) -> Int) Int = f(a.x)\nfn apply(w Wall, f (Int) -> Int) Int = f(w.x)\n"
            "fn run(s Shape) Int = apply(s)(n) -> n * 10\nprintln(run(Ball(2)))\nprintln(run(Wall(3)))\n",
     "20\n30\n", None),
    ("a labeled union argument reaches the method with that parameter name",
     BALL + "union type Shape = Ball | Wall\n"
            "fn apply(a Ball, f (Int) -> Int) Int = f(a.x)\nfn apply(w Wall, f (Int) -> Int) Int = f(w.x)\n"
            "fn run(s Shape) Int = apply(a: s)(n) -> n * 10\nprintln(run(Ball(2)))\n",
     None, ["can reach (Wall), which has no method"]),
    ("ref parameters take part in overloads by mode",
     BALL + "fn bump(ref a Ball) Int = a.x + 1\nfn bump(ref w Wall) Int = w.x + 2\n"
            "b = Ball(5)\nv = Wall(5)\nprintln(bump(ref b))\nprintln(bump(ref v))\n",
     "6\n7\n", None),
    ("an overloaded name passed where a function is expected takes the matching method",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "fn check_all(f (Ball, Ball) -> Bool) Bool = f(Ball(1), Ball(1))\n"
            "fn check_wall(f (Ball, Wall) -> Bool) Bool = f(Ball(1), Wall(2))\n"
            "println(check_all(collide))\nprintln(check_wall(collide))\n",
     "true\nfalse\n", None),
    ("an overloaded name with no expected function type is a compile error",
     BALL + "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "g = collide\n",
     None, ["`collide` has 2 methods, and as a value it is picked by the function type"]),
    ("an any I parameter takes every type that implements it",
     "interface Voice\n  fn say() String\n\ntuple Dog\n  name String\n\ntuple Cat\n  name String\n\nimpl Voice for Dog\n  fn say() String = \"woof\"\n\nimpl Voice for Cat\n  fn say() String = \"meow\"\n\n"
            "fn pair(a any Voice, b any Voice) String = a.say() + \"/\" + b.say()\n"
            "println(pair(Dog(\"a\"), Cat(\"b\")))\n",
     "woof/meow\n", None),
    ("an any I argument runs the method for each type it can hold",
     "interface Voice\n  fn say() String\n\ntuple Dog\n  name String\n\ntuple Cat\n  name String\n\nimpl Voice for Dog\n  fn say() String = \"woof\"\n\nimpl Voice for Cat\n  fn say() String = \"meow\"\n\n"
            "fn both(d Dog, v any Voice) String = d.name + \": \" + v.say()\n"
            "fn both(c Cat, v any Voice) String = c.name + \" then \" + v.say()\n"
            "fn run(v any Voice) String = both(Dog(\"x\"), v)\n"
            "println(run(Cat(\"tom\")))\nprintln(run(Dog(\"rex\")))\n",
     "x: meow\nx: woof\n", None),
    ("a concrete method beats the any I method it implements",
     "interface Voice\n  fn say() String\n\ntuple Dog\n  name String\n\ntuple Cat\n  name String\n\nimpl Voice for Dog\n  fn say() String = \"woof\"\n\nimpl Voice for Cat\n  fn say() String = \"meow\"\n\n"
            "fn g(v any Voice) String = \"any \" + v.say()\nfn g(d Dog) String = \"dog \" + d.say()\n"
            "fn grun(v any Voice) String = g(v)\nprintln(grun(Cat(\"c\")))\nprintln(grun(Dog(\"d\")))\n",
     "any meow\ndog woof\n", None),
    ("two any I positions that fit equally well are ambiguous",
     "interface Voice\n  fn say() String\n\ntuple Dog\n  name String\n\ntuple Cat\n  name String\n\nimpl Voice for Dog\n  fn say() String = \"woof\"\n\nimpl Voice for Cat\n  fn say() String = \"meow\"\n\n"
            "fn f(d Dog, v any Voice) String = \"a\"\nfn f(v any Voice, d Dog) String = \"b\"\n"
            "println(f(Dog(\"x\"), Dog(\"y\")))\n",
     None, ["`f` is ambiguous for (Dog, Dog)"]),
    ("an any I member with no method is a compile error",
     "interface Voice\n  fn say() String\n\ntuple Dog\n  name String\n\ntuple Cat\n  name String\n\nimpl Voice for Dog\n  fn say() String = \"woof\"\n\nimpl Voice for Cat\n  fn say() String = \"meow\"\n\n"
            "tuple Fish\n  name String\n\nimpl Voice for Fish\n  fn say() String = \"blub\"\n\n"
            "fn m(d Dog) String = d.say()\nfn m(c Cat) String = c.say()\n"
            "fn n(v any Voice) String = m(v)\nprintln(n(Dog(\"x\")))\n",
     None, ["can reach (Fish), which has no method"]),
    ("any I with a generic interface picks by its arguments",
     'interface Get[T]\n  fn get() T\n\ntuple A\n  v Int\n\ntuple B\n  s String\n\nimpl Get[Int] for A\n  fn get() Int\n    v\n\n'
     'impl Get[String] for B\n  fn get() String\n    s\n\n'
     'fn show(g any Get[Int]) String = "int ${g.get()}"\nfn show(g any Get[String]) String = "text ${g.get()}"\n'
     'println(show(A(3)))\nprintln(show(B("hi")))\n',
     "int 3\ntext hi\n", None),
    ("a method used before its declaration says to move it up, with its readable name",
     BALL + "println(collide(Ball(1), Wall(1)))\nfn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n",
     None, ["`collide(Ball, Wall)` is used before its declaration (line 6): move it up"]),
    ("a forward line declares an overload, which a function body may call before its definition",
     BALL + "forward fn collide(a Ball, w Wall) Bool\nforward fn collide(a Ball, b Ball) Bool\n"
            "fn run() Bool = collide(Ball(1), Wall(1)) and collide(Ball(2), Ball(2))\n"
            "fn collide(a Ball, b Ball) Bool = a.x == b.x\nfn collide(a Ball, w Wall) Bool = a.x == w.x\n"
            "println(run())\n",
     "true\n", None),
    ("a forward line with no definition of its parameter types is a compile error",
     BALL + "forward fn collide(a Ball, w Wall) Bool\nfn collide(a Ball, b Ball) Bool = a.x == b.x\n"
            "println(collide(Ball(1), Ball(1)))\n",
     None, ["`forward fn collide(a Ball, w Wall) Bool` is never defined"]),
    ("a forward line and its definition must agree on the result type",
     BALL + "forward fn collide(a Ball, w Wall) Bool\nfn collide(a Ball, b Ball) Bool = a.x == b.x\n"
            "fn collide(a Ball, w Wall) Int = 1\nprintln(collide(Ball(1), Wall(1)))\n",
     None, ["is declared `Bool` by its `forward fn`"]),
    ("top-level code must declare an overload before using it, even with a forward line",
     BALL + "forward fn collide(a Ball, w Wall) Bool\nprintln(collide(Ball(1), Wall(1)))\n"
            "fn collide(a Ball, w Wall) Bool = a.x == w.x\nfn collide(a Ball, b Ball) Bool = a.x == b.x\n",
     None, ["`collide(Ball, Wall)` is used before its declaration (line 6): move it up"]),
    ("a multi-definition group keeps its rules",
     "fn fact(0) Int = 1\nfn fact(n Int) Int = n * fact(n - 1)\nprintln(fact(5))\n",
     "120\n", None),
]

def run(src):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "prog.mxi")
        open(path, "w", encoding="utf-8").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", path], cwd=ROOT, capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout, r.stderr

def main():
    bad = 0
    for name, src, want_out, want_err in CASES:
        rc, out, err = run(src)
        text = out + err
        if want_err is not None:
            ok = rc != 0 and all(w in text for w in want_err)
        else:
            ok = rc == 0 and out == want_out
        if ok:
            print(f"ok    {name}")
        else:
            bad += 1
            print(f"FAIL  {name}: rc {rc}\n{text[-600:]}")
    print(f"{len(CASES) - bad} of {len(CASES)} passed")
    return 1 if bad else 0

sys.exit(main())
