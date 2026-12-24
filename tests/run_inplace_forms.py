"""GC off: updates of Dict and Set in place when nothing else holds the collection; aliased ones copy."""
import os, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(__file__), "..")
PROGRAMS = {
    "dict alias": ("d Dict[Int, Int][5] = Dict[Int, Int][5]()\nd = unwrap(put(d, 1, 10))\nb = d\n"
                   "d = unwrap(put(d, 2, 20))\nprintln(len(d))\nprintln(len(b))\n", "2\n1\n"),
    "dict set": ("d Dict[Int, Int][5] = Dict[Int, Int][5]()\nd = unwrap(put(d, 1, 10))\nd = set(d, 1, 11)\n"
                 "println(d(1))\n", "Ok(11)\n"),
    "dict remove": ("d Dict[Int, Int][5] = Dict[Int, Int][5]()\nd = unwrap(put(d, 1, 10))\nd = unwrap(put(d, 2, 20))\n"
                    "keep = List(d)\nd = remove(d, 1)\nprintln(len(d))\nprintln(len(keep(0)))\n", "1\n2\n"),
    "set put alias": ("s Set[Int][5] = Set[Int][5]()\ns = unwrap(put(s, 1))\nt = s\ns = unwrap(put(s, 2))\n"
                      "println(len(s))\nprintln(len(t))\n", "2\n1\n"),
    "set remove": ("s Set[Int][5] = Set[Int][5]()\ns = unwrap(put(s, 1))\ns = unwrap(put(s, 2))\ns = remove(s, 1)\n"
                   "println(s)\n", "Set(2)\n"),
    "dict full": ("d Dict[Int, Int][1] = Dict[Int, Int][1]()\nd = unwrap(put(d, 1, 10))\nd = unwrap(put(d, 2, 20))\n",
                  "unwrap of an Err"),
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
    ok = (got == want) if not want.startswith("unwrap") else (want in got)
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> {got[-200:]!r}"))
print("inplace forms checks bad", bad)
sys.exit(1 if bad else 0)
