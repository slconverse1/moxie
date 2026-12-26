"""`when` on union-typed enum fields and on binary patterns inside constructors.  Run: python3 tests/run_when_remainder.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a union-typed enum field must name every member', 'union type Num = Int | String\n\nenum Box\n  Boxed(v Num)\n  Empty\n\nfn f(x Box) Int\n  when x\n    Boxed(Int) -> 1\n    Empty -> 2\nprintln(f(Empty))\n', 'BAD', 'does not cover `Boxed(String)`'),
 ('every member of a union-typed field covered', 'union type Num = Int | String\n\nenum Box\n  Boxed(v Num)\n  Empty\n\nfn f(x Box) Int\n  when x\n    Boxed(Int) -> 1\n    Boxed(String) -> 3\n    Empty -> 2\nprintln(f(Boxed(3)))\n', 'OK', '1'),
 ('a binary pattern in an enum field must cover its bytes', 'enum Msg\n  Data(b Array[Byte])\n  Empty\n\nfn f(m Msg) Int\n  when m\n    Data(Bin(0xCA, rest: bytes)) -> 1\n    Empty -> 2\nprintln(f(Empty))\n', 'BAD', 'does not cover `Data(Bin())`'),
 ('a literal byte gap inside a constructor is named', 'enum Msg\n  Data(b Array[Byte])\n  Empty\n\nfn f(m Msg) Int\n  when m\n    Data(Bin()) -> 0\n    Data(Bin(0xCA, rest: bytes)) -> 1\n    Empty -> 2\nprintln(f(Empty))\n', 'BAD', 'does not cover `Data(Bin(0..201))`'),
 ('a complete binary match inside a constructor runs', 'enum Msg\n  Data(b Array[Byte])\n  Empty\n\nfn f(m Msg) Int\n  when m\n    Data(Bin()) -> 0\n    Data(Bin(0xCA, rest: bytes)) -> 1\n    Data(Bin(_: u8, rest: bytes)) -> 3\n    Empty -> 2\nprintln(f(Data(Array[Byte](1))))\n', 'OK', '3'),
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
