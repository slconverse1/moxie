"""DLList: a List with a focus. Printing, moves, edits, the empty DLList, and the type rules. Run: python3 tests/run_dllist.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr

FV = '''fn fv(r Result[Int, Error]) String
  when r
    Ok(a) -> "focus ${a}"
    Err(e) -> "failed: ${e.message}"

fn dv(r Result[DLList[Int], Error]) String
  when r
    Ok(a) -> "${a}"
    Err(e) -> "failed: ${e.message}"
'''

CASES = [
    ("a DLList prints like a List", 'println(DLList(1, 2, 3))\n', 0, "List(1, 2, 3)"),
    ("the focus of a new DLList is its first element", FV + 'println(fv(focus(DLList(1, 2, 3))))\n', 0, "focus 1"),
    ("move_right moves the focus to the right neighbour", FV + 'xs = DLList[Int][4](1, 2, 3)\nwhen move_right(xs)\n  Ok(a) -> println(fv(focus(a)))\n  Err(e) -> println(e.message)\n', 0, "focus 2"),
    ("move_left moves the focus to the left neighbour", FV + 'xs = DLList[Int][4](1, 2, 3)\nwhen move_right(xs)\n  Ok(a) -> when move_left(a)\n    Ok(b) -> println(fv(focus(b)))\n    Err(e) -> println(e.message)\n  Err(e) -> println(e.message)\n', 0, "focus 1"),
    ("move_right at the right end fails", FV + 'xs = DLList[Int][4](1, 2)\nwhen move_right(xs)\n  Ok(a) -> when move_right(a)\n    Ok(b) -> println(fv(focus(b)))\n    Err(e) -> println(e.message)\n  Err(e) -> println(e.message)\n', 0, "already at the right end"),
    ("move_left at the left end fails", FV + 'xs = DLList[Int][4](1, 2)\nwhen move_left(xs)\n  Ok(a) -> println(fv(focus(a)))\n  Err(e) -> println(e.message)\n', 0, "already at the left end"),
    ("replace_focus replaces the focus", FV + 'println(dv(replace_focus(DLList[Int][3](1, 2), 9)))\n', 0, "List(9, 2)"),
    ("put on a DLList is the List put: it appends", 'println(put(DLList[Int][3](1, 2), 9))\n', 0, "List(1, 2, 9)"),
    ("insert_before puts an element left of the focus", FV + 'println(dv(insert_before(DLList[Int][4](1, 2), 0)))\n', 0, "List(0, 1, 2)"),
    ("insert_after puts an element right of the focus", FV + 'println(dv(insert_after(DLList[Int][4](1, 2), 5)))\n', 0, "List(1, 5, 2)"),
    ("a full DLList refuses an insert", FV + 'println(dv(insert_before(DLList(1, 2), 0)))\n', 0, "failed: DLList is full"),
    ("remove_focus returns the removed element and the rest", 'when remove_focus(DLList[Int][3](1, 2, 3))\n  Ok(t) -> println(t)\n  Err(e) -> println(e.message)\n', 0, "(1, List(2, 3))"),
    ("remove_focus moves to the right neighbour when there is one", 'when remove_focus(DLList[Int][3](1, 2))\n  Ok(t) -> println(t)\n  Err(e) -> println(e.message)\n', 0, "(1, List(2))"),
    ("remove_focus moves to the left neighbour at the right end", 'xs = DLList[Int][3](1, 2)\nwhen move_right(xs)\n  Ok(a) -> when remove_focus(a)\n    Ok(t) -> println(t)\n    Err(e) -> println(e.message)\n  Err(e) -> println(e.message)\n', 0, "(2, List(1))"),
    ("an empty DLList has no focus", FV + 'e = DLList[Int][2]()\nprintln(fv(focus(e)))\n', 0, "failed: the DLList is empty, so it has no focus"),
    ("insert into an empty DLList makes the new element the focus", FV + 'println(dv(insert_after(DLList[Int][2](), 7)))\n', 0, "List(7)"),
    ("a List is refused where a DLList is declared", 'zs DLList[Int] = List(1)\nprintln(zs)\n', 2, "expected `DLList[Int]`, found `List[Int]`"),
    ("a type error names DLList", 'xs = DLList(1, 2)\nys Int = xs\n', 2, "found `DLList[Int]`"),
    ("a DLList takes the methods an interface gives a List", 'interface Total\n  fn total(self) Int\n\nimpl Total for List[Int]\n  override fn total(self) Int\n    sum(self)\n\nprintln(DLList(1, 2, 3).total())\n', 0, "6"),
    ("a List is refused where a DLList parameter is expected", 'fn f(xs DLList[Int]) Int\n  len(xs)\n\nprintln(f(List(1, 2)))\n', 2, "expected `DLList[Int]`, found `List[Int]`"),
    ("List plus List is a List", 'println(List(1, 2) + List(3))\n', 0, "List(1, 2, 3)"),
    ("DLList plus DLList is a plain List", 'println(DLList(1, 2) + DLList(3))\n', 0, "List(1, 2, 3)"),
    ("List plus List is typed, so an Int declaration is refused", 'y Int = List(1, 2) + List(3)\n', 2, "expected `Int`, found `List[Int]`"),
    ("List plus List of another element type is refused", 'm = List(1) + List("a")\n', 2, "cannot add a `String` to a `List[Int]`"),
    ("a DLList keeps its focus through a List-typed parameter", 'fn walk(xs DLList[Int]) DLList[Int]\n  when move_right(xs)\n    Ok(next) -> walk(next)\n    Err(_) -> xs\n\nprintln(walk(DLList(1, 2, 3)))\n', 0, "List(1, 2, 3)"),
    ("an Int put into a Float DLList is stored as a Float", 'fn fl(xs DLList[Float]) DLList[Float]\n  xs\n\nxs = fl(DLList[Float][4](1.5, 2.5))\nwhen insert_before(xs, 3)\n  Ok(a) -> println(a)\n  Err(e) -> println(e.message)\n', 0, "List(3.0, 1.5, 2.5)"),
    ("remove_at on a DLList gives a List without that element", 'println(remove_at(DLList(1, 2, 3, 4), 1))\n', 0, "List(1, 3, 4)"),
    ("remove on a DLList gives a List without that value", 'println(remove(DLList(1, 2, 3), 2))\n', 0, "List(1, 3)"),
    ("remove_at on a DLList is typed as a List", 'println(focus(remove_at(DLList(1, 2), 0)))\n', 2, "can't take"),
    ("remove_at out of range on a DLList aborts", 'println(remove_at(DLList(1, 2), 5))\n', 1, "index 5 out of range"),
    ("the focus operations refuse a plain List", 'println(focus(List(1, 2)))\n', 2, "can't take"),
]

def main():
    bad = 0
    for name, src, rc, want in CASES:
        got_rc, out = run(src)
        ok = got_rc == rc and want in out
        if not ok:
            bad += 1
            print(f"FAIL {name}: rc {got_rc} (want {rc}), output {out.strip()[:300]!r}")
    print(f"{len(CASES) - bad} of {len(CASES)} DLList checks passed")
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
