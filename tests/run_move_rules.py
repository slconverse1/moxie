"""A callee that takes a `move` parameter may return it, pass it on with `move`, or drop it. Passing it on without `move`,
or using it after it was moved, is refused at compile time."""
import os, subprocess, sys, tempfile, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

CASES = [
    ("returned", textwrap.dedent('''\
        fn keep(move a Array[Int][3]) Array[Int][3]
          a(0) = 1
          a

        fn main() Unit
          b = Array[Int][3](1, 2, 3)
          println(keep(move b))

        main()
        '''), "Array(1, 2, 3)", None),
    ("dropped", textwrap.dedent('''\
        fn drop_it(move a Array[Int][3]) Unit
          println(len(a))

        fn main() Unit
          b = Array[Int][3](1, 2, 3)
          drop_it(move b)

        main()
        '''), "3", None),
    ("passed on with move", textwrap.dedent('''\
        fn inner(move a Array[Int][3]) Array[Int][3]
          a

        fn outer(move a Array[Int][3]) Array[Int][3]
          inner(move a)

        fn main() Unit
          b = Array[Int][3](1, 2, 3)
          println(outer(move b))

        main()
        '''), "Array(1, 2, 3)", None),
    ("passed on without move is refused", textwrap.dedent('''\
        fn inner(move a Array[Int][3]) Array[Int][3]
          a

        fn outer(move a Array[Int][3]) Array[Int][3]
          inner(a)

        fn main() Unit
          b = Array[Int][3](1, 2, 3)
          println(outer(move b))

        main()
        '''), None, "parameter `a` takes ownership; write `move a`"),
    ("used after move is refused", textwrap.dedent('''\
        fn inner(move a Array[Int][3]) Array[Int][3]
          a

        fn outer(move a Array[Int][3]) Array[Int][3]
          c = inner(move a)
          println(a)
          c

        fn main() Unit
          b = Array[Int][3](1, 2, 3)
          println(outer(move b))

        main()
        '''), None, "use of moved value `a`"),
]

failed = 0
for name, src, want_out, want_err in CASES:
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('mode = "gc-off"\n')
        path = os.path.join(d, "main.mxi")
        with open(path, "w") as f:
            f.write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", path], capture_output=True, text=True, cwd=d,
                           env={**os.environ, "PYTHONPATH": ROOT}, timeout=120)
        text = r.stdout + r.stderr
        if want_err is not None:
            ok = r.returncode != 0 and want_err in text
        else:
            ok = r.returncode == 0 and r.stdout.strip() == want_out
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f" (rc={r.returncode}, out={r.stdout.strip()!r}, err={r.stderr.strip()[-200:]!r})"))
        failed += 0 if ok else 1
sys.exit(1 if failed else 0)
