# Random documents checked against ElementTree (canonical form). Usage: python3 tools/fuzz/fuzz_xml.py SEED COUNT
import json, os, random, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
rnd = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
N = int(sys.argv[2]) if len(sys.argv) > 2 else 120
NAMES = ["a", "item", "_x", "n-1", "ns:tag", "z.y"]
TEXTS = ["plain", "a &amp; b", "&lt;tag&gt;", "&#65;&#x42;", "&#x1F600;", "café", "  spaced  ", "quote \\\" x"]
def text():
    return rnd.choice(TEXTS)
def attrs():
    out = []
    for i in range(rnd.randint(0, 2)):
        v = rnd.choice(["one", "&amp;x", "&#233;", "q&quot;"])
        out.append(f' attr{i}="{v}"')
    return "".join(out)
def elem(depth):
    name = rnd.choice(NAMES)
    if name.startswith("ns:"):
        pass
    if depth > 3 or rnd.random() < 0.3:
        return f"<{name}{attrs()}/>"
    kids = []
    for _ in range(rnd.randint(0, 3)):
        k = rnd.random()
        if k < 0.35:
            kids.append(text())
        elif k < 0.45:
            kids.append("<![CDATA[ raw <&> text ]]>")
        elif k < 0.5:
            kids.append("<!-- note -->")
        else:
            kids.append(elem(depth + 1))
    return f"<{name}{attrs()}>" + "".join(kids) + f"</{name}>"
docs = []
while len(docs) < N:
    body = elem(0)
    if rnd.random() < 0.3:
        body = '<?xml version="1.0" encoding="UTF-8"?>\n' + body
    try:
        ET.fromstring(body)
    except Exception:
        continue
    docs.append(body)
def canon(s):
    return ET.canonicalize(s, strip_text=False)
lines = ["import xml", "fn show(r Result[xml.Node, Error]) String",
         "  when r", "    Ok(n) -> xml.write(n) + \"|END|\"", "    Err(e) -> \"ERR \" + e.message + \"|END|\""]
for d in docs:
    lines.append(f"println(show(xml.parse({json.dumps(d, ensure_ascii=False)})))")
src = "\n".join(lines) + "\n"
with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False, encoding="utf-8") as f:
    f.write(src)
r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, timeout=900)
os.unlink(f.name)
out = (r.stdout + r.stderr).decode("utf-8", "replace")
chunks = out.split("|END|\n")
bad = 0
for i, d in enumerate(docs):
    if i >= len(chunks) - 1:
        print("missing output", i); bad += 1; break
    got = chunks[i].strip("\n")
    if got.startswith("ERR "):
        bad += 1
        if bad <= 3: print("MOXIE ERR", repr(got[:160]), "\n  doc:", repr(d))
        continue
    try:
        same = canon(got) == canon(d)
    except Exception:
        same = False
    if not same:
        bad += 1
        if bad <= 3: print("DIFF\n  doc:", repr(d), "\n  got:", repr(got))
print(f"seed {sys.argv[1] if len(sys.argv)>1 else 1}: {len(docs)-bad} of {len(docs)} agree with ElementTree")
