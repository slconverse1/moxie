"""Pattern errors are reported where the spec promises them: an unknown case, a case of another type, and a payload pattern
that cannot match its declared field.  Run: python3 tests/run_pattern_errors.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
SHAPE = "enum Shape\n  Circle(r Int)\n  Dot\n"

def check(src):
    d = tempfile.mkdtemp(prefix="mxpat")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, src, rc_want, want=None):
    rc, out = check(src)
    ok = (rc == 0) == (rc_want == 0) and (want is None or want in out)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("an unknown case in a when arm is an error",
    SHAPE + "v = Circle(r: 2)\nwhen v\n  Square(s) -> println(1)\n  Dot -> println(2)\n", 1, "`Square` is not a case of `Shape`")
chk("a literal payload of the wrong type is an error",
    SHAPE + "v = Circle(r: 2)\nwhen v\n  Circle(r: \"x\") -> println(1)\n  Dot -> println(2)\n", 1, "can never match")
chk("a case of another type against an Int is an error",
    SHAPE + "n = 3\nif n is Circle(r)\n  println(r)\n", 1, "is a case of another type")
chk("an unknown case against an Int is an error",
    SHAPE + "n = 3\nif n is Square(r)\n  println(r)\n", 1, "is not a case of any declared type")
chk("a binding payload of the right type passes",
    SHAPE + "v = Circle(r: 2)\nwhen v\n  Circle(r) -> println(r)\n  Dot -> println(2)\n", 0)
chk("a payload that matches its field type passes",
    SHAPE + "v = Circle(r: 2)\nif v is Circle(r: 2)\n  println(1)\n", 0)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
