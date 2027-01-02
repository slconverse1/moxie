"""A fixed array size is checked: a named argument whose size is known is refused at compile time, and a size the compiler
cannot see (a literal passed straight in, or a generic result) aborts at run time with the declared size."""
import os, subprocess, sys, tempfile, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

CASES = [
    ("named argument of the wrong size is refused", textwrap.dedent('''\
        fn need2(xs Array[Int][2]) Int
          len(xs)

        fn main() Unit
          xs = Array[Int][3](1, 2, 3)
          println(need2(xs))

        main()
        '''), "check", None, "needs `xs` to have 2 elements"),
    ("literal argument of the wrong size is refused", textwrap.dedent('''\
        fn need2(xs Array[Int][2]) Int
          len(xs)

        fn main() Unit
          println(need2(Array[Int][3](1, 2, 3)))

        main()
        '''), "check", None, "needs `xs` to have 2 elements"),
    ("generic result of the wrong size is refused", textwrap.dedent('''\
        fn pick[n](xs Array[Int][n]) Array[Int][n]
          xs

        fn need2(xs Array[Int][2]) Int
          len(xs)

        fn main() Unit
          println(need2(pick(Array[Int][3](1, 2, 3))))

        main()
        '''), "check", None, "needs `xs` to have 2 elements"),
    ("a size the compiler cannot see aborts at run time", textwrap.dedent('''\
        fn mk(k Int) Array[Int]
          Array[Int](1, 2, 3)

        fn need2(xs Array[Int][2]) Int
          len(xs)

        fn main() Unit
          println(need2(mk(1)))

        main()
        '''), "run", None, "an Array of 3 elements does not fit `Array[Int][2]`"),
    ("generic tuple result of the wrong size is refused", textwrap.dedent('''\
        fn split[n](xs Array[Int][n]) (Array[Int][n], Int)
          (xs, 1)

        fn need2(xs Array[Int][2]) Int
          len(xs)

        fn main() Unit
          p = split(Array[Int][3](1, 2, 3))
          println(need2(p.0))

        main()
        '''), "check", None, "needs `xs` to have 2 elements"),
    ("generic field of the wrong size is refused", textwrap.dedent('''\
        tuple Box[n]
          items Array[Int][n]

        fn need2(xs Array[Int][2]) Int
          len(xs)

        fn main() Unit
          b = Box(Array[Int][3](1, 2, 3))
          println(need2(b.items))

        main()
        '''), "check", None, "needs `xs` to have 2 elements"),
    ("generic tuple field of the right size runs", textwrap.dedent('''\
        tuple Box[n]
          items Array[Int][n]

        fn need3(xs Array[Int][3]) Int
          len(xs)

        fn main() Unit
          b = Box(Array[Int][3](1, 2, 3))
          println(need3(b.items))

        main()
        '''), "run", "3", None),
    ("generic result of the right size runs", textwrap.dedent('''\
        fn pick[n](b Bool, xs Array[Int][n]) Array[Int][n]
          when b
            true -> xs
            false -> xs

        fn need3(xs Array[Int][3]) Int
          len(xs)

        fn main() Unit
          println(need3(pick(true, Array[Int][3](1, 2, 3))))

        main()
        '''), "run", "3", None),
]

failed = 0
for name, src, mode, want_out, want_err in CASES:
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('mode = "gc-off"\n')
        path = os.path.join(d, "main.mxi")
        with open(path, "w") as f:
            f.write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", mode, path], capture_output=True, text=True, cwd=d,
                           env={**os.environ, "PYTHONPATH": ROOT}, timeout=120)
        text = r.stdout + r.stderr
        if mode == "check":
            ok = r.returncode != 0 and want_err in text
        elif want_err is not None:
            ok = r.returncode != 0 and want_err in text
        else:
            ok = r.returncode == 0 and r.stdout.strip() == want_out
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" (rc={r.returncode}, out={r.stdout.strip()!r}, err={r.stderr.strip()[-200:]!r})"))
        failed += 0 if ok else 1
sys.exit(1 if failed else 0)
