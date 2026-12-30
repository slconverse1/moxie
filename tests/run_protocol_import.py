"""A protocol exported from a package can be used by the importing file, as `shop.Pay` (or under its alias),
and a protocol of the same name in the importing file is kept apart from it.
Run: python3 tests/run_protocol_import.py"""
import os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

PROTO = """protocol {name}(Buyer, Seller, Bank)
  Buyer -> Seller: Int
  Bank decides
    ok
      Bank -> Seller: Int
    no
      Bank -> Buyer: Int
"""
SHOP = "export " + PROTO.format(name="Pay")

def main_src(ref, local=False):
    """The buyer, seller and bank of `ref` (a protocol name as the file writes it); with `local`, the file also declares its own Pay."""
    decl = PROTO.format(name="Pay") + "\n" if local else ""
    return f"""import session
{decl}
fn buyer(b session.Role[{ref}, Buyer, session.SendTo[Seller, Int, session.Offer[Bank, k1, ok, session.End, no, session.RecvFrom[Bank, Int, session.End]]]]) Result[Int, Error]
  b2 = session.send_to[Seller](b, 7)?
  when session.offer[Bank](b2)?
    ok(r3) ->
      session.finish_role(r3)
      Ok(0)
    no(r3) ->
      (v, r4) = session.recv_from[Bank](r3)?
      session.finish_role(r4)
      Ok(v)

fiber fn seller(s session.Role[{ref}, Seller, session.RecvFrom[Buyer, Int, session.Offer[Bank, k1, ok, session.RecvFrom[Bank, Int, session.End], no, session.End]]]) Result[Unit, Error]
  (v, s2) = session.recv_from[Buyer](s)?
  when session.offer[Bank](s2)?
    ok(s3) ->
      (w, s4) = session.recv_from[Bank](s3)?
      Ok(session.finish_role(s4))
    no(s3) -> Ok(session.finish_role(s3))

fiber fn bank(k session.Role[{ref}, Bank, session.Decide[k1, ok, session.SendTo[Seller, Int, session.End], no, session.SendTo[Buyer, Int, session.End]]]) Result[Unit, Error]
  k2 = session.decide[ok](k)?
  k3 = session.send_to[Seller](k2, 9)?
  Ok(session.finish_role(k3))

b, s, k = session.connect3[{ref}]()
\\go seller(move s)
\\go bank(move k)
println(buyer(move b))
"""

def run(files, main, cmd="run"):
    d = tempfile.mkdtemp()
    try:
        for name, text in files.items():
            open(os.path.join(d, name), "w").write(text)
        p = os.path.join(d, "main.mxi")
        open(p, "w").write(main)
        r = subprocess.run([sys.executable, "-m", "moxie", cmd, p], cwd=d, capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=ROOT))
        return r.returncode, r.stdout + r.stderr
    finally:
        shutil.rmtree(d, ignore_errors=True)

USE_PKG = """
fn unused(b session.Role[shop.Pay, Buyer, session.End]) Result[Unit, Error]
  Ok(session.finish_role(b))
"""

CASES = [
 ("a protocol imported by its package name runs", {"shop.mxi": SHOP}, "import shop\n" + main_src("shop.Pay"), True, "Ok(0)"),
 ("a protocol imported under an alias runs", {"shop.mxi": SHOP}, "import shop as s\n" + main_src("s.Pay"), True, "Ok(0)"),
 ("a protocol named in an import list runs under its bare name", {"shop.mxi": SHOP}, "import names (Pay) from shop\n" + main_src("Pay"), True, "Ok(0)"),
 ("a protocol that is not exported is refused by name in an import list", {"shop.mxi": PROTO.format(name="Pay")}, "import names (Pay) from shop\n" + main_src("Pay"), False, "`Pay` is not in package shop"),
 ("a protocol that is not exported is not visible", {"shop.mxi": PROTO.format(name="Pay")}, "import shop\n" + main_src("shop.Pay"), False, "unknown type `shop.Pay`"),
 ("the importing file's own Pay is kept apart from the package's", {"shop.mxi": SHOP}, "import shop\n" + main_src("Pay", local=True) + USE_PKG, True, "Ok(0)"),
 ("a role of the file's own Pay is refused where shop.Pay is wanted", {"shop.mxi": SHOP}, "import session\nimport shop\n" + PROTO.format(name="Pay") + "\nfn f(b session.Role[Pay, Buyer, session.End]) Result[Unit, Error]\n  Ok(session.finish_role(b))\n\nfn g(b session.Role[shop.Pay, Buyer, session.End]) Result[Unit, Error]\n  f(b)\n\nprintln(1)\n", False, "expected `session.Role[Pay, Buyer, session.End]`, found `session.Role[shop.Pay, Buyer, session.End]`"),
]
for name, files, main, ok_want, word in CASES:
    rc, out = run(files, main, "run" if ok_want else "check")      # a refusal is checked by `check`, which prints every error
    ok = ((rc == 0) == ok_want) and word in out
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={rc} {out.strip()[:300]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
