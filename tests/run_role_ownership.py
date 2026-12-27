"""Each role of a three-party protocol is one owned value: a role that is used up cannot be used again, a role
can't stand in for another role, and a role dropped before its protocol ends is refused.
Run: python3 tests/run_role_ownership.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
HEAD = """import session
protocol Pay(Buyer, Seller, Bank)
  Buyer -> Seller: Int
  Bank decides
    ok
      Bank -> Seller: Int
    no
      Bank -> Buyer: Int

"""
BUYER = """fn buyer(b session.Role[Pay, Buyer, session.SendTo[Seller, Int, session.End]]) Result[Unit, Error]
  b2 = session.send_to[Seller](b, 7)?
  Ok(session.finish_role(b2))

"""
SELLER = """fn seller(s session.Role[Pay, Seller, session.RecvFrom[Buyer, Int, session.End]]) Result[Unit, Error]
  (v, s2) = session.recv_from[Buyer](s)?
  Ok(session.finish_role(s2))

"""
CASES = [
 ("a role used by a step can't be used again",
  HEAD + "fn buyer(b session.Role[Pay, Buyer, session.SendTo[Seller, Int, session.End]]) Result[Unit, Error]\n  b2 = session.send_to[Seller](b, 7)?\n  b3 = session.send_to[Seller](b, 8)?\n  Ok(session.finish_role(b3))\n",
  "use of moved value `b`"),
 ("the seller's role can't stand in for the buyer's",
  HEAD + BUYER + "fn bad(s session.Role[Pay, Seller, session.End]) Result[Unit, Error]\n  buyer(s)\n",
  "mismatched types"),
 ("a seller's role dropped before its protocol ends is refused",
  HEAD + BUYER + "fn seller(s session.Role[Pay, Seller, session.RecvFrom[Buyer, Int, session.End]]) Result[Unit, Error]\n  (v, s2) = session.recv_from[Buyer](s)?\n  Ok(())\n",
  "is never finished"),
 ("a bank's choice can't be made twice with the same role",
  HEAD + "fn bank(k session.Role[Pay, Bank, session.Decide[k1, ok, session.End, no, session.End]]) Result[Unit, Error]\n  k2 = session.decide[ok](k)?\n  k3 = session.decide[no](k)?\n  Ok(session.finish_role(k3))\n",
  "use of moved value `k`"),
]
for name, src, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = r.returncode != 0 and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
