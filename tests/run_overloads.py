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
