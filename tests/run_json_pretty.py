"""json: to_pretty lays a value out one entry to a line, and path walks a dotted path.  Run: python3 tests/run_json_pretty.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
DOC = 'import json\nd = json.parse("{\\"user\\": {\\"name\\": \\"Ann\\", \\"tags\\": [\\"a\\", \\"b\\"]}, \\"empty\\": []}").unwrap()\n'
CASES = [
 ("pretty output is indented two spaces a level", DOC + 'println(d.to_pretty())\n', True, 0,
  '{\n  "user": {\n    "name": "Ann",\n    "tags": [\n      "a",\n      "b"\n    ]\n  },\n  "empty": []\n}'),
 ("an empty map prints as {}", 'import json\nprintln(json.parse("{}").unwrap().to_pretty())\n', True, 0, "{}"),
 ("a scalar prints as its JSON text", 'import json\nprintln(json.parse("3.5").unwrap().to_pretty())\n', True, 0, "3.5"),
 ("path reads a key", DOC + 'println(d.path("user.name").unwrap().to_json())\n', True, 0, '"Ann"'),
 ("path reads a list index", DOC + 'println(d.path("user.tags.1").unwrap().to_json())\n', True, 0, '"b"'),
 ("an empty path is the value itself", DOC + 'println(d.path("").unwrap().to_json().len() > 0)\n', True, 0, "true"),
 ("a missing key is an error", DOC + 'println(d.path("user.nope").is_err())\n', True, 0, "true"),
 ("a non-numeric list index is an error", DOC + 'println(d.path("user.tags.x").is_err())\n', True, 0, "true"),
 ("an index past the end is an error", DOC + 'println(d.path("user.tags.5").is_err())\n', True, 0, "true"),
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
