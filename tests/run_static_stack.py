"""The static bound on call frames refuses a program before it runs when a fiber's frames can exceed [fibers] stack.
Run: python3 tests/run_static_stack.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
GC_OFF = 'name = "app"\nentry = "main.mxi"\nmode = "gc-off"\n'


def run(src, stack):
    d = tempfile.mkdtemp()
    open(os.path.join(d, "main.mxi"), "w").write(src)
    open(os.path.join(d, "Moxie.toml"), "w").write(GC_OFF + f'\n[fibers]\nstack = "{stack}"\n')
    r = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=ROOT), timeout=60)
    return r.returncode, r.stdout + r.stderr


def chk(name, got, rc, *words):
    code, out = got
    good = code == rc and all(w in out for w in words)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={code} {out.strip()[:300]}"))
    if not good:
        fails.append(name)


CHAIN = '''fn leaf(a Int, b Int, c Int) Int
  a + b + c

fn mid(a Int) Int
  leaf(a, a, a) + 1

fn top(a Int) Int
  mid(a) + mid(a + 1)

println(top(2))
'''
chk("a bounded chain over the stack is refused before it runs", run(CHAIN, "60"), 2,
    "`top` can use up to 64 bytes", "but the [fibers] stack is 60 bytes", "error:")
chk("the same chain within the stack runs", run(CHAIN, "100"), 0, "17")

RECUR = '''fn down(n Int) Int
  if n == 0
    0
  else
    1 + down(n - 1)

println(down(3))
'''
chk("recursion has no static bound, so the run-time check aborts it", run(RECUR, "16"), 1, "stack overflow in down")

FNVAL = '''fn twice(f Fn, x Int) Int
  f(f(x))

fn inc(x Int) Int
  x + 1

println(twice(inc, 1))
'''
chk("a call of a function value is bounded, so twice is refused before it runs", run(FNVAL, "16"), 2, "`twice` can use up to 48 bytes")

GO = '''fiber fn worker(a Int, b Int, c Int) Unit
  println(a + b + c)

go worker(1, 2, 3)
println("spawned")
'''
chk("a go target is a root, not a callee of its starter", run(GO, "1KiB"), 0, "spawned")

APPLY = '''fn heavy(x Int) Int
  a = x + 1
  b = a + 1
  c = b + 1
  c

fn apply1(f Fn, x Int) Int
  f(x)

println(apply1(heavy, 1))
'''
chk("a call of a function value is bounded by the functions of its arity", run(APPLY, "60"), 2,
    "`apply1` can use up to 72 bytes", "error:")
chk("the same program within the stack runs", run(APPLY, "1000"), 0, "4")
LAMBDA = APPLY + "g = (k Int) -> k * 2\nprintln(g(3))\n"
chk("a lambda of the same arity leaves a function value call to run time", run(LAMBDA, "60"), 1, "stack overflow in heavy")
print("all static stack checks passed" if not fails else f"{len(fails)} failed: {fails}")
sys.exit(1 if fails else 0)
