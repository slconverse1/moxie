"""The `yaml` package: each document in the supported subset is parsed and written back by Moxie, and PyYAML must read the
original and Moxie's output to the same value; plus errors and a writer case for quoting, in both dialects.  Run: python3 tests/run_yaml.py"""
import json, os, subprocess, sys, tempfile
import yaml as pyyaml
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DOCS = [
    "name: moxie\nversion: 1.0\nlist:\n  - a\n  - 2\nmap:\n  k: true\n  z: [1, two, \"three\"]\n  e: {}\n",
    "- x: 1\n  y: 2\n- z\n",
    "a: 'it''s'\nb: \"tab\\there\"\nc: ~\nd: 1.5e+3\ne: -7\n",
    "top:\n  nested:\n    deep: yes-ish\n",
    "k: \"a: b\"\nq: 'x # not comment'\n",
    "- - 1\n  - 2\n- 3\n",
    "key: value # comment\n# whole line\nother: 2\n",
    "empty:\nafter: 1\n",
    "list:\n- a\n- b\n",
    "strings: [\"\", 'x', plain text]\n",
    "greet: h\u00e9llo \u2713\n",
    "flow: {a: 1, b: [x, y]}\n",
    "---\nmarked: yes\n...\n",
    "run: |\n  echo hi\n  say \"x: # y\" \\ z\n  end\n",
    "a: >\n  one\n  two\n\n  three\nb: 1\n",
    "a: |-\n  x\n\n\nb: 2\n",
    "a: |+\n  x\n\nb: 2\n",
    "k: |+\n  x\n",
    "k: |+\n  x\n\n",
    "- |\n  seq\n- >-\n  f\n  g\n",
    "hex: 0x1F\npos: .inf\nneg: -.inf\n",
    "a: [1,\n  2, [3,\n  4]]\nb: {x: 1,\n  y: 2}\n",
    "a: [don't, 1]\n",
    "a: \"\\u0041\\u00e9 \\U0001F600\\n\"\n",
]
PYERR = ["a: \"unclosed", "a: 1\na: 2", "a:\n  b\n  c", "a: [1, 2"]
# Restrictions of this subset: PyYAML accepts some of these, so they are checked only as Moxie errors.
RESTRICT = [
    "a: &x 1\n", "b: *x\n", "c: !!str 2\n", "- &a 1\n", "p: %x\n", "p: @x\n",
    "a: 1\n---\nb: 2\n", "a: 1\n...\nb: 2\n", "--- a: 1\n", "a: {x: 1, x: 2}\n", "a:\tb\n", "a: 1\t\n",
    "&k a: 1\n", "a: 1\n...\n---\nb: 2\n", "a: one\n  two\n", "a: |2\n  x\n", "a: >\n  x\n   more\n", "a: |\n  x\n bad\n", "a: \"\\uZZZZ\"\n", "a: \"\\uD800\"\n", "a: \"\\U00110000\"\n", "a: 0x\n", "a: 0x1G\n", "a: [1,\n", "a: [1,\n---\n2]\n", "a: " + "[" * 101 + "]" * 101 + "\n",
]

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False, encoding="utf-8") as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=600)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", errors="replace")

def build():
    lines = ["import yaml", "fn show(r Result[Dyn, Error]) String", "  when r", "    Ok(d) -> yaml.write(d) + \"|END|\"", "    Err(e) -> \"ERR \" + e.message + \"|END|\""]
    lines = ["import yaml", "import names (Dyn) from json", "fn show(r Result[Dyn, Error]) String",
             "  when r", "    Ok(d) -> yaml.write(d) + \"|END|\"", "    Err(e) -> \"ERR \" + e.message + \"|END|\""]
    for d in DOCS:
        lines.append(f"println(show(yaml.parse({json.dumps(d, ensure_ascii=False)})))")
    for d in PYERR + RESTRICT:
        lines.append(f"println(show(yaml.parse({json.dumps(d)})))")
    return "\n".join(lines) + "\n"

fails = []
for flags in ((), ("--gc",)):
    tag = " (gc)" if flags else ""
    rc, out = run(build(), flags)
    chunks = out.split("|END|\n")
    ok = rc == 0 and len(chunks) >= len(DOCS) + len(PYERR) + len(RESTRICT)
    if ok:
        for i, d in enumerate(DOCS):
            if not ok:
                break
            written = chunks[i].strip("\n") + "\n"
            if pyyaml.safe_load(written) != pyyaml.safe_load(d):
                ok = False
                print(f"      doc {i} differs: {written!r} vs {d!r}")
    print(("ok    " if ok else "FAIL  ") + "Moxie's parse and write agree with PyYAML on every document in the subset" + tag)
    if not ok:
        fails.append("docs")
        print(f"      rc={rc}: {out[:400]!r}")
    if ok:
        errs = chunks[len(DOCS):len(DOCS) + len(PYERR) + len(RESTRICT)]
        bad = [e for e in errs if not e.startswith("ERR ")]
        ok_err = not bad and len(errs) == len(PYERR) + len(RESTRICT)
        print(("ok    " if ok_err else "FAIL  ") + "malformed text is an error" + tag + ("" if ok_err else f"  {errs}"))
        if not ok_err: fails.append("errors")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
