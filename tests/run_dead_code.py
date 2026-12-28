"""Code after `return`, `break` or `continue` in the same block is warned as dead, and a dead last line is not a result.
Run: python3 tests/run_dead_code.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def chk(name, src, rc_want, errors, warned):
    d = tempfile.mkdtemp(prefix="mxdead")
    open(os.path.join(d, "Moxie.toml"), "w").write('name = "app"\nmode = "gc-off"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d,
                       env=dict(os.environ, PYTHONPATH=ROOT), capture_output=True, timeout=60)
    out = r.stdout.decode() + r.stderr.decode()
    n_err = out.count(": error:")
    n_warn = out.count("can never run: it follows")
    ok = r.returncode == rc_want and n_err == errors and (n_warn > 0) == warned
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}, {n_err} errors, {n_warn} warnings) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("a line after return is dead code (warning, no error)",
    'fn g(a Int) Int\n  return a\n  println(2)\n\nprintln(g(1))\n', 0, 0, True)
chk("a line after break is dead code",
    'for i in List(1, 2)\n  break\n  println(i)\n', 0, 0, True)
chk("a conditional return is not dead code",
    'fn g(a Int) Int\n  if a > 0\n    return a\n  a + 1\n\nprintln(g(1))\n', 0, 0, False)
chk("a bad return type on a dead last line gives only the return's error",
    'fn g(a Int) Int\n  return "s"\n  println(2)\n\nprintln(g(1))\n', 1, 1, True)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
