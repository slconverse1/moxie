"""Size relations are proved when the facts settle them: a sum or `n + 1` result, a `where` on a size, and a `where` on a
caller's own size. A relation that can never hold is a compile error; one the checker cannot settle is a warning."""
import os, subprocess, sys, tempfile, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

FIRST = "fn first_n[n where n >= 2](xs Array[Int][n]) Array[Int][n]\n  xs\n\n"
CASES = [
    ("a sum of sizes gives the right size", textwrap.dedent('''\
        fn concat[n, m](a Array[Int][n], b Array[Int][m]) Array[Int][n + m]
          a + b

        fn need5(x Array[Int][5]) Int
          len(x)

        fn main() Unit
          println(need5(concat(Array[Int][2](1, 2), Array[Int][3](3, 4, 5))))

        main()
        '''), "run", "5", None),
    ("a sum of sizes gives the wrong size", textwrap.dedent('''\
        fn concat[n, m](a Array[Int][n], b Array[Int][m]) Array[Int][n + m]
          a + b

        fn need4(x Array[Int][4]) Int
          len(x)

        fn main() Unit
          println(need4(concat(Array[Int][2](1, 2), Array[Int][3](3, 4, 5))))

        main()
        '''), "check", None, "needs `x` to have 4 elements"),
    ("a where on a size holds for a literal", FIRST + textwrap.dedent('''\
        fn need3(x Array[Int][3]) Int
          len(x)

        fn main() Unit
          println(need3(first_n(Array[Int][3](1, 2, 3))))

        main()
        '''), "run", "3", None),
    ("a where on a size fails for a literal", FIRST + textwrap.dedent('''\
        fn main() Unit
          println(len(first_n(Array[Int][1](1))))

        main()
        '''), "check", None, "can never satisfy it"),
    ("a where on a size through a nested call holds", textwrap.dedent('''\
        fn pick[n](xs Array[Int][n]) Array[Int][n]
          xs

        fn first_n[n where n >= 2](xs Array[Int][n]) Array[Int][n]
          xs

        fn main() Unit
          println(len(first_n(pick(Array[Int][3](1, 2, 3)))))

        main()
        '''), "run", "3", None),
    ("a caller's where settles the callee's where", FIRST + textwrap.dedent('''\
        fn wrap[m where m >= 3](xs Array[Int][m]) Int
          len(first_n(xs))

        fn main() Unit
          println(wrap(Array[Int][3](1, 2, 3)))

        main()
        '''), "run", "3", None),
    ("a caller's where that can never settle it is refused", FIRST + textwrap.dedent('''\
        fn wrap[m where m == 1](xs Array[Int][m]) Int
          len(first_n(xs))

        fn main() Unit
          println(wrap(Array[Int][1](1)))

        main()
        '''), "check", None, "can never satisfy it"),
    ("a caller's where too weak to settle it warns", FIRST + textwrap.dedent('''\
        fn wrap[m where m >= 1](xs Array[Int][m]) Int
          len(first_n(xs))

        fn main() Unit
          println(wrap(Array[Int][3](1, 2, 3)))

        main()
        '''), "warn", None, "checked when the program runs"),
]

failed = 0
for name, src, mode, want_out, want_err in CASES:
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('mode = "gc-off"\n')
        path = os.path.join(d, "main.mxi")
        with open(path, "w") as f:
            f.write(src)
        cmd = "check" if mode in ("check", "warn") else "run"
        r = subprocess.run([sys.executable, "-m", "moxie", cmd, path], capture_output=True, text=True, cwd=d,
                           env={**os.environ, "PYTHONPATH": ROOT}, timeout=120)
        text = r.stdout + r.stderr
        if mode == "run":
            ok = r.returncode == 0 and r.stdout.strip() == want_out
        elif mode == "check":
            ok = r.returncode != 0 and want_err in text
        else:
            ok = r.returncode == 0 and "warning" in text and want_err in text
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" (rc={r.returncode}, out={r.stdout.strip()!r}, text={text.strip()[-200:]!r})"))
        failed += 0 if ok else 1
sys.exit(1 if failed else 0)
