"""`moxie check --report` (GC off): each rebinding update is in place, or copies with the reasons the spec lists."""
import os, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(__file__), "..")
SRC = ("fn bump(a Array[Int]) Array[Int]\n  a = set(a, 0, 1)\n  a = set(a, 1, 2)\n  a\n\n"
       "fn main2() Int\n  z Array[Int][3] = fill(0)\n  z = set(z, 0, 5)\n  b = z\n  z = set(z, 1, 6)\n"
       "  z = set(z, 2, z(0))\n  println(z)\n  println(b)\n  0\n\n"
       "fn loc() Int\n  q List[Int][3] = List[Int][3](1, 2, 3)\n  q = remove(q, 2)\n  0\n\n"
       "fn push(l List[Int][8], x Int) List[Int][8]\n  l = l + 1\n  l = l + x\n  l\n")
WANT = {
    "parameter": "copies: 'a' is a parameter",
    "in place": "in place for an Array (not a shaped one), a List (unless another version shares its buffer), or a Dict; a Set or a DLList copies: z = set(z, ...)",
    "shared": "copies: 'z' was shared earlier (line 9)",
    "reads": "the index or the value reads the array",
    "list append": "in place: l = l + x",
    "remove copies for a List": "a List, an Array or a DLList copies: q = remove(q, ...)",
}
def run(gc):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "Moxie.toml"), "w") as f:
        f.write('name = "r"\nentry = "main.mxi"\nmode = "%s"\n' % ("gc-on" if gc else "gc-off"))
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(SRC)
    return subprocess.run([sys.executable, "-m", "moxie", "check", "--report", "main.mxi"], cwd=d,
                          capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=os.path.abspath(root))).stdout
bad = 0
out = run(gc=False)
for name, text in WANT.items():
    ok = text in out
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + f"gc off: {name}")
out_on = run(gc=True)
ok = "GC is on" in out_on
bad += 0 if ok else 1
print(("ok    " if ok else "FAIL  ") + "gc on: nothing to copy")
print("inplace report checks bad", bad)
sys.exit(1 if bad else 0)
