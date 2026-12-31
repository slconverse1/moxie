"""C3 for loops (docs/memory-spaces-design.md): a String or List bound before a loop, and grown by rebinding inside it with `in`,
is an error in GC off, unless the loop hands it out (`break(name)` or an `else` that gives it). Run: python3 tests/run_loop_grow.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def chk(name, src, errors, rc_want=None):
    d = tempfile.mkdtemp(prefix="mxgrow")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d,
                       env=dict(os.environ, PYTHONPATH=ROOT), capture_output=True, timeout=60)
    out = r.stdout.decode() + r.stderr.decode()
    n = out.count(": error:")
    want_rc = 0 if errors == 0 else 1
    ok = n == errors and r.returncode == want_rc and (errors == 0 or "can't grow" in out)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}, {n} errors) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("a for loop grows a String by rebinding (error)",
    'acc = ""\nfor i in 0..3\n  in acc\n  acc = acc + "x"\nprintln(acc)\n', 1)
chk("a for loop grows a String with += (error)",
    'acc = ""\nfor i in 0..3\n  in acc\n  acc += "x"\nprintln(acc)\n', 1)
chk("a for loop grows a List by rebinding (error)",
    'xs = List(1)\nfor i in 0..3\n  in xs\n  xs = xs + List(i)\nprintln(xs)\n', 1)
chk("a loop that hands the string out with break is fine",
    'acc = ""\nfor i in 0..3\n  in acc\n  acc = acc + "x"\n  break(acc)\nelse\n  "none"\n', 0)
chk("a loop that hands the string out with else is fine",
    'acc = ""\nr = for i in 0..3\n  in acc\n  acc = acc + "x"\nelse\n  acc\nprintln(r)\n', 0)
chk("an integer sum in a loop is fine",
    'n = 0\nfor i in 0..3\n  in n\n  n = n + i\nprintln(n)\n', 0)
chk("a daemon still grows a String as an error",
    'acc = ""\ndaemon\n  acc = acc + "x"\n  sleep(1ms)\n', 1)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
