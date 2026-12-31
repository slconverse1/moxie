"""Deadlock and lost-message checks on protocol projections (moxie/protocol.py problems).  Run: python3 tests/run_protocol_stuck.py"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie.parser import parse_program
from moxie.protocol import views, problems
fails = []
R = ("A", "B", "C")

def check(name, got_fn, want_word):
    got = got_fn()
    ok = (not want_word and got == []) or (want_word and any(want_word in m for m in got))
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> {got}"))
    if not ok: fails.append(name)

PAY = "protocol Pay(Buyer, Seller, Bank)\n  Buyer -> Seller: Int\n  Bank decides\n    ok\n      Bank -> Seller: Int\n    no\n      Bank -> Buyer: Int\n"
pd = [s for s in parse_program(PAY).stmts if s.__class__.__name__ == "ProtocolDecl"][0]
check("a sound protocol has no problems", lambda: problems(views(pd), pd.roles), None)
check("two roles waiting for each other are a deadlock",
      lambda: problems({"A": [("recv", "B", "Int"), ("send", "B", "Int")], "B": [("recv", "A", "Int"), ("send", "A", "Int")], "C": []}, R),
      "wait on each other")
check("a sent message nobody receives is lost",
      lambda: problems({"A": [("send", "B", "Int")], "B": [], "C": []}, R), "never received")
check("a receive of another type is a mismatch",
      lambda: problems({"A": [("send", "B", "Int")], "B": [("recv", "A", "Bool")], "C": []}, R), "expects Bool")
# a choice whose 'no' branch leaves B waiting: the problem names the branch taken
CHOICE = {
 "A": [("select", ("B", "C"), [("ok", [("send", "B", "Int")]), ("no", [])], (0,))],
 "B": [("offer", "A", [("ok", [("recv", "A", "Int")]), ("no", [("recv", "A", "Int")])], (0,))],
 "C": [("offer", "A", [("ok", []), ("no", [])], (0,))],
}
check("a branch that leaves a role waiting is reported with its choice",
      lambda: problems(CHOICE, R), "choice (0,) takes no")
