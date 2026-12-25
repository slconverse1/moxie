"""Operations on a DLList give a DLList, with the focus where the spec says: + , *, set, remove and remove_at.
Each result is read with focus(...) in a function that takes a DLList, so the checker and the run must both agree.
Run: python3 tests/run_dllist_ops.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HEAD = '''fn show(xs DLList[Int]) String
  when focus(xs)
    Ok(a) -> "focus ${a}"
    Err(e) -> "no focus"

'''

def run(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr

CASES = [
    ("+ keeps the DLList and its focus", "d = DLList(1, 2, 3)\nprintln(show(d + 4))\n", 0, "focus 1"),
    ("+ of two DLLists is a DLList", "d = DLList(1, 2)\nprintln(show(d + DLList(3)))\n", 0, "focus 1"),
    ("* keeps the DLList and its focus", "d = DLList(1, 2, 3)\nprintln(show(d * 2))\n", 0, "focus 1"),
    ("+ on an empty DLList gives it a focus", "d = DLList[Int][2]()\nprintln(show(d + 5))\n", 0, "focus 5"),
    ("+ past a declared capacity is an error", "d = DLList[Int][4](1, 2, 3)\nprintln(show(d + DLList(4, 5)))\n", 1, "DLList capacity 4 exceeded"),
    ("set keeps the focus where it was", "d = DLList(1, 2, 3)\nprintln(show(set(d, 1, 9)))\n", 0, "focus 1"),
    ("set on the focus replaces it", "d = DLList(1, 2, 3)\nprintln(show(set(d, 0, 9)))\n", 0, "focus 9"),
    ("remove before the focus keeps the focus", "d = DLList(1, 2, 3)\nd2 = move_right(d)\n"
     "when d2\n  Ok(a) -> println(show(remove(a, 1)))\n  Err(e) -> println(e.message)\n", 0, "focus 2"),
    ("remove_at of the focus moves it to the right neighbour", "d = DLList(1, 2, 3)\nprintln(show(remove_at(d, 0)))\n", 0, "focus 2"),
    ("remove_at of the last item at the right end moves the focus left", "d = DLList(1, 2, 3)\nd2 = move_right(d)\n"
     "when d2\n  Ok(a) -> println(show(remove_at(a, 2)))\n  Err(e) -> println(e.message)\n", 0, "focus 2"),
    ("removing the only item leaves an empty DLList", "d = DLList(1)\nprintln(show(remove_at(d, 0)))\n", 0, "no focus"),
    ("remove_at gives back the items in order", "d = DLList(1, 2, 3)\nprintln(remove_at(d, 1))\n", 0, "List(1, 3)"),
]

bad = 0
for name, src, want_code, want_text in CASES:
    code, out = run(HEAD + src)
    ok = code == want_code and want_text in out
    bad += 0 if ok else 1
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        print(out)
print("dllist ops checks bad", bad)
sys.exit(1 if bad else 0)
