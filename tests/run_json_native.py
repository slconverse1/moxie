"""json.parse and Dyn.field run in the native parser: the JSON number grammar, surrogate escapes, the first duplicate key, a
missing key, and a large document parsed and searched in a few seconds. Run: python3 tests/run_json_native.py"""
import os, subprocess, sys, time
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def prog(body):
    return "import json\n" + body
CASES = [
 ("a leading plus is not a JSON number", prog('println(show(json.parse("+1")))\n'), 0, "bad number at character 0"),
 ("a number with a bare dot is refused", prog('println(show(json.parse("1.")))\n'), 0, "bad number at character 0"),
 ("a leading zero is refused", prog('println(show(json.parse("007")))\n'), 0, "bad number at character 0"),
 ("an exponent number is a float", prog('println(show(json.parse("1E+5")))\n'), 0, "Ok(Dyn.DFloat(x: 100000.0))"),
 ("a surrogate pair makes one character", prog('println(show(json.parse("\\"\\\\ud83d\\\\ude00\\"")))\n'), 0, "Ok(Dyn.DText(s: \"\U0001F600\"))"),
 ("a lone surrogate is U+FFFD", prog('println(show(json.parse("\\"\\\\ud83d\\"")))\n'), 0, "Ok(Dyn.DText(s: \"\ufffd\"))"),
 ("the first duplicate key wins", prog('d = json.parse("{\\"a\\": 1, \\"a\\": 2}")?\nprintln(show(d.field("a")))\n'), 0, "Ok(Dyn.DInt(i: 1))"),
 ("a missing key is code 4", prog('d = json.parse("{\\"a\\": 1}")?\nprintln(show(d.field("z")))\n'), 0, "Err(Error(code: 4"),
 ("a trailing comma names its position", prog('println(show(json.parse("[1,]")))\n'), 0, "unexpected `]` at character 3"),
]
fails = []
for name, src, rc_want, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "--quiet", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=90)
    drop(f)
    o = r.stdout + r.stderr
    ok = (r.returncode == rc_want) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f" -> rc={r.returncode} {o.strip()[:300]}"))
    if not ok: fails.append(name)
# a large document: 3000 entries parse and 3000 lookups finish well inside the time limit
big = "{" + ", ".join(f'"k{i}": {{"v": {i}}}' for i in range(3000)) + "}"
src = prog('t = "%s"\nd = json.parse(t)?\nfor i in 0..<3000\n  e = d.field("k" + show(i))?\nprintln("done")\n' % big.replace('"', '\\"'))
f = make(src, True)
t0 = time.time()
r = subprocess.run([sys.executable, "-m", "moxie", "--quiet", "run", f], cwd=ROOT, capture_output=True, text=True, timeout=110)
dt = time.time() - t0
drop(f)
ok = r.returncode == 0 and r.stdout.strip().endswith("done") and dt < 60
print(("ok    " if ok else "FAIL  ") + f"a 3000-entry document parses and is searched ({dt:.1f}s)" + ("" if ok else f" -> rc={r.returncode} {(r.stdout+r.stderr).strip()[:200]}"))
if not ok: fails.append("large")
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
