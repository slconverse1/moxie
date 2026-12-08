"""Writes docs/libraries/: an index and one page per library, from the exported declarations of each
package in moxie/std and each its `///` doc comment.  Run: python3 tools/make_libraries.py"""
import html, os, re, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STD = os.path.join(ROOT, "moxie", "std")
OUT = os.path.join(ROOT, "docs", "libraries")

# page name -> (title, source file, lesson it goes with (a Mixer's Guide page), dialect note)
LIBS = [
    ("stats", "Statistics and prediction", "stats.mxi", "32-statistics", ""),
    ("ml", "Machine learning, lite", "ml.mxi", "76-machine-learning-lite", ""),
    ("http", "Networking: the http package", "http.mxi", "33-networking", ""),
    ("json", "JSON and data from outside", "json.mxi", "30-json", ""),
    ("cbor", "CBOR: the binary form of JSON data", "cbor.mxi", "30-json", ""),
    ("regex", "Regular expressions", "regex.mxi", "31-regex", ""),
    ("io", "Byte streams", "io.mxi", "65-byte-streams", ""),
    ("session", "Session types", "session.mxi", "52-session-types", ""),
    ("algo", "Algorithms", "algo.mxi", "56-mutable-blocks", ""),
    ("combin", "Combinatorics", "combin.mxi", "88-combinatorics-and-combinators", ""),
    ("fp-combinators", "fp.combinators: combinators", "fp/combinators.mxi", "88-combinatorics-and-combinators", ""),
    ("fp-validated", "fp.validated: errors that add up", "fp/validated.mxi", "38-for-comprehensions", ""),
    ("encoding", "Encoding", "encoding.mxi", "30-json", ""),
    ("csv", "CSV: comma-separated values", "csv.mxi", "30-json", ""),
    ("toml", "TOML: configuration files", "toml.mxi", "30-json", ""),
    ("cli", "Command-line arguments", "cli.mxi", "44-the-system-around-your-program", ""),
    ("logging", "Logging", "logging.mxi", "44-the-system-around-your-program", ""),
    ("digest", "Digest: SHA-256 and HMAC (unreviewed)", "digest.mxi", "44-the-system-around-your-program", ""),
    ("uuid", "UUIDs: random version 4 identifiers", "uuid.mxi", "44-the-system-around-your-program", ""),
    ("compress", "Compression: DEFLATE, zlib, gzip (unreviewed)", "compress.mxi", "44-the-system-around-your-program", ""),
    ("yaml", "YAML: a subset for configuration files", "yaml.mxi", "30-json", ""),
    ("xml", "XML: a subset for documents", "xml.mxi", "30-json", ""),
    ("fp-state", "fp.state: the state monad", "fp/state.mxi", "39-state-lenses-monoids", "moxie/gc only"),
    ("fp-reader", "fp.reader: the reader monad", "fp/reader.mxi", "62-reader-writer-continuations", "moxie/gc only"),
    ("fp-writer", "fp.writer: the writer monad", "fp/writer.mxi", "62-reader-writer-continuations", "moxie/gc only"),
    ("fp-cont", "fp.cont: continuations", "fp/cont.mxi", "62-reader-writer-continuations", "moxie/gc only"),
    ("fp-freer", "fp.freer: the freer monad", "fp/freer.mxi", "42-freer-monad", "moxie/gc only"),
    ("fp-trans", "fp.trans: monad transformers", "fp/trans.mxi", "63-transformers", "moxie/gc only"),
]

DECL = re.compile(r"^export\s+(fn|tuple|enum|interface|unit|opaque|type|const)\b")


def signature(lines, i):
    """The declaration starting at line i, up to the body, joined onto one line when a parameter list is split."""
    first = lines[i].rstrip()
    if first.endswith("("):
        parts = [first]
        j = i + 1
        while j < len(lines) and not lines[j].lstrip().startswith(")"):
            parts.append(lines[j].strip())
            j += 1
        if j < len(lines):
            parts.append(lines[j].strip())
        return " ".join(parts).replace("( ", "(")
    return first


def doc_block(lines, i):
    """The `///` lines directly above line i, without the marker."""
    out = []
    j = i - 1
    while j >= 0 and lines[j].lstrip().startswith("///"):
        out.insert(0, lines[j].lstrip()[3:][1:] if lines[j].lstrip()[3:4] == " " else lines[j].lstrip()[3:])
        j -= 1
    return out


def render_doc(doc):
    """Prose paragraphs, and `> ` example lines (with the lines that follow them as output) as code blocks."""
    blocks, para, code, out_lines = [], [], None, []
    def flush_para():
        if para:
            blocks.append(("p", " ".join(para)))
            para.clear()
    for raw in doc + [""]:
        s = raw.rstrip()
        if s.startswith("> "):
            flush_para()
            if code is None:
                code = {"src": [], "out": []}
            code["src"].append(s[2:])
            continue
        if code is not None:
            if s == "":
                blocks.append(("code", code))
                code = None
            else:
                code["out"].append(s)
            continue
        if s == "":
            flush_para()
        else:
            para.append(s)
    flush_para()
    html_out = []
    for kind, val in blocks:
        if kind == "p":
            html_out.append(f"<p>{html.escape(val)}</p>")
        else:
            body = "\n".join(val["src"])
            if val["out"]:
                body += "\n" + "\n".join(val["out"]).strip()
            html_out.append(f"<pre><code>{html.escape(body)}</code></pre>")
    return "\n".join(html_out)


def entries(path):
    lines = open(path, encoding="utf-8").read().split("\n")
    module_doc = [l[3:].strip() for l in lines if l.startswith("//!")]
    items = []
    for i, l in enumerate(lines):
        if DECL.match(l):
            name = re.match(r"^export\s+(?:fn|tuple|enum|interface|unit|opaque|type|const)\s+(?:\[[^\]]*\]\s*)?([A-Za-z_][A-Za-z0-9_]*)", l)
            if not name:
                continue
            sig = signature(lines, i)
            items.append((name.group(1), sig[len("export "):] if sig.startswith("export ") else sig, doc_block(lines, i)))
    return " ".join(module_doc), items


def page(slug, title, src, lesson, note):
    module_doc, items = entries(os.path.join(STD, src))
    head = [
        "---",
        "layout: default",
        "toc: true",
        "terms: false",
        f"title: \"{title}\"",
        "---",
        "",
        f"# {title}",
        "",
        "Part of the [Libraries](index.html) page: each function here is written in moxie, in the `moxie/std` source, and is imported by name.",
        "",
    ]
    if note:
        head += [f"*Available in {note.replace('moxie/gc only', 'moxie/gc')} (the GC-free dialect does not ship this package).*", ""]
    lesson_path = os.path.join(ROOT, "lessons", lesson + ".md")
    if not os.path.exists(lesson_path):          # lessons/ is frozen; newer lessons live in docs/learn
        lesson_path = os.path.join(ROOT, "docs", "learn", lesson + ".md")
    lesson_lines = open(lesson_path, encoding="utf-8").read().split("\n")
    lesson_title = next(l for l in lesson_lines if l.startswith("# ")).lstrip("# ").strip()
    head += [f"*Learn it in the Mixer’s Guide: [{lesson_title}](../learn/{lesson}.html)*", ""]
    if module_doc:
        head += [f"<p>{html.escape(module_doc)}</p>", ""]
    body = []
    for name, sig, doc in items:
        d = render_doc(doc) if doc else "<p><em>No description yet.</em></p>"
        body.append(f"<h3 id=\"{name}\"><code>{html.escape(name)}</code></h3>\n<pre><code>{html.escape(sig)}</code></pre>\n{d}\n")
    if not items:
        body.append("<p><em>No exported declarations.</em></p>")
    return "\n".join(head + ["<div class=\"lib\">", *body, "</div>", ""])


def index():
    rows = []
    # the libraries in alphabetical order by title, then the fp.* packages in alphabetical order by title
    for slug, title, src, lesson, note in sorted(LIBS, key=lambda r: (r[0].startswith("fp-"), r[1].lower())):
        _, items = entries(os.path.join(STD, src))
        rows.append(f"- [{title}]({slug}.html): {len(items)} declared names.")
    return "\n".join([
        "---",
        "layout: default",
        "toc: true",
        "terms: false",
        "title: \"Libraries\"",
        "---",
        "",
        "# Libraries",
        "",
        "Each library is a package you import by name, such as `import stats`. Its functions are written in moxie. Each page lists every exported function with its signature and a description, and the function names link to that description.",
        "",
        *rows,
        "",
    ])


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for slug, title, src, lesson, note in LIBS:
        open(os.path.join(OUT, slug + ".md"), "w", encoding="utf-8").write(page(slug, title, src, lesson, note))
    open(os.path.join(OUT, "index.md"), "w", encoding="utf-8").write(index())
    print("wrote", len(LIBS), "library pages and an index to", OUT)
