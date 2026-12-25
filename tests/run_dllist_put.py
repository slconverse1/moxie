"""put on a DLList gives a DLList, with the focus kept: with GC on the result is the DLList; with GC off it is Ok(DLList).
Run: python3 tests/run_dllist_put.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ON = '''fn show(xs DLList[Int]) Int
  when focus(xs)
    Ok(a) -> a
    Err(e) -> 0

d = DLList(1, 2)
println(show(put(d, 3)))
'''
OFF = '''fn show(r Result[DLList[Int], Error]) Int
  when r
    Ok(d) -> when focus(d)
      Ok(a) -> a
      Err(e) -> 0
    Err(e) -> 0

d = DLList[Int][3](1, 2)
println(show(put(d, 3)))
println(show(put(d, 4)))
'''

def run(src, gc_off):
    d = tempfile.mkdtemp()
    if gc_off:
        with open(os.path.join(d, "Moxie.toml"), "w") as f:
            f.write('name = "p"\nentry = "main.mxi"\nmode = "gc-off"\n')
    with open(os.path.join(d, "main.mxi"), "w") as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", "main.mxi"], cwd=d, capture_output=True, text=True,
                       timeout=120, env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr

CASES = [
    ("GC on: put keeps the DLList and its focus", ON, False, 0, "1"),
    ("GC off: put gives Ok(DLList) with the focus kept", OFF, True, 0, "1\n1"),
]
bad = 0
for name, src, gc_off, want_code, want_text in CASES:
    code, out = run(src, gc_off)
    ok = code == want_code and out.strip() == want_text
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        print(out)
print("dllist put checks bad", bad)
sys.exit(1 if bad else 0)
