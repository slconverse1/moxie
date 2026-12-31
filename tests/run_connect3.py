"""session.connect3[P]() makes one Role per role of protocol P, wired pairwise; session.Role[P, R] names a role's type.  Run: python3 tests/run_connect3.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
PAY = "import session\nprotocol Pay(Buyer, Seller, Bank)\n  Buyer -> Seller: Int\n  Seller -> Bank: Int\n  Bank -> Buyer: Int\n"
BUYER = "session.Role[Pay, Buyer, session.SendTo[Seller, Int, session.RecvFrom[Bank, Int, session.End]]]"
SELLER = "session.Role[Pay, Seller, session.RecvFrom[Buyer, Int, session.SendTo[Bank, Int, session.End]]]"
CASES = [
 ("Buyer's first wire reaches Seller", PAY + "b, s, k = session.connect3[Pay]()\nwire_send(b.a, 5)\nprintln(wire_recv(s.a))\n", True, "Ok(5)"),
 ("Buyer's second wire reaches Bank", PAY + "b, s, k = session.connect3[Pay]()\nwire_send(b.b, 6)\nprintln(wire_recv(k.a))\n", True, "Ok(6)"),
 ("Bank's second wire reaches Seller", PAY + "b, s, k = session.connect3[Pay]()\nwire_send(k.b, 7)\nprintln(wire_recv(s.b))\n", True, "Ok(7)"),
 ("a role can be annotated with its type", PAY + "b, s, k = session.connect3[Pay]()\nx " + BUYER + " = b\nprintln(\"typed\")\n", True, "typed"),
 ("a Buyer role is not a Seller role", PAY + "b, s, k = session.connect3[Pay]()\ny " + SELLER + " = b\n", False, "expected `session.Role[Pay, Seller"),
 ("an unknown role is refused", PAY + "y session.Role[Pay, Nope, session.End] = 1\n", False, "`Nope` is not a role of `Pay`"),
 ("a name that is not a protocol is refused", PAY + "b, s, k = session.connect3[Int]()\n", False, "takes a protocol"),
 ("Role takes a protocol and a role", PAY + "y session.Role[Pay, Buyer] = 1\n", False, "takes a protocol, a role and the steps left"),
]
for name, src, ok_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == ok_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
