"""The `strings` and `temps` stacks of a fiber, with GC off (spec, Memory model): a loop rewinds both at the end of each
iteration, a self tail call rewinds them, a `break` keeps them, and an overflow aborts. Only counted values use the stacks:
a string with no interpolation is static and is not counted.
Run: python3 tests/run_spaces.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

SPACES_1K = 'name = "app"\nentry = "main.mxi"\nmode = "gc-off"\n\n[fibers]\nstrings = "1KiB"\ntemps = "1KiB"\n'
NO_LIMITS = 'name = "app"\nentry = "main.mxi"\nmode = "gc-off"\n'


def run(src, manifest):
    d = tempfile.mkdtemp()
    open(os.path.join(d, "main.mxi"), "w").write(src)
    open(os.path.join(d, "Moxie.toml"), "w").write(manifest)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=ROOT), timeout=60)
    return r.returncode, r.stdout + r.stderr


def chk(name, got, rc, *words):
    code, out = got
    good = code == rc and all(w in out for w in words)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={code} {out.strip()[:300]}"))
    if not good:
        fails.append(name)


GROW = '''fn grow(n Int) Int
  s = "a string of about thirty ${n} bytes"
  if n == 0
    0
  else
    1 + grow(n - 1)

'''
chk("a loop that builds strings runs forever in bounded memory",
    run('for i in 0..5000\n  s = "row ${i} is ${i * 2} long"\n  println(s)\n', SPACES_1K), 0, "row 4999")
chk("a recursion that builds strings past the strings stack aborts",
    run(GROW + 'println(grow(500))\n', SPACES_1K), 1, "strings stack overflow", "1,024 bytes is full")
chk("a short recursion within the strings stack runs",
    run(GROW + 'println(grow(10))\n', SPACES_1K), 0, "10")
chk("a static string is not counted",
    run('fn same(n Int) Int\n  s = "a static string of forty bytes, not built at run time"\n  if n == 0\n    0\n  else\n    1 + same(n - 1)\n\nprintln(same(500))\n', SPACES_1K),
    0, "500")
chk("a temporary collection past the temps stack aborts",
    run('fn build(n Int) Int\n  xs = (0..100).map((k) -> k * 2).collect()\n  if n == 0\n    0\n  else\n    1 + build(n - 1)\n\nprintln(build(3))\n', SPACES_1K),
    1, "temps stack overflow")
chk("a loop of temporary collections is reset each iteration",
    run('for i in 0..5\n  xs = (0..100).map((k) -> k * 2).collect()\n  println(xs.len())\n', SPACES_1K), 0, "101")
chk("a self tail call rewinds the strings stack",
    run('fn spin(n Int) Int\n  s = "a string of about thirty ${n} bytes"\n  if n == 0\n    0\n  else\n    spin(n - 1)\n\nprintln(spin(500))\n', SPACES_1K),
    0, "0")
chk("without the [fibers] limits the same recursion runs",
    run(GROW + 'println(grow(500))\n', NO_LIMITS), 0, "500")

print("all spaces checks passed" if not fails else f"{len(fails)} FAILED: " + ", ".join(fails))
sys.exit(1 if fails else 0)
