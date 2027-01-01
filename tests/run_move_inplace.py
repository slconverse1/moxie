"""A `move` parameter is updated in place with GC off; a plain parameter copies, and the caller's dict is unchanged.

Runs each program in a temporary project with `mode = "gc-off"` and counts the in-place dict writes."""
import os, subprocess, sys, tempfile, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

PROGRAMS = [
    ("move parameter updates in place", textwrap.dedent('''\
        fn add_one(move d Dict[String, Int][8], k String) Dict[String, Int][8]
          d(k) = 1
          d

        fn main() Unit
          counts = Dict[String, Int][8]()
          counts = add_one(move counts, "a")
          counts = add_one(move counts, "b")
          println(counts)

        main()
        '''), "Dict(\"a\" -> 1, \"b\" -> 1)", 2),
    ("plain parameter copies; the caller's dict is unchanged", textwrap.dedent('''\
        fn add_copy(d Dict[String, Int][8], k String) Dict[String, Int][8]
          d(k) = 1
          d

        fn main() Unit
          counts = Dict[String, Int][8]()
          newer = add_copy(counts, "a")
          println(counts)
          println(newer)

        main()
        '''), "Dict()\nDict(\"a\" -> 1)", None),
    ("move array parameter updates in place", textwrap.dedent('''\
        fn bump(move a Array[Int][3]) Array[Int][3]
          a(0) = 9
          a

        fn main() Unit
          xs = Array[Int][3](1, 2, 3)
          ys = bump(move xs)
          println(ys)

        main()
        '''), "Array(9, 2, 3)", 1),
    ("move array parameter read in the body is copied", textwrap.dedent('''\
        fn bump(move a Array[Int][3]) Array[Int][3]
          a(0) = a(1)
          a

        fn main() Unit
          xs = Array[Int][3](1, 2, 3)
          ys = bump(move xs)
          println(ys)

        main()
        '''), "Array(2, 2, 3)", 0),
    ("move set parameter adds in place", textwrap.dedent('''\
        fn add_item(move s Set[Int][8], x Int) Set[Int][8]
          s = s + x
          s

        fn main() Unit
          s = Set[Int][8]()
          s = add_item(move s, 3)
          s = add_item(move s, 5)
          s = add_item(move s, 3)
          println(s)

        main()
        '''), "Set(3, 5)", 3),
    ("move set parameter read in the body is copied", textwrap.dedent('''\
        fn add_item(move s Set[Int][8], x Int) Set[Int][8]
          s = s + x
          println(s)
          s

        fn main() Unit
          s = Set[Int][8]()
          s = add_item(move s, 3)
          println(s)

        main()
        '''), "Set(3)\nSet(3)", 0),
    ("move list parameter updates in place", textwrap.dedent('''\
        fn set_two(move l List[Int]) List[Int]
          l(0) = 7
          l(1) = 8
          l

        fn main() Unit
          xs = List[Int][8]() + 1 + 2 + 3
          ys = set_two(move xs)
          println(ys)

        main()
        '''), "List(7, 8, 3)", 2),
    ("move list that shares its buffer is copied", textwrap.dedent('''\
        fn set_first(move l List[Int]) List[Int]
          l(0) = 7
          l

        fn main() Unit
          base = List[Int][8]() + 1 + 2 + 3
          more = base + 4
          changed = set_first(move more)
          println(base)
          println(changed)

        main()
        '''), "List(1, 2, 3)\nList(7, 2, 3, 4)", 0),
]

COUNTER = textwrap.dedent('''\
    import sys
    sys.path.insert(0, %r)
    import moxie.places as P
    n = {"in": 0}
    orig = P.PlacesMixin._update_in_place
    def wrapped(self, arr, kind, vals):
        r = orig(self, arr, kind, vals)
        if r and arr.__class__.__name__ in ("DictV", "ArrayV", "SetV", "ListV"):
            n["in"] += 1
        return r
    P.PlacesMixin._update_in_place = wrapped
    sys.argv = ["moxie", "run", %r]
    import moxie.__main__ as M
    try:
        M.main()
    except SystemExit:
        pass
    print("IN_PLACE", n["in"], file=sys.stderr)
''')

failed = 0
for name, src, want_out, want_in in PROGRAMS:
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('mode = "gc-off"\n')
        path = os.path.join(d, "main.mxi")
        with open(path, "w") as f:
            f.write(src)
        driver = os.path.join(d, "driver.py")
        with open(driver, "w") as f:
            f.write(COUNTER % (ROOT, path))
        r = subprocess.run([sys.executable, driver], capture_output=True, text=True, cwd=d, timeout=120)
        out = r.stdout.strip()
        in_place = None
        for line in r.stderr.splitlines():
            if line.startswith("IN_PLACE"):
                in_place = int(line.split()[1])
        ok = r.returncode == 0 and out == want_out and (want_in is None or in_place == want_in)
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" (out={out!r}, in_place={in_place}, rc={r.returncode}, err={r.stderr[-200:]!r})"))
        failed += 0 if ok else 1
sys.exit(1 if failed else 0)
