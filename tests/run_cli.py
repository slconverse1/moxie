"""The `cli` package: options, flags, positional arguments and the -- separator, in both dialects.  Run: python3 tests/run_cli.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = "import cli\n"
CASES = [
 ("an option with =", HEAD + 'println(cli.option(cli.parse(List("--port=8080")), "port"))\n', 0, 'Some("8080")'),
 ("a value with spaces", HEAD + 'println(cli.option(cli.parse(List("--name=ann bo")), "name"))\n', 0, 'Some("ann bo")'),
 ("a bare long flag is true", HEAD + 'println(cli.has(cli.parse(List("--verbose")), "verbose"))\n', 0, "true"),
 ("a short flag is true", HEAD + 'println(cli.has(cli.parse(List("-v")), "v"))\n', 0, "true"),
 ("a missing option is None", HEAD + 'println(cli.option(cli.parse(List()), "port"))\n', 0, "None"),
 ("positional arguments keep their order", HEAD + 'println(cli.parse(List("a", "--x", "b")).positional)\n', 0, 'List("a", "b")'),
 ("-- ends the options", HEAD + 'println(cli.parse(List("--", "--raw", "-v")).positional)\n', 0, 'List("--raw", "-v")'),
 ("a lone dash is positional", HEAD + 'println(cli.parse(List("-")).positional)\n', 0, 'List("-")'),
 ("a repeated option keeps the last value", HEAD + 'println(cli.option(cli.parse(List("--port=1", "--port=2")), "port"))\n', 0, 'Some("2")'),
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
