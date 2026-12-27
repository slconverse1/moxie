"""Role steps of a three-party conversation (no choices yet): send_to and recv_from follow the role's protocol, and a role must be
finished.  Run: python3 tests/run_role_steps.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
BASE = "import session\nprotocol Ring(A, B, C)\n  A -> B: Int\n  B -> C: Int\n  C -> A: Int\n\n"
R_A = "fn f(r session.Role[Ring, A, session.SendTo[B, Int, session.RecvFrom[C, Int, session.End]]]) Result[Int, Error]\n"
RUN = """fiber fn run_b(r session.Role[Ring, B, session.RecvFrom[A, Int, session.SendTo[C, Int, session.End]]]) Result[Unit, Error]
  (v, r2) = session.recv_from[A](r)?
  r3 = session.send_to[C](r2, v + 1)?
  Ok(session.finish_role(r3))

fiber fn run_c(r session.Role[Ring, C, session.RecvFrom[B, Int, session.SendTo[A, Int, session.End]]]) Result[Unit, Error]
  (v, r2) = session.recv_from[B](r)?
  r3 = session.send_to[A](r2, v * 10)?
  Ok(session.finish_role(r3))

fn run_a(r session.Role[Ring, A, session.SendTo[B, Int, session.RecvFrom[C, Int, session.End]]]) Result[Int, Error]
  r2 = session.send_to[B](r, 1)?
  (v, r3) = session.recv_from[C](r2)?
  session.finish_role(r3)
  Ok(v)

a, b, c = session.connect3[Ring]()
\\go run_b(move b)
\\go run_c(move c)
println(run_a(move a))
"""
CASES = [
 ("the ring runs, one step at a time, with fibers", BASE + RUN, True, "Ok(20)"),
 ("a send to the wrong peer is refused", BASE + R_A + "  r2 = session.send_to[C](r, 1)?\n  Ok(1)\n", False, "does not match this role's next step"),
 ("a value of the wrong type is refused", BASE + R_A + "  r2 = session.send_to[B](r, \"x\")?\n  Ok(1)\n", False, "mismatched types"),
 ("a receive before the send is refused", BASE + R_A + "  (v, r2) = session.recv_from[C](r)?\n  Ok(v)\n", False, "is not this role's next step"),
 ("reusing a role after a step is refused", BASE + R_A + "  r2 = session.send_to[B](r, 1)?\n  r3 = session.send_to[B](r, 2)?\n  Ok(1)\n", False, "use of moved value `r`"),
 ("a role dropped with steps left is refused", BASE + R_A + "  r2 = session.send_to[B](r, 1)?\n  Ok(1)\n", False, "dropped before its protocol is finished"),
 ("finishing a role with steps left is refused", BASE + R_A + "  session.finish_role(r)\n  Ok(1)\n", False, "still has steps to take"),
 ("a protocol with a choice has no role steps yet", "import session\nprotocol Pay(B, S, K)\n  K decides\n    ok\n      K -> S: Int\n    no\n      K -> B: Int\n\nb, s, k = session.connect3[Pay]()\n", False, "has a choice"),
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
