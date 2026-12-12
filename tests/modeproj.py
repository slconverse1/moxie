"""Scratch projects for the test runners: a program written to a fresh folder, in GC-on or GC-off.
A bare file runs GC-on, so a GC-off case gets a manifest that says so.  Used by the runners that call the moxie CLI."""
import os, shutil, tempfile

def make(src, gc, name="main.mxi"):
    """Write `src` as `name` in a new folder and return its path.  `gc` True leaves the folder bare (GC-on);
    False adds a Moxie.toml with mode = "gc-off"."""
    d = tempfile.mkdtemp()
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(src)
    if not gc:
        with open(os.path.join(d, "Moxie.toml"), "w", encoding="utf-8") as f:
            f.write('mode = "gc-off"\n')
    return p

def drop(p):
    """Remove the folder that `make` created for `p`."""
    shutil.rmtree(os.path.dirname(p), ignore_errors=True)

def cli_flags(flags):
    """The flags to pass the CLI: --gc is dropped, because the folder's project already says which mode it is."""
    return [x for x in flags if x != "--gc"]

def plain_if_needed(d, args):
    """Before a CLI run in folder `d`: when the arguments have no --gc, the folder's Moxie.toml must say GC-off
    (a bare folder is GC-on).  A mode already in the manifest is left alone."""
    if "--gc" in args:
        return
    p = os.path.join(d, "Moxie.toml")
    text = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    if "mode" not in text:
        with open(p, "w", encoding="utf-8") as f:
            f.write('mode = "gc-off"\n' + text)

def trim_imports(src):
    """Drop the names from each `import names (...) from ...` line that the rest of the source never uses:
    an unused import is a compile error, and a test snippet that imports a shared list should not fail on it."""
    import re
    lines = src.split("\n")
    out = []
    for i, line in enumerate(lines):
        m = re.match(r"import names \(([^)]*)\) from (.+)$", line)
        if not m:
            out.append(line)
            continue
        names = [n.strip() for n in m.group(1).split(",") if n.strip()]
        rest = "\n".join(lines[:i] + lines[i + 1:])
        used = [n for n in names if re.search(r"\b%s\b" % re.escape(n), rest)]
        if used:
            out.append(f"import names ({', '.join(used)}) from {m.group(2)}")
    return "\n".join(out)
