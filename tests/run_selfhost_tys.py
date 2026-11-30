"""The type unifier's first slice written in moxie (moxie/selfhost/tys.mxi) gives the same join as moxie/tys.py for every pair of the
scalar types below.  Run: python3 tests/run_selfhost_tys.py"""
import os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie import tys

NAMES = ["", "Int", "Int8", "Int64", "UInt8", "Float", "Decimal", "String", "Bool"]
SIZED = {"Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"}

def py_type(n):
    if n == "":
        return None
    return tys.Sized(n) if n in SIZED else n

def py_name(r):
    if r is None:
        return ""
    if isinstance(r, tys.Sized):
        return r.wt
    return str(r)

def expected():
    out = []
    for a in NAMES:
        for b in NAMES:
            r = tys.join(py_type(a), py_type(b))
            out.append(f"{a}|{b}|{'conflict' if r == 'conflict' else py_name(r)}")
    return out

def main():
    lib = open(os.path.join(ROOT, "moxie", "selfhost", "tys.mxi"), encoding="utf-8").read()
    calls = []
    for a in NAMES:
        for b in NAMES:
            calls.append(f'println("{a}|{b}|" + join("{a}", "{b}"))')
    path = os.path.join(ROOT, "tests", "_selfhost_tys_driver.mxi")
    open(path, "w", encoding="utf-8").write(lib + "\n" + "\n".join(calls) + "\n")
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", "run", path], capture_output=True, text=True, cwd=ROOT, timeout=300)
    finally:
        os.unlink(path)
    if r.returncode != 0:
        print("FAIL: the moxie slice did not run:", (r.stdout + r.stderr)[-600:])
        return 1
    got = r.stdout.rstrip("\n").split("\n")
    want = expected()
    bad = [(g, w) for g, w in zip(got, want) if g != w]
    if len(got) == len(want) and not bad:
        print(f"ok    {len(want)} joins of the scalar types agree with moxie/tys.py")
        return 0
    print("FAIL:", bad[:5] if bad else f"{len(got)} lines, expected {len(want)}")
    return 1

sys.exit(main())
