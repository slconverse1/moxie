"""deriving dyn with Option fields: null and a missing key read as None, a value reads as Some, a wrong kind is an Err, and an enum case can hold an Option.  Run: python3 tests/run_dynoption.py"""
import os, subprocess, sys
from modeproj import make, drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
HEAD = 'import json\ntuple P deriving dyn\n  name String\n  age Option[Int]\n'
ENUM = 'import json\nenum Shape deriving dyn\n  Dot\n  Circ(r Option[Float])\n'
CASES = [
 ("a None field writes as null", HEAD + 'println(P(name: "Bo", age: None).to_dyn().to_json())\n', '{"name":"Bo","age":null}'),
 ("a Some field writes its value", HEAD + 'println(P(name: "Ann", age: Some(3)).to_dyn().to_json())\n', '{"name":"Ann","age":3}'),
 ("null reads as None", HEAD + 'println(P.from_dyn(json.parse("{\\"name\\": \\"Cy\\", \\"age\\": null}").unwrap()).unwrap().age)\n', "None"),
 ("a missing key reads as None", HEAD + 'println(P.from_dyn(json.parse("{\\"name\\": \\"Cy\\"}").unwrap()).is_ok())\n', "true"),
 ("a value reads as Some", HEAD + 'println(P.from_dyn(json.parse("{\\"name\\": \\"Cy\\", \\"age\\": 7}").unwrap()).unwrap().age)\n', "Some(7)"),
 ("a wrong kind is an Err", HEAD + 'println(P.from_dyn(json.parse("{\\"name\\": \\"Cy\\", \\"age\\": \\"x\\"}").unwrap()).is_err())\n', "true"),
 ("an enum case writes a null Option field", ENUM + 'println(Shape.Circ(r: None).to_dyn().to_json())\n', '{"case":"Circ","r":null}'),
 ("an enum case reads a value into Some", ENUM + 'println(Shape.from_dyn(json.parse("{\\"case\\": \\"Circ\\", \\"r\\": 2.5}").unwrap()).unwrap() == Shape.Circ(r: Some(2.5)))\n', "true"),
]
for name, src, word in CASES:
    f = make(src, True)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f], cwd=ROOT, capture_output=True, text=True)
    drop(f)
    o = r.stdout + r.stderr
    ok = r.returncode == 0 and word in o
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:200]}"))
    if not ok: fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
