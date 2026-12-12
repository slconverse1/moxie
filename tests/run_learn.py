"""Runs every example of the teaching guide (docs/learn, the published pages) in both modes, GC off and GC on and compares the output.  Run: python3 tests/run_learn.py [lesson-prefix ...] [-v]

An example is a ```moxie block.  If a ```output block follows it, the program's whole standard output must equal it; if an ```error block
follows it, the program must fail and its message must contain the text; with neither, the program must run and print nothing.
```moxie-nocheck blocks are skipped.  A block may carry `//! stdin: text` lines to feed its input, and `//! command: test` (or `check`) to run that command instead of `run`."""
import json, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = dict(os.environ, PYTHONPATH=ROOT)   # examples run in a scratch directory, so files they write never collide
ROOT_DOCS = {False: os.path.join(ROOT, "docs", "learn"), True: os.path.join(ROOT, "docs", "gc", "learn")}

def pages(args, gc):
    """(slug, text) for each lesson, as one mode sees it: the lessons/ sources with only that mode's @gc / @nogc blocks."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import make_learn
    out = []
    for _part, ls in make_learn.lessons():
        for s, _t, txt in ls:
            if args and not any(s.startswith(a) for a in args):
                continue
            out.append((s, make_learn.render_mode(txt, gc)))
    return out

def dialect_blocks(txt, gc):
    lines, out, i, files = txt.split("\n"), [], 0, {}
    while i < len(lines):
        if lines[i].strip() in ("```toml", "```sql"):      # a manifest, config or schema: it only matters as a file of a package
            j = i + 1
            while lines[j].strip() != "```":
                j += 1
            before = i - 1
            while before >= 0 and lines[before].strip() == "":
                before -= 1
            lab = re.match(r"^\*\*`([^`]+\.(?:mxi|toml|sql))`\*\*$", lines[before].strip()) if before >= 0 else None
            if lab:
                files[lab.group(1)] = "\n".join(lines[i + 1:j]) + "\n"
            i = j + 1
        elif lines[i].strip() == "```moxie":
            j = i + 1
            while lines[j].strip() != "```":
                j += 1
            src = "\n".join(lines[i + 1:j]) + "\n"
            k = j + 1
            label = None
            while k < len(lines) and (lines[k].strip() == "" or re.match(r"^\*\*[^*]+\*\*$", lines[k].strip())):
                if lines[k].strip().startswith("**"):
                    label = lines[k].strip()
                k += 1
            kind, want = None, None
            labelled = {"**Output:**": "output", "**The compiler says:**": "error"}.get(label)
            if k < len(lines) and (lines[k].strip() in ("```output", "```error") or (labelled and lines[k].strip() == "```")):
                kind = labelled or lines[k].strip()[3:]
                e = k + 1
                while lines[e].strip() != "```":
                    e += 1
                want = "\n".join(lines[k + 1:e])
                j = e
            m = re.match(r"//! file: (\S+)\n", src)
            before = i - 1
            while before >= 0 and lines[before].strip() == "":
                before -= 1
            lab = re.match(r"^\*\*`([^`]+\.(?:mxi|toml|sql))`\*\*$", lines[before].strip()) if before >= 0 else None
            if lab and not m:                         # the docs label a supporting file by its name above the block
                files[lab.group(1)] = src
            elif m:                                   # a supporting file: it belongs to the next program
                files[m.group(1)] = src[m.end():]
            else:
                out.append((i + 1, src, kind, want, dict(files)))
                files.clear()
            i = j + 1
        else:
            i += 1
    return out

def default_verb(src):
    """A program with `test` blocks or doc-test lines is run with `moxie test`, which is what the page shows."""
    return "test" if re.search(r'^test "', src, re.M) or "/// > " in src else "run"

HARNESS = json.load(open(os.path.join(ROOT, "tests", "learn_harness.json"), encoding="utf-8")) if os.path.exists(os.path.join(ROOT, "tests", "learn_harness.json")) else []

def harness_for(slug, src):
    """Sidecar rules for examples the page cannot express: input to send, or a reason to skip (a terminal, a network, a native library)."""
    for r in HARNESS:
        if r["page"] == slug and r["match"] in src:
            return r
    return None

def run(job):
    name, line, src, kind, want, gc, files = job
    stdin = "\n".join(re.findall(r"^//! stdin: ?(.*)$", src, re.M))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "main.mxi")
        for fname, ftext in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, fname)) or d, exist_ok=True)
            open(os.path.join(d, fname), "w").write(ftext)
        verb = (re.findall(r"^//! command: (\w+)", src, re.M) or [default_verb(src)])[0]
        open(p, "w").write(re.sub(r"^//! .*\n", "", src, flags=re.M))      # what the reader sees is what runs, line numbers included
        extra = re.findall(r"^//! args: (.*)$", src, re.M)            # command-line flags the example is run with
        if not gc:                                                  # a bare file runs in GC mode, so a plain example says so
            own = files.get("Moxie.toml", "")                       # keep the example's own manifest (its [database], [native], ...)
            if not re.search(r"^mode\s*=", own, re.M):
                own = 'mode = "gc-off"\n' + own
            if "[native]" not in own:
                own += '[native]\nlibs = ["c", "m", "z", "store", "sensor"]\n'
            open(os.path.join(d, "Moxie.toml"), "w").write(own)
        cmd = [sys.executable, "-m", "moxie", verb] + extra + [p]
        try:
            r = subprocess.run(cmd, cwd=d, input=stdin + ("\n" if stdin else ""), capture_output=True, text=True, timeout=60, env=ENV)
            rc, out, err = r.returncode, r.stdout, r.stderr
        except subprocess.TimeoutExpired:
            rc, out, err = -1, "", "timeout"
    if kind == "error":
        good = rc != 0 and want.strip() in (out + err)
    elif kind == "output":
        good = (rc == 0 or verb == "test") and out.rstrip("\n") == want.rstrip("\n")
    else:
        good = rc == 0 and out.strip() == ""
    why = "" if good else f"  -> rc={rc} out={out.strip()[:300]!r} err={err.strip()[:300]!r} want={want!r}"
    return good, f"{name}:{line}{' (gc)' if gc else ''}{why}"


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    jobs = []
    for gc in (False, True):
        for slug, txt in pages(args, gc):
            for line, src, kind, want, files in dialect_blocks(txt, gc):
                h = harness_for(slug, src)
                if h and h.get("skip"):
                    continue
                if h and h.get("check"):                       # cannot run here: it must still compile
                    src = "//! command: check\n" + src
                    kind, want = "output", "main.mxi: ok"
                if h and h.get("stdin") is not None:
                    src = "".join(f"//! stdin: {x}\n" for x in h["stdin"].split("\n")) + src
                if h and h.get("args"):
                    src = "".join(f"//! args: {a}\n" for a in h["args"]) + src
                if h and h.get("files"):
                    files = {**files, **h["files"]}
                if h and h.get("error") is not None:
                    kind, want = "error", h["error"]
                jobs.append((slug, line, src, kind, want, gc, files))
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(run, jobs))
    bad = [m for g, m in res if not g]
    for m in bad:
        print("FAIL  " + m)
    if "-v" in sys.argv:
        for g, m in res:
            if g:
                print("ok    " + m)
    print(f"{len(res) - len(bad)} of {len(res)} examples passed")
    sys.exit(1 if bad else 0)
