"""Checker gaps found by probing: an alias named in an `is` test, and a static call `T.m()` on a bounded type parameter
where `m` is not in the bound. Run: python3 tests/run_checker_gaps.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def chk(name, src, errors, run_out=None):
    d = tempfile.mkdtemp(prefix="mxcg")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    out = r.stdout.decode() + r.stderr.decode()
    n = out.count(": error:")
    ok = n == errors and (r.returncode == 0) == (errors == 0)
    if ok and run_out is not None:
        r2 = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
        ok = r2.returncode == 0 and r2.stdout.decode() == run_out
        out = f"run output {r2.stdout.decode()!r}"
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  ({n} errors) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("an alias of the matching type in an is test runs as that type",
    'type Id = Int\nx = 5\nif x is Id\n  println("int")\n', 0, "int\n")
chk("an alias of another type in an is test is an error",
    'type Id = Int\nx = "s"\nif x is Id\n  println("int")\n', 1)
chk("a static call on a bounded type parameter, from its bound, is fine",
    'interface Maker\n  static fn make() Int\nfn f[T Maker]() Int\n  T.make()\nprintln("x")\n', 0)
chk("a static call on a bounded type parameter, not in its bound, is an error",
    'interface Maker\n  static fn make() Int\nfn f[T Maker]() Int\n  T.nothere()\nprintln("x")\n', 1)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
