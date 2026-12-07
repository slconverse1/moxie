"""The `csv` package: parsing (quotes, line breaks, blank lines), writing, round trips, and records, in both dialects.  Run: python3 tests/run_csv.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = "import csv\n"
CASES = [
 ("plain rows", HEAD + 'println(csv.parse("a,b,c\\n1,2,3\\n"))\n', 0, 'Ok(List(List("a", "b", "c"), List("1", "2", "3")))'),
 ("quoted commas and quotes", HEAD + 'println(csv.parse("\\"Ann, Jr\\",\\"said \\"\\"hi\\"\\"\\"\\n"))\n', 0, 'Ok(List(List("Ann, Jr", "said \\"hi\\"")))'),
 ("a line break inside quotes", HEAD + 'println(csv.parse("bo,\\"two\\nlines\\"\\r\\nx,y\\n"))\n', 0, 'Ok(List(List("bo", "two\\nlines"), List("x", "y")))'),
 ("blank lines are skipped", HEAD + 'println(csv.parse("a\\n\\n\\nb\\n"))\n', 0, 'Ok(List(List("a"), List("b")))'),
 ("no final newline", HEAD + 'println(csv.parse("a,b"))\n', 0, 'Ok(List(List("a", "b")))'),
 ("empty text", HEAD + 'println(csv.parse(""))\n', 0, "Ok(List())"),
 ("an unclosed quote is an error", HEAD + 'println(csv.parse("a,\\"open"))\n', 0, "Err("),
 ("a quote in the middle of a field is an error", HEAD + 'println(csv.parse("a\\"b,c"))\n', 0, "Err("),
 ("write quotes what needs it", HEAD + 'println(csv.write(List(List("x", "y, z"), List("say \\"hi\\"", "plain"))))\n', 0, 'x,"y, z"\n"say ""hi""",plain'),
 ("round trip", HEAD + 'rows = List(List("a", "b,c", "d\\"e"), List("", "x\\ny", "z"))\nprintln(csv.parse(csv.write(rows)) == Ok(rows))\n', 0, "true"),
 ("records give name and value pairs", HEAD + 'Ok(rs) = csv.records("name,age\\nann,30\\nbo,25\\n")\nprintln(rs(0))\n', 0, 'List(("name", "ann"), ("age", "30"))'),
 ("a short row is an error", HEAD + 'println(csv.records("name,age\\nann\\n"))\n', 0, "Err("),
 ("field reads a value by name", HEAD + 'Ok(rs) = csv.records("name,age\\nann,30\\n")\nprintln(csv.field(rs(0), "age"))\n', 0, 'Ok("30")'),
 ("field reports an unknown name", HEAD + 'Ok(rs) = csv.records("name,age\\nann,30\\n")\nprintln(csv.field(rs(0), "city"))\n', 0, "Err("),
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
