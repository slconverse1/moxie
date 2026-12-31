"""C1 of docs/memory-spaces-design.md: a name bound before a loop can't be given a string built at run time in the body (GC off only).  Run: python3 tests/run_strings_space.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

UTIL = ('fn pick(i Int) String\n  "p=$i"\n\n'
        'export fn describe(i Int) String\n  "n=$i"\n\n'
        'export fn label(i Int) String\n  "fixed"\n\n'
        'export fn relay(i Int) String\n  pick(i)\n')

def project(src, mode="gc-off", util=False):
    d = tempfile.mkdtemp(prefix="mxsspace")
    open(os.path.join(d, "Moxie.toml"), "w").write(f'name = "app"\nmode = "{mode}"\n')
    open(os.path.join(d, "main.mxi"), "w").write(src)
    if util:
        open(os.path.join(d, "util.mxi"), "w").write(UTIL)
    return d

def check(d):
    env = dict(os.environ, PYTHONPATH=ROOT)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d, env=env, capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode() + r.stderr.decode()

def chk(name, src, rc_want, want=None, mode="gc-off", util=False):
    rc, out = check(project(src, mode, util))
    ok = rc == rc_want and (want is None or want in out)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("an interpolated string into a name bound before the loop fails",
    'name = "a"\nfor i in 0..2\n  name = "n=$i"\nprintln(name)\n', 1, "`name` was bound before the loop")
chk("a readonly string into that name passes",
    'label = "start"\nfor i in 0..2\n  label = "fixed"\nprintln(label)\n', 0)
chk("an interpolated string bound inside the body passes",
    'for i in 0..2\n  s = "n=$i"\n  println(s)\n', 0)
chk("GC on does not apply the rule",
    'name = "a"\nfor i in 0..2\n  name = "n=$i"\nprintln(name)\n', 0, mode="gc-on")
chk("a daemon body can't grow a string by rebinding it (C3)",
    'acc = ""\ndaemon\n  acc = acc + "x"\n  sleep(1ms)\n', 1, "can't grow `acc`")
chk("a for loop that hands a string back with break passes",
    'acc = ""\nfor i in 0..2\n  acc = acc + "x"\n  break(acc)\nelse\n  acc\nprintln(acc)\n', 0)
chk("a daemon counter of Int passes",
    'n = 0\ndaemon\n  n = n + 1\n  sleep(1ms)\n', 0)
chk("a string handed out by break is exempt (no reset on that path)",
    'name = "a"\nres = for i in 0..2\n  name = "n=$i"\n  break(name)\nelse\n  name\nprintln(res)\n', 0)
chk("a comprehension rebound to a name bound before the loop fails (temps stack)",
    'ys = List(0)\nfor i in 0..2\n  ys = List(x * i for x in 0..3)\nprintln(ys)\n', 1, "temps")
chk("collect() rebound to a name bound before the loop fails (temps stack)",
    'ys = List(0)\nfor i in 0..2\n  ys = (0..3).collect()\nprintln(ys)\n', 1, "temps")
chk("a body-local comprehension passes",
    'ys = List(0)\nfor i in 0..2\n  zs = List(x * i for x in 0..3)\n  println(zs)\n', 0)
chk("an S value reached through a body-local name fails (propagation)",
    'name = "a"\nfor i in 0..2\n  s = "n=$i"\n  name = s\nprintln(name)\n', 1, "can't carry it on")
chk("a string bound before the loop passes through untouched",
    'name = "a"\nfor i in 0..2\n  s = name\n  name = s\nprintln(name)\n', 0)
chk("a readonly concatenation passes",
    'name = "a"\nfor i in 0..2\n  name = "x" + "y"\nprintln(name)\n', 0)
chk("an S concatenation fails",
    'name = "a"\nfor i in 0..2\n  name = "x" + "$i"\nprintln(name)\n', 1, "can't carry it on")
chk("a callee that returns an interpolated string fails (return class)",
    'fn describe(i Int) String\n  "n=$i"\n\nname = "a"\nfor i in 0..2\n  name = describe(i)\nprintln(name)\n', 1, "can't carry it on")
chk("a callee that returns a literal passes",
    'fn label(i Int) String\n  "fixed"\n\nname = "a"\nfor i in 0..2\n  name = label(i)\nprintln(name)\n', 0)
chk("a callee that returns a local S value fails",
    'fn tail(i Int) String\n  s = "n=$i"\n  return s\n\nname = "a"\nfor i in 0..2\n  name = tail(i)\nprintln(name)\n', 1, "can't carry it on")
chk("a callee that returns a parameter is unknown and passes",
    'fn pick(s String) String\n  s\n\nname = "a"\nfor i in 0..2\n  in name\n  name = pick(name)\nprintln(name)\n', 0)
chk("a call through an import alias that returns an interpolated string fails",
    'import util\nname = "a"\nfor i in 0..2\n  name = util.describe(i)\nprintln(name)\n', 1, "can't carry it on", util=True)
chk("an imported name that returns a literal passes",
    'import names (label) from util\nname = "a"\nfor i in 0..2\n  name = label(i)\nprintln(name)\n', 0, util=True)
chk("an imported name that returns an interpolated string fails",
    'import names (describe) from util\nname = "a"\nfor i in 0..2\n  name = describe(i)\nprintln(name)\n', 1, "can't carry it on", util=True)
chk("a call that relays a private interpolated string fails (nested resolution)",
    'import util\nname = "a"\nfor i in 0..2\n  name = util.relay(i)\nprintln(name)\n', 1, "can't carry it on", util=True)
chk("a daemon that rebinds a name to the builtin set copy fails (temps stack)",
    'xs = List(0, 0)\ndaemon\n  xs = set(xs, 0, 1)\n  sleep(1ms)\n', 1, "temps")
chk("a set copy handed out by break is exempt",
    'xs = List(0, 0)\nfor i in 0..2\n  in xs\n  xs = set(xs, i, i)\n  break(xs)\nelse\n  xs\nprintln(xs)\n', 0)
chk("a daemon that grows a list by rebinding it fails (C3, lists)",
    'xs = List(0)\ndaemon\n  xs = xs + List(1)\n  sleep(1ms)\n', 1, "can't grow `xs`")
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
