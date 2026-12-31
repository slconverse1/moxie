"""Choices in three-party protocols: the chooser decides with a label, the other roles offer and match on a generated enum.
Run: python3 tests/run_choice_steps.py"""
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

fn buyer(b session.Role[Pay, Buyer, session.SendTo[Seller, Int, session.Offer[Bank, k1, ok, session.End, no, session.RecvFrom[Bank, Int, session.End]]]]) Result[Int, Error]
  b2 = session.send_to[Seller](b, 7)?
  when session.offer[Bank](b2)?
    ok(r3) ->
      session.finish_role(r3)
      Ok(0)
    no(r3) ->
      (v, r4) = session.recv_from[Bank](r3)?
      session.finish_role(r4)
      Ok(v)

fiber fn seller(s session.Role[Pay, Seller, session.RecvFrom[Buyer, Int, session.Offer[Bank, k1, ok, session.RecvFrom[Bank, Int, session.End], no, session.End]]]) Result[Unit, Error]
  (v, s2) = session.recv_from[Buyer](s)?
  when session.offer[Bank](s2)?
    ok(s3) ->
      (w, s4) = session.recv_from[Bank](s3)?
      Ok(session.finish_role(s4))
    no(s3) -> Ok(session.finish_role(s3))

fiber fn bank(k session.Role[Pay, Bank, session.Decide[k1, ok, session.SendTo[Seller, Int, session.End], no, session.SendTo[Buyer, Int, session.End]]]) Result[Unit, Error]
"""
RUN = """
b, s, k = session.connect3[Pay]()
\\go seller(move s)
\\go bank(move k)
println(buyer(move b))
"""
def bank(label, to, val):
    return f"  k2 = session.decide[{label}](k)?\n  k3 = session.send_to[{to}](k2, {val})?\n  Ok(session.finish_role(k3))\n"
CASES = [
 ("the ok branch: Buyer gets Ok(0), and Seller receives the value", HEAD + bank("ok", "Seller", 9) + RUN, True, "Ok(0)"),
 ("the no branch: Buyer receives the value from Bank", HEAD + bank("no", "Buyer", 5) + RUN, True, "Ok(5)"),
 ("a label the choice does not have is refused", HEAD + "  k2 = session.decide[maybe](k)?\n  Ok(session.finish_role(k2))\n", False, "is not a branch of this choice"),
 ("a match that leaves out a case is refused", HEAD.replace("    no(r3) ->\n      (v, r4) = session.recv_from[Bank](r3)?\n      session.finish_role(r4)\n      Ok(v)\n", "") + bank("ok", "Seller", 9) + RUN, False, "does not cover"),
]
for name, src, ok_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == ok_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
