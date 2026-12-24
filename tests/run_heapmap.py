"""With GC on and a heap limit, persistent Dicts and Sets count against the heap, like Lists and Arrays."""
import os, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(__file__), "..")
BIG = ("m = Dict()\nm = for i in 0..40000\n  in m\n  m = put(m, i, i)\nelse\n  m\nprintln(len(m))\n")
SMALL = ("m = Dict()\nm = for i in 0..20\n  in m\n  m = put(m, i, i)\nelse\n  m\nprintln(len(m))\n")
BIG_SET = ("s = Set()\ns = for i in 0..40000\n  in s\n  s = put(s, i)\nelse\n  s\nprintln(len(s))\n")
bad = 0
def run(src):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "Moxie.toml"), "w") as f:
        f.write('name = "h"\nentry = "main.mxi"\n[memory]\nheap = "64KiB"\n')
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(src)
    return subprocess.run([sys.executable, "-m", "moxie", "--gc", "run"], cwd=d, capture_output=True, text=True,
                          env=dict(os.environ, PYTHONPATH=os.path.abspath(root)))
for name, src, want_oom in [("big dict stops at the heap limit", BIG, True),
                            ("big set stops at the heap limit", BIG_SET, True),
                            ("small dict runs under the limit", SMALL, False)]:
    out = run(src)
    text = out.stdout + out.stderr
    good = ("out of memory" in text) if want_oom else (out.returncode == 0 and text.strip() == "21")
    bad += 0 if good else 1
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={out.returncode} {text[-160:]!r}"))
print("heapmap checks bad", bad)
sys.exit(1 if bad else 0)
