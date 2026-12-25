"""GC off: `a = set(a, i, v)` on an Array writes in place only when nothing else holds the array.
Aliased arrays must keep their old contents; the results must be the same as with copying."""
import os, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(__file__), "..")
PROGRAMS = {
    "alias": ("a Array[Int][4] = fill(0)\na = set(a, 0, 1)\na = set(a, 1, 2)\nb = a\na = set(a, 2, 3)\n"
              "println(a)\nprintln(b)\n", "Array(1, 2, 3, 0)\nArray(1, 2, 0, 0)\n"),
    "alias_in_list": ("a Array[Int][3] = fill(0)\nkeep = List(a)\na = set(a, 0, 7)\nprintln(a)\nprintln(keep(0))\n",
                      "Array(7, 0, 0)\nArray(0, 0, 0)\n"),
    "index_uses_name": ("a Array[Int][3] = fill(0)\na = set(a, 0, 5)\na = set(a, a(0) - 4, 9)\nprintln(a)\n",
                        "Array(5, 9, 0)\n"),
    "loop": ("a Array[Int][50] = fill(0)\na = for i in 0..49\n  in a\n  a = set(a, i, i * 2)\nelse\n  a\nprintln(a(49))\n",
             "98\n"),
    "out_of_range": ("a Array[Int][2] = fill(0)\na = set(a, 5, 1)\nprintln(a)\n", "abort"),
}
bad = 0
for name, (src, want) in PROGRAMS.items():
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "Moxie.toml"), "w") as f:
        f.write('name = "t"\nentry = "main.mxi"\nmode = "gc-off"\n')
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(src)
    out = subprocess.run([sys.executable, "-m", "moxie", "run"], cwd=d, capture_output=True, text=True,
                         env=dict(os.environ, PYTHONPATH=os.path.abspath(root)))
    got = out.stdout + out.stderr
    ok = (got == want) if want != "abort" else ("out of range" in got)
    if not ok:
        bad += 1
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> {got[-200:]!r}"))
print("inplace checks bad", bad)
sys.exit(1 if bad else 0)
