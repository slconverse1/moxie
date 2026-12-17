"""Bin patterns in free style: a `when` arm whose `Bin` is alone on its line, with one layout item to a line and a
`-> value` line last. The bracket form is unchanged. Run: python3 tests/run_binfree.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FREE = ('fn d(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      v: bits(4)\n      w: bits(4)\n      -> "v${v}w${w}"\n  else "other"\n')
CASES = [
 ("free arm matches and binds", FREE + 'println(d(Bin(0xCA, 1: bits(4), 2: bits(4))))\n', 0, "v1w2"),
 ("free arm falls through to else", FREE + 'println(d(Bin(0xFF, 1: bits(4), 2: bits(4))))\n', 0, "other"),
 ("free arm beside a bracket arm", 'fn d(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      v: bits(4)\n      w: bits(4)\n      -> "free ${v}${w}"\n    Bin(0xFF) -> "bracket"\n  else "other"\nprintln(d(Bin(0xFF)))\nprintln(d(Bin(0xCA, 3: bits(4), 4: bits(4))))\n', 0, "free 34"),
 ("free arm with bytes to the end", 'fn d(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      rest: bytes\n      -> "rest ${rest.len()}"\n  else "other"\nprintln(d(Bin(0xCA, b"hey": bytes)))\n', 0, "rest 3"),
 ("free layout with no -> line", 'fn d(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      v: bits(4)\n      w: bits(4)\n  else "x"\n', 2, "-> value"),
 ("free layout bits must add to whole bytes", 'fn d(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      v: bits(4)\n      -> "v"\n  else "x"\n', 2, "whole bytes"),
 ("bytes with no size must be last in free style", 'fn d(p Array[Byte]) String\n  when p\n    Bin\n      rest: bytes\n      0xCA\n      -> "r"\n  else "x"\n', 2, "must be the last element"),
 ("a free Bin built after =", 'packet = Bin\n  0xCA\n  1: bits(4)\n  2: bits(4)\n  b"hi": bytes\nprintln(packet)\n', 0, "Array(202, 18, 104, 105)"),
 ("a free Bin built the same as the bracket form", 'a = Bin\n  0xCA\n  1: bits(4)\n  2: bits(4)\nb = Bin(0xCA, 1: bits(4), 2: bits(4))\nprintln(a == b)\n', 0, "true"),
 ("a free Bin as a call argument", 'fn show(p Array[Byte]) Int\n  len(p)\nprintln\n  show\n    Bin\n      0xCA\n      1: bits(4)\n      2: bits(4)\n', 0, "2"),
 ("a free Bin construction with bits that do not add up", 'x = Bin\n  0xCA\n  1: bits(4)\n', 2, "whole bytes"),
]
fails = []
for name, src, rc_want, word in CASES:
    for gc in (False, True):
        with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
            f.write(src)
        cmd = [sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["run", f.name]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
        os.unlink(f.name)
        o = r.stdout + r.stderr
        ok = ((r.returncode != 0) if rc_want == 2 else r.returncode == 0) and word in o
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
        if not ok:
            fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
