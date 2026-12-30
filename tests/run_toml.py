"""The `toml` package: values, documents (tables, dotted keys, multi-line arrays, comments), duplicates, and writing, in both dialects.  Run: python3 tests/run_toml.py"""
import os, subprocess, sys, tempfile
from modeproj import trim_imports
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(trim_imports(src))
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = "import toml\nimport names (DMap, Entry, DInt, DText, DFloat, DBool, dict_of) from json\n"
DOC = ('# c\\nname = \\"moxie\\"  # trailing\\n[server]\\nport = 8080\\nhosts = [\\n  \\"a\\", # first\\n  \\"b\\",\\n]\\n'
       'owner.name = \'x\'\\n[server.tls]\\non = true\\n')
CASES = [
 ("an integer", HEAD + 'println(toml.value("42"))\n', 0, "Ok(Dyn.DInt(i: 42))"),
 ("underscores in numbers", HEAD + 'println(toml.value("1_000"))\n', 0, "Ok(Dyn.DInt(i: 1000))"),
 ("a float", HEAD + 'println(toml.value("1_000.5"))\n', 0, "Ok(Dyn.DFloat(x: 1000.5))"),
 ("a basic string", HEAD + 'println(toml.value("\\"hi there\\""))\n', 0, 'Ok(Dyn.DText(s: "hi there"))'),
 ("a literal string", HEAD + "println(toml.value(\"'lit'\"))\n", 0, 'Ok(Dyn.DText(s: "lit"))'),
 ("non-ASCII text is kept", HEAD + 'println(toml.parse("s = \\"héllo ✓\\"\\n"))\n', 0, 'DText(s: "héllo ✓")'),
 ("a boolean", HEAD + 'println(toml.value("true"))\n', 0, "Ok(Dyn.DBool(b: true))"),
 ("an array", HEAD + 'println(toml.value("[1, 2, 3]"))\n', 0, "Ok(Dyn.DList(items: List(Dyn.DInt(i: 1), Dyn.DInt(i: 2), Dyn.DInt(i: 3))))"),
 ("an inline table", HEAD + 'println(toml.value("{ a = 1, b = \\"x\\" }"))\n', 0, 'Dyn.DMap(fields: Dict("a" -> Dyn.DInt(i: 1), "b" -> Dyn.DText(s: "x")))'),
 ("an unclosed string is an error", HEAD + 'println(toml.value("\\"open"))\n', 0, "Err("),
 ("an empty value is an error", HEAD + 'println(toml.value("  "))\n', 0, "Err("),
 ("a document with tables, dotted keys and a multi-line array", HEAD + f'println(toml.parse("{DOC}"))\n', 0,
   '"hosts" -> Dyn.DList(items: List(Dyn.DText(s: "a"), Dyn.DText(s: "b")))'),
 ("a table after a header", HEAD + f'println(toml.parse("{DOC}"))\n', 0,
   '"tls" -> Dyn.DMap(fields: Dict("on" -> Dyn.DBool(b: true)))'),
 ("a dotted key makes a table", HEAD + f'println(toml.parse("{DOC}"))\n', 0,
   '"owner" -> Dyn.DMap(fields: Dict("name" -> Dyn.DText(s: "x")))'),
 ("a hash inside a string is kept", HEAD + 'println(toml.parse("s = \\"a # b\\"\\n"))\n', 0, '"s" -> Dyn.DText(s: "a # b")'),
 ("a duplicate key is an error", HEAD + 'println(toml.parse("a = 1\\na = 2\\n"))\n', 0, "duplicate key: a"),
 ("a table named twice is an error", HEAD + 'println(toml.parse("[a]\\nx = 1\\n[a]\\ny = 2\\n"))\n', 0, "table defined twice: [a]"),
 ("a line with no equals sign is an error", HEAD + 'println(toml.parse("just words\\n"))\n', 0, "expected key = value"),
 ("array tables are reported", HEAD + 'println(toml.parse("[[items]]\\nx = 1\\n"))\n', 0, "array tables [[*]] are not supported"),
 ("an unclosed header is an error", HEAD + 'println(toml.parse("[server\\n"))\n', 0, "a table header is not closed"),
 ("writing scalars and a table", HEAD + 'println(toml.write(DMap(dict_of(List(Entry(key: "x", value: DInt(1)), Entry(key: "t", value: DMap(dict_of(List(Entry(key: "s", value: DText("q\\"q")))))))))))\n', 0,
   'Ok("x = 1\\n\\n[t]\\ns = \\"q\\\\\\"q\\"\\n")'),
 ("writing a float keeps its point", HEAD + 'println(toml.write(DMap(dict_of(List(Entry(key: "f", value: DFloat(2.0)))))))\n', 0, "f = 2.0"),
 ("writing a key with a space quotes it", HEAD + 'println(toml.write(DMap(dict_of(List(Entry(key: "a b", value: DInt(1)))))))\n', 0, 'Ok("\\"a b\\" = 1\\n")'),
 ("writing a boolean", HEAD + 'println(toml.write(DMap(dict_of(List(Entry(key: "ok", value: DBool(false)))))))\n', 0, "ok = false"),
 ("a value that is not a table cannot be written", HEAD + 'println(toml.write(DInt(1)))\n', 0, "Err("),
 ("a written document reads back the same", HEAD + f'Ok(d) = toml.parse("{DOC}")\nOk(s) = toml.write(d)\nOk(back) = toml.parse(s)\nprintln(back == d)\n', 0, "true"),
]
fails = []
for name, src, rc_want, want in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and want in out
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if flags else "") + ("" if ok else f"  rc={rc} {out[:300]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
