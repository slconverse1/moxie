"""A collection is not a Dict key or a Set element (it has no hash), and a declared tuple used as a key in a Dict literal must derive
hash. Valid keys still work. Run: python3 tests/run_collection_keys.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = "tuple P deriving eq, hash\n  x Int\n\n"
CASES = [
 ("a List as a Set element type", "s = Set[List[Int]]()\nprintln(len(s))\n", 2, "a `List` is used as a Set element"),
 ("a List as a Dict key type in a parameter", "fn f(d Dict[List[Int], Int]) Int\n  len(d)\n\nprintln(f(Dict()))\n", 2, "a `List` is used as a Dict key"),
 ("a List as a Dict key in a literal", "d = Dict(List(1) -> 2)\nprintln(len(d))\n", 2, "a `List` is used as a Dict key"),
 ("a tuple without hash as a Dict key in a literal", "tuple Q\n  x Int\n\nd = Dict(Q(1) -> 2)\nprintln(len(d))\n", 2, "`Q` is used as a Dict key"),
 ("a tuple with hash as a Dict key in a literal", P + "d = Dict(P(1) -> 2)\nprintln(d.get(P(1)))\n", 0, "Ok(2)"),
 ("a non-hashable tuple key through put on an empty Dict", "tuple Q\n  x Int\n\nd = Dict()\nd.put(Q(1), 2)\nprintln(len(d))\n", 2, "`Q` is used as a Dict key"),
 ("a List key through put on an empty Dict", "d = Dict()\nd.put(List(1), 2)\nprintln(len(d))\n", 2, "a `List` is used as a Dict key"),
 ("a derived-hash tuple key through put on an empty Dict", "tuple Q deriving eq, hash\n  x Int\n\nd = Dict()\nd.put(Q(1), 2)\nprintln(len(d))\n", 0, "0"),
 ("an integer key and a string key", "d = Dict(1 -> \"a\")\ne = Set(\"x\")\nprintln(len(d) + len(e))\n", 0, "2"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
