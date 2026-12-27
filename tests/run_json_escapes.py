"""json: \\u escapes (with surrogate pairs) read as characters, and control characters are written as \\u00XX.  Run: python3 tests/run_json_escapes.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
CASES = [
 ("a \\u escape reads as its character", 'import json\nprintln(json.parse("\\"a\\\\u00e9b\\"").unwrap().as_text().unwrap())\n', True, 0, "aéb"),
 ("a surrogate pair reads as one character", 'import json\nprintln(json.parse("\\"\\\\ud83d\\\\ude00\\"").unwrap().as_text().unwrap())\n', True, 0, "😀"),
 ("a lone surrogate reads as U+FFFD", 'import json\nprintln(json.parse("\\"\\\\ud83d x\\"").unwrap().as_text().unwrap())\n', True, 0, "\ufffd x"),
 ("bad hex digits are a parse error", 'import json\nprintln(json.parse("\\"\\\\u12G4\\"").is_err())\n', True, 0, "true"),
 ("a short \\u escape at the end is a parse error", 'import json\nprintln(json.parse("\\"\\\\u12").is_err())\n', True, 0, "true"),
 ("control characters are written as \\u00XX", 'import json\nv = json.parse("\\"a\\\\u0001b\\\\u001F\\"").unwrap()\nprintln(v.to_json())\n', True, 0, '"a\\u0001b\\u001f"'),
]
for name, src, gc, rc_want, word in CASES:
    f = make(src, gc)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = ((r.returncode == 0) == (rc_want == 0)) and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
