"""`when` over Bin arms is checked by byte length (spec section 10 binary patterns). An arm with a field-sized
`bytes(n)` run covers no length, so a `when` of such arms needs a `_` arm. Run: python3 tests/run_bin_length_cover.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def fn(arms):
    return "fn parse(p Array[Byte]) String\n  when p\n" + "".join(f"    {a}\n" for a in arms) + "\nprintln(parse(Bin(0: u8)))\n"
CASES = [
 ("size-dependent arm alone", fn(['Bin(n: u8, body: bytes(n)) -> "framed"']), 2, "does not cover length 0"),
 ("size-dependent arm, empty arm, no catch-all", fn(['Bin(n: u8, body: bytes(n)) -> "framed"', 'Bin() -> "empty"']), 2, "does not cover length 1"),
 ("size-dependent arm plus a wildcard arm", fn(['Bin(n: u8, body: bytes(n)) -> "framed"', '_ -> "other"']), 0, "framed"),
 ("empty, one-byte and rest arms cover every length", fn(['Bin() -> "empty"', 'Bin(a: u8, rest: bytes) -> "any"']), 0, "any"),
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
