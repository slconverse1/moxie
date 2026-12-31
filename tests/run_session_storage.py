"""session endpoints are not stored in tuple fields, collections, Some, or a bound or passed tuple; returning them stays allowed.  Run: python3 tests/run_session_storage.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
TYPE = "import session\ntype Ping = session.Send[Int, session.End]\n"
HEAD = TYPE + "c, s = session.connect[Ping]()\n"
CASES = [
 ("a tuple field refuses an endpoint", "tuple Holder\n  e session.Endpoint[Ping]\n" + HEAD + "h = Holder(e: c)\n", False, "can't be stored in `Holder`"),
 ("a List refuses an endpoint", HEAD + "xs = List(c)\n", False, "can't be stored in `List`"),
 ("Some refuses an endpoint", HEAD + "o = Some(c)\n", False, "can't be stored in `Some`"),
 ("a bound tuple refuses an endpoint", HEAD + "t = (c, 1)\n", False, "can't be bound inside a tuple"),
 ("a tuple passed to a function refuses an endpoint", TYPE + "fn take(t (session.Endpoint[Ping], Int)) Int\n  1\n" + "c, s = session.connect[Ping]()\nprintln(take((c, 1)))\n", False, "can't be passed inside a tuple"),
 ("an endpoint can be passed to a function that finishes it", TYPE + "fn send_one(e session.Endpoint[Ping]) Result[Unit, Error]\n  Ok(session.finish(session.send(e, 1)?))\nfn recv_one(e session.Endpoint[session.Peer[Ping]]) Result[Int, Error]\n  (n, e2) = session.recv(e)?\n  session.finish(e2)\n  Ok(n)\n" + "c, s = session.connect[Ping]()\nprintln(send_one(c).is_ok())\nprintln(recv_one(s).is_ok())\n", True, "true\ntrue"),
 ("an endpoint can be returned in a tuple", TYPE + "fn pair(e session.Endpoint[Ping]) Result[(Int, session.Endpoint[Ping]), Error]\n  Ok((1, e))\n" + "c, s = session.connect[Ping]()\nprintln(pair(c).is_ok())\n", True, "true"),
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
