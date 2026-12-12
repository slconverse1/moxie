"""Every tuple and enum must have a finite value: a recursion must be able to end, through an empty List or Dict, or a case with no payload.  Run: python3 tests/run_tuplecycle.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def check(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", "check", f.name], cwd=ROOT, capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr
CASES = [
 ("direct self-reference is an error", "tuple Loop(value Int, next Loop)\nprintln(1)\n", False, "`tuple Loop` has no finite value"),
 ("through another tuple is an error", "tuple A(b B)\ntuple B(a A)\nprintln(1)\n", False, "`tuple A` has no finite value"),
 ("enum tree is fine", "enum Tree\n  Leaf\n  Node(left Tree, value Int, right Tree)\nprintln(2)\n", True, None),
 ("a tuple reached again through an enum is fine when the enum has a leaf", "forward tuple Pair\nenum Tree\n  Leaf\n  Node(Pair)\ntuple Pair(l Tree, r Tree)\nprintln(4)\n", True, None),
 ("a rose tree through a list is fine", "tuple Rose(n Int, kids List[Rose])\nprintln(6)\n", True, None),
 ("a tuple holding a rose tree is fine", "tuple Rose(n Int, kids List[Rose])\ntuple Outer(r Rose, k Int)\nprintln(7)\n", True, None),
 ("an array of itself is an error", "tuple A(n Int, xs Array[A][2])\nprintln(8)\n", False, "`tuple A` has no finite value"),
 ("a dict of itself is fine", "tuple A(n Int, m Dict[String, A])\nprintln(10)\n", True, None),
 ("an enum with no ending is an error", "enum E\n  Node(E)\nprintln(9)\n", False, "`enum E` has no finite value"),
 ("a list of a tuple does not count as holding it", "forward tuple Pair\nenum Tree\n  Leaf\n  Node(List[Pair])\ntuple Pair(l Tree, r Tree)\nprintln(5)\n", True, None),
 ("tuple holding an enum is fine", "enum Tree\n  Leaf\n  Node(left Tree, value Int, right Tree)\ntuple Forest(trees Tree)\nprintln(3)\n", True, None),
]
fails = []
for name, src, ok, msg in CASES:
    rc, out = check(src)
    good = (rc == 0) if ok else (rc != 0 and msg in out)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={rc} {out.strip()[:200]!r}"))
    if not good:
        fails.append(name)
sys.exit(1 if fails else 0)
