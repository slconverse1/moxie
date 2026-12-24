"""A Set iterates and prints in insertion order, in both modes; equality ignores order."""
import os, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(__file__), "..")
SRC = ("s = Set(3, 1, 2)\ns = put(s, 1)\ns = put(s, 9)\ns = remove(s, 3)\ns = put(s, 3)\nprintln(s)\n"
       "println(Set(1, 2) == Set(2, 1))\n")
SRC_OFF = ("s = Set[Int][10]()\ns = unwrap(put(s, 3))\ns = unwrap(put(s, 1))\ns = unwrap(put(s, 2))\ns = unwrap(put(s, 1))\n"
           "s = unwrap(put(s, 9))\ns = remove(s, 3)\ns = unwrap(put(s, 3))\nprintln(s)\nprintln(Set[Int][2](1, 2) == Set[Int][2](2, 1))\n")
WANT = "Set(1, 2, 9, 3)\ntrue\n"
bad = 0
for mode in ("gc-on", "gc-off"):
    d = tempfile.mkdtemp()
    if mode == "gc-off":
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('name = "t"\nentry = "main.mxi"\nmode = "gc-off"\n')
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(SRC if mode == "gc-on" else SRC_OFF)
    out = subprocess.run([sys.executable, "-m", "moxie", "run"] + (["--gc"] if mode == "gc-on" else []), cwd=d,
                         capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=os.path.abspath(root)))
    ok = out.stdout == WANT
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + mode + ("" if ok else f"  -> {(out.stdout + out.stderr)[-200:]!r}"))
print("setorder checks bad", bad)
sys.exit(1 if bad else 0)
