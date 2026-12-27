"""Projection of three-party protocols to each role's local view (moxie/protocol.py).  Run: python3 tests/run_protocol_views.py"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie.parser import parse_program
from moxie.protocol import views
fails = []

def decl(src):
    prog = parse_program(src)
    return [s for s in prog.stmts if s.__class__.__name__ == "ProtocolDecl"][0]

def shape(view):
    """The local view as plain tuples: sends and receives as (kind, peer); choices with their branches."""
    out = []
    for a in view:
        if a[0] in ("send", "recv"):
            out.append((a[0], a[1]))
        elif a[0] == "select":
            out.append(("select", tuple(a[1]), [(lab, shape(acts)) for lab, acts in a[2]]))
        elif a[0] == "offer":
            out.append(("offer", a[1], [(lab, shape(acts)) for lab, acts in a[2]]))
    return out

TESTS = [
 ("a sequence projects each role's steps in order",
  "protocol Ring(A, B, C)\n  A -> B: Int\n  B -> C: Int\n  C -> A: Int\n",
  {"A": [("send", "B"), ("recv", "C")],
   "B": [("recv", "A"), ("send", "C")],
   "C": [("recv", "B"), ("send", "A")]}),
 ("a choice: the chooser selects, the others offer and follow the label",
  "protocol Pay(Buyer, Seller, Bank)\n  Buyer -> Seller: Int\n  Bank decides\n    ok\n      Bank -> Seller: Int\n    no\n      Bank -> Buyer: Int\n",
  {"Buyer": [("send", "Seller"), ("offer", "Bank", [("ok", []), ("no", [("recv", "Bank")])])],
   "Seller": [("recv", "Buyer"), ("offer", "Bank", [("ok", [("recv", "Bank")]), ("no", [])])],
   "Bank": [("select", ("Buyer", "Seller"), [("ok", [("send", "Seller")]), ("no", [("send", "Buyer")])])]}),
 ("a role outside a branch still follows its label",
  "protocol Two(A, B, C)\n  A decides\n    x\n      B -> C: Int\n    y\n      C -> B: Int\n",
  {"A": [("select", ("B", "C"), [("x", []), ("y", [])])],
   "B": [("offer", "A", [("x", [("send", "C")]), ("y", [("recv", "C")])])],
   "C": [("offer", "A", [("x", [("recv", "B")]), ("y", [("send", "B")])])]}),
]
for name, src, want in TESTS:
    got = {r: shape(v) for r, v in views(decl(src)).items()}
    ok = got == want
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n        got  {got}\n        want {want}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
