"""A fiber that exceeds `[fibers] stack` aborts (spec, Exhaustion), counted per fiber by the parameter slots of its call frames.
Run: python3 tests/run_stack.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

DOWN = '''fn down(n Int) Int
  if n == 0
    0
  else
    1 + down(n - 1)

'''
DOWN_LOCAL = '''fn down_l(n Int) Int
  a = n + 1
  b = a + 1
  if n == 0
    0
  else
    1 + down_l(n - 1)

'''
GC_OFF = 'name = "app"\nentry = "main.mxi"\nmode = "gc-off"\n'
STACK_1K = GC_OFF + '\n[fibers]\nstack = "1KiB"\n'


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


chk("recursion within the fiber's stack runs (8-byte parameter and 8-byte result per frame)",
    run(DOWN + 'println(down(50))\n', STACK_1K), 0, "50")
chk("the locals of a frame count too: each frame here is 32 bytes (parameter, two locals, result), so 60 frames abort",
    run(DOWN_LOCAL + 'println(down_l(60))\n', STACK_1K), 1, "stack overflow in down_l")
BRANCHY = """fn branchy(n Int) Int
  if n == 0
    a = n + 1
    b = a + 1
    b
  else
    c = n + 2
    d = c + 2
    e = d + 2
    1 + branchy(n - 1)

"""
chk("the arms of an if share frame slots: 40 bytes a frame, so 22 frames run",
    run(BRANCHY + 'println(branchy(22))\n', STACK_1K), 0, "24")
chk("...and 30 frames overflow",
    run(BRANCHY + 'println(branchy(30))\n', STACK_1K), 1, "stack overflow in branchy")
chk("the same frames with the locals in a shorter recursion run",
    run(DOWN_LOCAL + 'println(down_l(20))\n', STACK_1K), 0, "20")
chk("recursion past the fiber's stack aborts with the stack message",
    run(DOWN + 'println(down(5000))\n', STACK_1K), 1, "stack overflow in down", "1,024 bytes is full")
chk("without [fibers] stack the same recursion runs",
    run(DOWN + 'println(down(5000))\n', GC_OFF), 0, "5000")
chk("two fibers each within the stack both run",
    run(DOWN + '''fiber fn work(tx ChanW[Int]) Unit
  \\write(tx, down(60))

rx1, tx1 = Chan[Int][1]()
rx2, tx2 = Chan[Int][1]()
go work(tx1)
go work(tx2)
println(read(rx1)? + read(rx2)?)
''', STACK_1K), 0, "120")

print("all stack checks passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
