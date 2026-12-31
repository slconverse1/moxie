"""A Set literal takes a spread Set: `Set(s*, 2)` adds its elements, and a spread of anything else is an error.  Run: python3 tests/run_setspread.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", f.name], cwd=ROOT, capture_output=True, timeout=60)
        rc, out = r.returncode, r.stdout.decode() + r.stderr.decode()
    except subprocess.TimeoutExpired:
        rc, out = -9, "TIMEOUT"
    os.unlink(f.name)
    return rc, out

fails = []
def chk(name, src, rc_want, *wants):
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and all(w in out for w in wants)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
        if not ok: fails.append(label)

chk("a Set spreads into a Set literal", 's Set[Int][4] = Set(1)\nt Set[Int][4] = Set(s*, 2)\nprintln(t)\nprintln(Set(t*, 3, 1))\n', 0, "Set(1, 2)\nSet(1, 2, 3)")
chk("the spread Set is not changed", 's Set[Int][4] = Set(1)\nt Set[Int][4] = Set(s*, 2)\nprintln(s)\n', 0, "Set(1)")
chk("spreading a non-Set is an error", 'n = 5\nprintln(Set(n*, 1))\n', 2, "spreads a `Set`")
chk("a List spreads into a List literal, unchanged", 'xs = List(1, 2)\nprintln(List(xs*, 3))\n', 0, "List(1, 2, 3)")
chk("put is gone for a Dict", 'd = Dict()\nd.put(1, 2)\n', 2, "`put` is gone")
chk("put is gone for a Set", 's Set[Int][4] = Set(1)\nt = put(s, 2)\n', 2, "`put` is gone")
chk("put is gone for a List", 'xs = List(1)\nxs = xs.put(2)\nprintln(xs)\n', 2, "`put` is gone")
chk("put is gone for a DLList", 'd = DLList(1)\nprintln(put(d, 2))\n', 2, "`put` is gone")
chk("+ appends to a List", 'xs = List(1)\nprintln(xs + 2)\n', 0, "List(1, 2)")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
