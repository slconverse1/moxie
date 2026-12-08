"""Keyword counts and lists: the sets in moxie/pbase.py (HARD and SOFT) are the source; the Spec, in both dialects, must state
the same counts and name every word. Each soft word must also appear in the parser, so a word the Spec lists is not left
unhandled. Run: python3 tests/run_keywords.py"""
import glob, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie.pbase import HARD, SOFT

fails = []

def paragraph(path, label):
    text = open(os.path.join(ROOT, "docs", path), encoding="utf-8").read()
    m = re.search(r"^- \*\*" + label + r" \((\d+)\)\*\*[^\n]*", text, re.M)
    if not m:
        fails.append(f"{path}: no '{label} (N)' line")
        return None, None
    return int(m.group(1)), m.group(0)

for path in ("spec.md", os.path.join("gc", "spec.md")):
    n, line = paragraph(path, "Hard keywords")
    if n is not None and n != len(HARD):
        fails.append(f"{path}: says {n} hard keywords; the source has {len(HARD)}")
    if line is not None:
        words = set(re.findall(r"`([a-z_]+)`", line))
    n, line = paragraph(path, "Soft keywords")
    if n is not None and n != len(SOFT):
        fails.append(f"{path}: says {n} soft keywords; the source has {len(SOFT)}")
    if line is not None:
        missing = sorted(w for w in SOFT if f"`{w}`" not in line)
        if missing:
            fails.append(f"{path}: soft keywords not named in the Spec: {', '.join(missing)}")

# hard words named in the Spec's hard list
for path in ("spec.md", os.path.join("gc", "spec.md")):
    n, line = paragraph(path, "Hard keywords")
    text = open(os.path.join(ROOT, "docs", path), encoding="utf-8").read()
    i = text.index(line) + len(line)
    block = text[i:text.index("\n- **", i)]
    named = set(re.findall(r"`([A-Za-z_]+)`", block))
    missing = sorted(w for w in HARD if w not in named)
    if missing:
        fails.append(f"{path}: hard keywords not named in the Spec: {', '.join(missing)}")

# each soft word is handled somewhere in the parser (a string literal in its source)
src = "".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(ROOT, "moxie", "*.py")))
unhandled = sorted(w for w in SOFT if not re.search(r'"' + w + r'"', src))
if unhandled:
    fails.append(f"soft keywords with no parser handling: {', '.join(unhandled)}")

if fails:
    for f in fails:
        print("FAIL", f)
    print(f"{len(fails)} failed")
    sys.exit(1)
print(f"ok keywords: {len(HARD)} hard, {len(SOFT)} soft, both Specs agree")
