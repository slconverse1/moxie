"""cbor: the CBOR binary format for json.Dyn (moxie/std/cbor.mxi), in both dialects.  Run: python3 tests/run_cbor.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def run(src, gc=False):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    cmd = [sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["run", f.name]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr
# The encodings are those of RFC 8949, Appendix A, where a value is given there.
def enc(v):
    return f'import cbor\nimport json\nprintln(cbor.encode({v}))\n'
def dec(bytes_):
    return f'import cbor\nprintln(cbor.decode(Array({", ".join(f"cast[Byte]({b})" for b in bytes_)})))\n'
CASES = [
 ("int 0", enc("json.Dyn.DInt(0)"), "Array(0)"),
 ("int 23", enc("json.Dyn.DInt(23)"), "Array(23)"),
 ("int 24", enc("json.Dyn.DInt(24)"), "Array(24, 24)"),
 ("int 1000", enc("json.Dyn.DInt(1000)"), "Array(25, 3, 232)"),
 ("int -1", enc("json.Dyn.DInt(-1)"), "Array(32)"),
 ("int -100", enc("json.Dyn.DInt(-100)"), "Array(56, 99)"),
 ("text IETF", enc('json.Dyn.DText("IETF")'), "Array(100, 73, 69, 84, 70)"),
 ("array 1 2 3", enc("json.Dyn.DList(List(json.Dyn.DInt(1), json.Dyn.DInt(2), json.Dyn.DInt(3)))"), "Array(131, 1, 2, 3)"),
 ("true", enc("json.Dyn.DBool(true)"), "Array(245)"),
 ("null", enc("json.Dyn.DNull"), "Array(246)"),
 ("decode 1000", dec([25, 3, 232]), "Ok(Dyn.DInt(i: 1000))"),
 ("decode -100", dec([56, 99]), "Ok(Dyn.DInt(i: -100))"),
 ("decode IETF", dec([100, 73, 69, 84, 70]), 'Ok(Dyn.DText(s: "IETF"))'),
 ("decode null", dec([246]), "Ok(Dyn.DNull)"),
 ("float is an error", enc("json.Dyn.DFloat(1.5)"), "floats are not supported yet"),
 ("byte string is an error", dec([68, 1, 2, 3, 4]), "unsupported item (major type 2"),
 ("cut short", dec([25, 3]), "the value is cut short"),
 ("extra bytes", dec([0, 0]), "extra bytes after the value"),
 ("round trip", 'import cbor\nimport json\nd = json.parse("[1, -3, 100, 70000, 5000000000, \\"IETF\\", true, null, {\\"a\\": 1, \\"b\\": [2, {\\"c\\": false}]}]")?\nprintln(cbor.decode(cbor.encode(d)?) == Ok(d))\n', "true"),
]
fails = []
for name, src, want in CASES:
    for gc in (False, True):
        rc, out = run(src, gc)
        good = rc == 0 and want in out
        print(("ok    " if good else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if good else f"  -> rc={rc} {out.strip()[:300]!r}"))
        if not good:
            fails.append(name)
print(f"{len(CASES) * 2 - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
