"""The `uuid` package: v4 format, version and variant bits, uniqueness, validation, and parse/format round trips, in both dialects.  Run: python3 tests/run_uuid.py"""
import os, re, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
V4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")

SRC = '''import uuid
mutable
  seen = Set[String]()
  for i in 0..<2000
    seen = seen + Set(uuid.v4())
  println(len(seen))
'''
GOOD = [
 ('nil', 'println(uuid.nil())', "00000000-0000-0000-0000-000000000000"),
 ('valid lowercase', 'println(uuid.is_valid("123e4567-e89b-12d3-a456-426614174000"))', "true"),
 ('valid uppercase', 'println(uuid.is_valid("123E4567-E89B-12D3-A456-426614174000"))', "true"),
 ('too short', 'println(uuid.is_valid("123e4567-e89b-12d3-a456-42661417400"))', "false"),
 ('no hyphens', 'println(uuid.is_valid("123e4567e89b12d3a456426614174000"))', "false"),
 ('a non-hex digit', 'println(uuid.is_valid("123e4567-e89b-12d3-a456-42661417400z"))', "false"),
 ('parse reads 16 bytes', 'Ok(b) = uuid.parse("123e4567-e89b-12d3-a456-426614174000")\nprintln(len(b))', "16"),
 ('parse then format', 'Ok(b) = uuid.parse("123e4567-e89b-12d3-a456-426614174000")\nprintln(uuid.format(b))', "123e4567-e89b-12d3-a456-426614174000"),
 ('parse rejects bad text', 'println(uuid.parse("nope"))', "Err("),
]
def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=300)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode(errors="replace")

fails = []
for flags in ((), ("--gc",)):
    tag = " (gc)" if flags else ""
    rc, out = run("import uuid\nfor i in 0..<3\n  println(uuid.v4())\n", flags)
    lines = out.split()
    ok = rc == 0 and len(lines) == 3 and all(V4.match(l) for l in lines)
    print(("ok    " if ok else "FAIL  ") + "v4 has the version 4 and variant bits" + tag)
    if not ok: fails.append("v4 format")
    rc, out = run(SRC, flags)
    ok = rc == 0 and out.strip() == "2000"
    print(("ok    " if ok else "FAIL  ") + "2000 v4 values are all distinct" + tag + ("" if ok else f"  {out[:200]!r}"))
    if not ok: fails.append("distinct")
    for name, body, want in GOOD:
        rc, out = run("import uuid\n" + body + "\n", flags)
        ok = rc == 0 and want in out
        print(("ok    " if ok else "FAIL  ") + name + tag + ("" if ok else f"  rc={rc} {out[:200]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
