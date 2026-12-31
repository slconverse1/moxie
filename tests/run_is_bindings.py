"""`is` bindings (docs/spec.md, `is`): visible in the then-branch and after `and`, not under `or` or `not`.
A name used where it is not bound is a compile error. Run: python3 tests/run_is_bindings.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def chk(name, src, errors, run_out=None):
    d = tempfile.mkdtemp(prefix="mxis")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    out = r.stdout.decode() + r.stderr.decode()
    n = out.count(": error:")
    ok = n == errors and (r.returncode == 0) == (errors == 0)
    if ok and run_out is not None:
        r2 = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
        got = r2.stdout.decode()
        ok = r2.returncode == 0 and got == run_out
        out = f"run output {got!r}"
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  ({n} errors) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("is binding used under or is an error",
    'user = None\nif user is Some(n) or n == 2\n  println("x")\n', 1)
chk("is binding used after not is an error",
    'user = None\nif not (user is Some(n))\n  println("none")\nprintln(n)\n', 1)
chk("is binding under not, used in the then-branch, is an error",
    'user = None\nif not (user is Some(n))\n  println(n)\n', 1)
chk("is binding used after and is fine",
    'user = Some((1, "admin"))\nif user is Some((id, role)) and id > 0\n  println("active $id $role")\n', 0,
    "active 1 admin\n")
chk("is binding in the then-branch is fine",
    'config = Some(3)\nif config is Some(level)\n  println("Log level: $level")\nelse\n  println("none")\n', 0,
    "Log level: 3\n")
chk("and inside not keeps its bindings",
    'user = Some(3)\nif not (user is Some(n) and n > 5)\n  println("small")\n', 0)
chk("and inside or keeps its bindings for its right side",
    'user = Some(3)\nif user is Some(n) or (user is Some(m) and m > 1)\n  println("yes")\n', 0)
chk("a literal is test under not is fine",
    'x = 3\nif not (x is 4)\n  println("not four")\n', 0, "not four\n")
chk("is binding used after the if is an error",
    'config = Some(3)\nif config is Some(level)\n  println("a")\nprintln(level)\n', 1)
chk("is binding in an elif is not visible in the else",
    'config = Some(3)\nif config is Some(level)\n  println("a")\nelif config is Some(other)\n  println(level)\n', 1)
chk("is binding in an elif is visible in its own then-branch",
    'config = None\nif config is Some(level)\n  println("a")\nelif config is Some(other)\n  println(other)\n', 0)
chk("an is pattern with too many fields for an enum case is an error",
    'enum S\n  Circle(r Int)\n  Sq(w Int)\ns = Circle(2)\nif s is Circle(r, x)\n  println(r)\n', 1)
chk("an is pattern with too few fields for an enum case is an error",
    'enum S\n  Rect(w Int, h Int)\n  Sq(w Int)\ns = Sq(2)\nif s is Rect(w)\n  println(w)\n', 1)
chk("an is pattern with the right field count is fine",
    'enum S\n  Circle(r Int)\n  Sq(w Int)\ns = Circle(2)\nif s is Circle(r)\n  println(r)\n', 0)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
