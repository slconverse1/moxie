"""The `xml` package: each document in the supported subset is parsed and written back by Moxie, and Python's ElementTree must
find the same elements, attributes and text in the original and in Moxie's output; malformed input is an error; both dialects.
Run: python3 tests/run_xml.py"""
import json, os, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DOCS = [
    '<?xml version="1.0"?>\n<root><a x="1">hi</a><b/></root>',
    "<?xml version='1.0'?>\n<!-- c -->\n<doc lang='en'>\n  <p>Tom &amp; Jerry &lt;3</p>\n</doc>",
    "<list><item>1</item><item>2</item><item/></list>",
    '<t a="&quot;q&quot;" b="x&amp;y">x&amp;y</t>',
    "<empty></empty>",
    "<m>héllo ✓</m>",
    '<deep><a><b><c k="v">text</c></b></a></deep>',
    '<a t="&#x41;&#233;">&#x2713; &#65; &#x1F600;</a>',
    '<x:r xmlns:x="urn:a"><x:c x:k="1"/></x:r>',
    '<?xml version = "1.0" encoding = "UTF-8" ?>\n<a>tab\there</a>',
]
PYERR = ["<a><b></a>", "<a>", "<a/><b/>", "text only", '<a x=1/>', "<!DOCTYPE a><a/>"]
# Restrictions of this subset: Python's parser accepts some of these, so they are checked only as Moxie errors.
RESTRICT = ['<a x="1" x="2"/>', '<a t="x<y"/>', '<1a/>', '<?xml version="1.0" encoding="ISO-8859-1"?><a/>',
            '<?pi x?><a/>', '<p:a/>', '<a p:x="1"/>', '<a>]]></a>', '<a>&foo;</a>', '<a>&#0;</a>', '<a>&#xD800;</a>',
            '<a>&#x110000;</a>', '<a>a & b</a>', '<a x="a&b"/>', '<a:b:c/>',
            '<?xml version = "1.0" encoding = "ISO-8859-1" ?><a/>', '<a>&#1;</a>', '<a>\ufffe</a>', '<a>&#xFFFF;</a>', '<a>&#x7;</a>']

def canon(e):
    return (e.tag, sorted(e.attrib.items()), (e.text or "").strip(), [canon(c) for c in e])

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False, encoding="utf-8") as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=600)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", errors="replace")

def build():
    lines = ["import xml", "fn show(r Result[xml.Node, Error]) String",
             "  when r", "    Ok(n) -> xml.write(n) + \"|END|\"", "    Err(e) -> \"ERR \" + e.message + \"|END|\""]
    for d in DOCS + PYERR + RESTRICT:
        lines.append(f"println(show(xml.parse({json.dumps(d, ensure_ascii=False)})))")
    return "\n".join(lines) + "\n"

fails = []
for flags in ((), ("--gc",)):
    tag = " (gc)" if flags else ""
    rc, out = run(build(), flags)
    chunks = out.split("|END|\n")
    ok = rc == 0 and len(chunks) >= len(DOCS) + len(PYERR) + len(RESTRICT)
    if ok:
        for i, d in enumerate(DOCS):
            written = chunks[i].strip("\n")
            try:
                same = canon(ET.fromstring(written)) == canon(ET.fromstring(d))
            except ET.ParseError as e:
                same = False
                print(f"      doc {i}: Python cannot read Moxie's output {written!r}: {e}")
            if not same:
                ok = False
                print(f"      doc {i} differs: {written!r} vs {d!r}")
    print(("ok    " if ok else "FAIL  ") + "Moxie's parse and write agree with ElementTree on every document in the subset" + tag)
    if not ok:
        fails.append("docs")
        print(f"      rc={rc}: {out[-400:]!r}")
    if rc == 0 and len(chunks) >= len(DOCS) + len(PYERR) + len(RESTRICT):
        errs = chunks[len(DOCS):len(DOCS) + len(PYERR) + len(RESTRICT)]
        bad = [e for e in errs if not e.startswith("ERR ")]
        ok_err = not bad and len(errs) == len(PYERR) + len(RESTRICT)
        print(("ok    " if ok_err else "FAIL  ") + "malformed input is an error" + tag + ("" if ok_err else f"  {errs}"))
        if not ok_err:
            fails.append("errors")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
