"""binary patterns inside constructors with `bits(n)` and `bytes(n)` fields.  Run: python3 tests/run_bin_fields.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('an empty binary value must be covered inside a constructor', 'enum Msg\n  Data(b Array[Byte])\n  Empty\n\nfn f(m Msg) Int\n  when m\n    Data(Bin(_: bytes(2))) -> 1\n    Data(Bin(_: u8, _: u8, rest: bytes)) -> 2\n    Empty -> 3\nprintln(f(Empty))\n', 'BAD', 'does not cover `Data(Bin())`'),
 ('a one-byte value is named as a gap', 'enum Msg\n  Data(b Array[Byte])\n  Empty\n\nfn f(m Msg) Int\n  when m\n    Data(Bin(_: bytes(2))) -> 1\n    Data(Bin(_: u8, _: u8, rest: bytes)) -> 2\n    Data(Bin()) -> 0\n    Empty -> 3\nprintln(f(Empty))\n', 'BAD', 'does not cover `Data(Bin(_))`'),
 ('bits fields that fill a byte match any byte', 'enum Msg\n  Data(b Array[Byte])\n  Empty\n\nfn f(m Msg) Int\n  when m\n    Data(Bin(hi: bits(4), lo: bits(4), rest: bytes)) -> 1\n    Data(Bin()) -> 0\n    Empty -> 3\nprintln(f(Data(Array[Byte](1, 2))))\n', 'OK', '1'),
]

fails = []
for name, src, want, word in CASES:
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    if want == "WARN":
        cmd = [sys.executable, "-m", "moxie", "check", p]
        good_rc = lambda rc: rc == 0
    elif want == "BAD":
        cmd = [sys.executable, "-m", "moxie", "--prove", "check", p]
        good_rc = lambda rc: rc != 0
    elif want == "RUN":
        cmd = [sys.executable, "-m", "moxie", "run", p]
        good_rc = lambda rc: rc != 0
    else:
        cmd = [sys.executable, "-m", "moxie", "run", p]
        good_rc = lambda rc: rc == 0
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    o = r.stdout + r.stderr
    good = good_rc(r.returncode) and (word in o if word else True)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
    if not good:
        fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
