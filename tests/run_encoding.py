"""The `encoding` package: hex, base64 (both alphabets), and percent-encoding, with known values, errors, and round trips.  Run: python3 tests/run_encoding.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = "import encoding\n"
CASES = [
 ("hex of text", HEAD + 'println(encoding.hex_encode(to_utf8("hello")))\n', 0, "68656c6c6f"),
 ("hex decodes either case", HEAD + 'println(encoding.hex_decode("48656C6c6F"))\n', 0, "Ok(Array(72, 101, 108, 108, 111))"),
 ("hex rejects an odd length", HEAD + 'println(encoding.hex_decode("abc"))\n', 0, "Err("),
 ("hex rejects a non-digit", HEAD + 'println(encoding.hex_decode("zz"))\n', 0, "Err("),
 ("base64 with padding", HEAD + 'println(encoding.base64_encode(to_utf8("hello")))\n', 0, "aGVsbG8="),
 ("base64 one and two bytes", HEAD + 'println(encoding.base64_encode(to_utf8("a")))\nprintln(encoding.base64_encode(to_utf8("hi")))\n', 0, "YQ==\naGk="),
 ("base64 decodes without padding", HEAD + 'println(encoding.base64_decode("aGVsbG8"))\n', 0, "Ok(Array(104, 101, 108, 108, 111))"),
 ("base64 rejects a one-character group", HEAD + 'println(encoding.base64_decode("a"))\n', 0, "Err("),
 ("base64 rejects a non-alphabet character", HEAD + 'println(encoding.base64_decode("a!b="))\n', 0, "Err("),
 ("url-safe base64 uses - and _", HEAD + 'println(encoding.base64url_encode(to_utf8("???>")))\n', 0, "Pz8_Pg=="),
 ("percent-encoding keeps unreserved characters", HEAD + 'println(encoding.percent_encode("a b/c~d"))\n', 0, "a%20b%2Fc~d"),
 ("percent-decoding", HEAD + 'println(encoding.percent_decode("a%20b%2Fc"))\n', 0, 'Ok("a b/c")'),
 ("percent-decoding rejects a bad escape", HEAD + 'println(encoding.percent_decode("%ZZ"))\n', 0, "Err("),
 ("percent-decoding rejects a truncated escape", HEAD + 'println(encoding.percent_decode("%2"))\n', 0, "Err("),
 ("round trip for every length to 10", HEAD + 'fn bytes_of(n Int) Array[Byte]\n  (1..n) |> map((i) -> cast[Byte](i * 37 % 256)) |> collect()\nfn same(n Int) Bool\n  xs = bytes_of(n)\n  ok = encoding.base64_decode(encoding.base64_encode(xs)) == Ok(xs)\n  ok2 = encoding.hex_decode(encoding.hex_encode(xs)) == Ok(xs)\n  ok3 = encoding.base64url_decode(encoding.base64url_encode(xs)) == Ok(xs)\n  ok and ok2 and ok3\nmutable\n  all = true\n  for n in 0..11\n    all = all and same(n)\n  println(all)\n', 0, "true"),
]
fails = []
for name, src, rc_want, want in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and want in out
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if flags else "") + ("" if ok else f"  rc={rc} {out[:200]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
