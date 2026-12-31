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
TREE = """enum Tree
  Leaf
  Node(left Tree, value Int, right Tree)

fn grow(n Int) Tree
  if n == 0
    Leaf
  else
    t = grow(n - 1)
    Node(t, n, Leaf)

"""
chk("the nodes of a recursive enum are on the strings stack",
    run(TREE + 'println(grow(3) is Node)\nprintln(grow(500) is Node)\n', SPACES_1K), 1, "strings stack overflow")
chk("a short tree within the strings stack is built",
    run(TREE + 'println(grow(3) is Node)\n', SPACES_1K), 0, "true")
chk("a tree built in a loop is reset each iteration",
    run(TREE + 'for i in 0..3000\n  t = grow(2)\n  println(t is Node)\n', SPACES_1K), 0, "true")
chk("a vertical stage buffers its elements on the temps stack",
    run('xs = (0..200).reverse().collect()\nprintln(xs.len())\n', SPACES_1K), 1, "temps stack overflow")
chk("a vertical stage inside a loop is reset each iteration",
    run('for i in 0..20\n  xs = (0..10).reverse().collect()\n  println(xs.len())\n', SPACES_1K), 0, "11")
chk("module-level values rewind the stacks: two values of 40 bytes each fit a 64-byte stack",
    run('a = "first value, about forty bytes long: ${1}"\nb = "second value, also about forty bytes: ${2}"\nprintln(a)\nprintln(b)\n',
        'name = "app"\nentry = "main.mxi"\nmode = "gc-off"\n\n[fibers]\nstrings = "64"\ntemps = "1KiB"\n'), 0, "second value, also")
chk("a string a builtin builds at run time is on the strings stack",
    run('fn label(n Int) Int\n  s = List("a", "b", "c").join(", ")\n  if n == 0\n    0\n  else\n    1 + label(n - 1)\n\nprintln(label(3))\nprintln(label(400))\n', SPACES_1K),
    1, "strings stack overflow")
def check_only(src, manifest):
    d = tempfile.mkdtemp()
    open(os.path.join(d, "main.mxi"), "w").write(src)
    open(os.path.join(d, "Moxie.toml"), "w").write(manifest)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=ROOT), timeout=60)
    return r.returncode, r.stdout + r.stderr


SPIN = 'fn spin(n Int, s String) Int\n  if n == 0\n    0\n  else\n    spin(n - 1, "count ${n}")\n\nprintln(spin(3, "start"))\n'
chk("a self tail call that passes a string built at run time is refused with GC off",
    check_only(SPIN, SPACES_1K), 1, "this tail call passes a string built at run time")
chk("a self tail call that passes a static string is accepted with GC off",
    check_only(SPIN.replace('"count ${n}"', '"count"'), SPACES_1K), 0)
chk("the same tail call is accepted with GC on",
    check_only(SPIN, 'name = "app"\nentry = "main.mxi"\nmode = "gc-on"\n'), 0)
chk("without the [fibers] limits the same recursion runs",
    run(GROW + 'println(grow(500))\n', NO_LIMITS), 0, "500")

print("all spaces checks passed" if not fails else f"{len(fails)} FAILED: " + ", ".join(fails))
sys.exit(1 if fails else 0)
