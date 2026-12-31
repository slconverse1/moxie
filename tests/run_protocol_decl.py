"""protocol declarations: a three-role header, steps between header roles, choices by a header role with distinct labels, and known message types.  Run: python3 tests/run_protocol_decl.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
OK = "protocol Pay(Buyer, Seller, Bank)\n  Buyer -> Seller: Int\n  Bank decides\n    ok\n      Bank -> Seller: Int\n    no\n      Bank -> Buyer: Int\n\nprintln(\"parsed\")\n"
CASES = [
 ("a valid three-role protocol with a choice is accepted", OK, True, "parsed"),
 ("a protocol with two roles is refused", "protocol Bad(A, B)\n  A -> B: Int\n\nprintln(1)\n", False, "exactly three roles"),
 ("a protocol with four roles is refused", "protocol Bad(A, B, C, D)\n  A -> B: Int\n\nprintln(1)\n", False, "exactly three roles"),
 ("a role named twice is refused", "protocol Bad(A, A, C)\n  A -> C: Int\n\nprintln(1)\n", False, "named twice"),
 ("a message to oneself is refused", "protocol Bad(A, B, C)\n  A -> A: Int\n\nprintln(1)\n", False, "sends to itself"),
 ("a step naming a role outside the header is refused", "protocol Bad(A, B, C)\n  A -> D: Int\n\nprintln(1)\n", False, "is not a role"),
 ("a chooser outside the header is refused", "protocol Bad(A, B, C)\n  Q decides\n    x\n      A -> B: Int\n\nprintln(1)\n", False, "can't decide"),
 ("a repeated branch label is refused", "protocol Bad(A, B, C)\n  A decides\n    x\n      A -> B: Int\n    x\n      A -> C: Int\n\nprintln(1)\n", False, "written twice"),
 ("an unknown message type is refused", "protocol Bad(A, B, C)\n  A -> B: Nope\n\nprintln(1)\n", False, "unknown type `Nope`"),
 ("an endpoint message type is refused", "import session\nprotocol Bad(A, B, C)\n  A -> B: session.Endpoint[session.End]\n\nprintln(1)\n", False, "can't be sent in a protocol"),
 ("a branch with no steps is refused", "protocol Bad(A, B, C)\n  A decides\n    x\n    y\n      A -> B: Int\n\nprintln(1)\n", False, "expected an indented block"),
 ("protocol stays usable as a name elsewhere", "protocol = 3\nprintln(protocol + 1)\n", True, "4"),
]
for name, src, ok_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == ok_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
