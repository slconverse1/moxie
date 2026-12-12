import sys
"""Builds the teaching guide ("Mixer’s Guide") for both dialects from one source, lessons/.

lessons/_toc.txt lists the course:  a line `# Part title` starts a part; every other non-blank line is a lesson file name
(without .md).  A lesson starts with `# Title`.  In a lesson:
  @gc ... @end      text shown only with GC on (labelled "With GC on.")
  @nogc ... @end    text shown only with GC off (labelled "With GC off.")
  ```moxie          a self-contained example, checked by tests/run_learn.py
  ```output         the exact output of the example above it (checked)
  ```error          a substring of the compile or run-time error the example above it must print
  ```moxie-nocheck  a snippet that is shown but not run
Writes docs/learn/ (one page per lesson, plus an index; GC-on and GC-off text is labelled inline).   Run: python3 tools/make_learn.py
"""
import os, re, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "lessons")


SHORT = {}   # lesson slug -> the shorter label the TOC, sidebar and index show ("file | Label" in _toc.txt)


def toc():
    parts, cur = [], None
    for line in open(os.path.join(SRC, "_toc.txt"), encoding="utf-8").read().split("\n"):
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("# "):
            cur = (line[2:].strip(), [])
            parts.append(cur)
        else:
            name, _, short = line.partition("|")
            name, short = name.strip(), short.strip()
            if short:
                SHORT[name] = short
            cur[1].append(name)
    return parts


def dialect_text(text, gc):
    """Apply @gc / @nogc ... @end."""
    out, keep, stack = [], True, None
    for line in text.split("\n"):
        s = line.strip()
        if s in ("@gc", "@nogc"):
            assert stack is None, "nested @gc/@nogc"
            stack = s
            keep = (s == "@gc") == gc
        elif s == "@end":
            assert stack is not None, "@end without @gc/@nogc"
            stack, keep = None, True
        elif keep:
            out.append(line)
    assert stack is None, "unterminated @gc/@nogc"
    return "\n".join(out)


def labelled(text):
    """One page for both modes: @nogc blocks get a 'With GC off' label and @gc blocks a 'With GC on' label;
    unmarked text is shared by both modes."""
    out, stack = [], None
    for line in text.split("\n"):
        s = line.strip()
        if s in ("@gc", "@nogc"):
            assert stack is None, "nested @gc/@nogc"
            stack = s
            out.append("**With GC on.**" if s == "@gc" else "**With GC off.**")
            out.append("")
        elif s == "@end":
            assert stack is not None, "@end without @gc/@nogc"
            stack = None
            out.append("")
        else:
            out.append(line)
    assert stack is None, "unterminated @gc/@nogc"
    return "\n".join(out)


def title_of(text):
    m = re.match(r"# (.+)", text)
    assert m, "a lesson starts with # Title"
    return m.group(1).strip()


def render(text):
    return finish(labelled(text))


def render_mode(text, gc):
    """One mode's view of a lesson (only the blocks for that mode, no labels): used by tests/run_learn.py."""
    return finish(dialect_text(text, gc))


def finish(text):
    text = re.sub(r"^```(moxie|toml|sql)\n//! file: (\S+)\n", lambda mm: f"**`{mm.group(2)}`**\n\n```{mm.group(1)}\n", text, flags=re.M)   # a supporting file is shown with its name
    text = re.sub(r"^//! .*\n", "", text, flags=re.M)             # directives for the test runner
    text = re.sub(r"^```moxie-nocheck$", "```moxie-nocheck", text, flags=re.M)   # shown, not run: the runner skips it
    text = re.sub(r"^```output$", "**Output:**\n\n```", text, flags=re.M)
    text = re.sub(r"^```error$", "**The compiler says:**\n\n```", text, flags=re.M)
    return text


def links_table():
    """key -> page address (relative to the Guide's folder), from lessons/_links.txt"""
    out = {}
    for line in open(os.path.join(SRC, "_links.txt"), encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("//"):
            k, v = line.split(":", 1)
            assert k.strip() not in out, "duplicate key in _links.txt: " + k.strip()
            out[k.strip()] = v.strip()
    return out


_POS = {}


def num_of(s):
    """A lesson's number is its place in the guide's table of contents (1, 2, 3, ...), the same in the nav, the index and the
    lesson heading. The file-name prefix is only an id and is not shown."""
    return str(_POS[s])


def resolve(text, where, links, nums, titles):
    """Replace {{L:key}} (address), {{N:key}} (number) and {{T:key}} (title) with the table's values."""
    def sub(m):
        kind, key = m.group(1), m.group(2)
        table = {"L": links, "N": nums, "T": titles}[kind]
        if key not in table:
            raise SystemExit(f"{where}: no lesson with key `{key}` (in lessons/_links.txt)")
        return table[key]
    return re.sub(r"\{\{([LNT]):([\w-]+)\}\}", sub, text)


def spec_lines():
    """lesson slug -> [(section id, heading text)] from lessons/_spec.txt and the Spec's own headings"""
    heads = {}
    for m in re.finditer(r"^## (\S+)\. (.+?) \{#(s\w+)\}", open(os.path.join(ROOT, "docs", "spec.md"), encoding="utf-8").read(), re.M):
        heads[m.group(3)] = (m.group(1), m.group(2))
    out = {}
    for l in open(os.path.join(SRC, "_spec.txt"), encoding="utf-8"):
        l = l.strip()
        if l and not l.startswith("//"):
            k, v = l.split(":", 1)
            out[k.strip()] = [(x.strip(), heads[x.strip()]) for x in v.split(",")]
    return out


def lessons():
    """[(part title, [(slug, title, source text)])]"""
    out = []
    for ptitle, names in toc():
        ls = []
        for n in names:
            t = open(os.path.join(SRC, n + ".md"), encoding="utf-8").read()
            ls.append((n, title_of(t), t))
        out.append((ptitle, ls))
    return out


def build():
    base = os.path.join(ROOT, "docs", "learn")
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    # the old address of a renamed lesson redirects to the new page
    with open(os.path.join(base, "60-the-two-dialects.html"), "w", encoding="utf-8") as f:
        f.write('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>Moved</title>\n'
                '<meta http-equiv="refresh" content="0; url=60-gc-on-and-off.html">\n'
                '<link rel="canonical" href="60-gc-on-and-off.html"></head>\n'
                '<body><p>This lesson has moved to <a href="60-gc-on-and-off.html">Moxie with GC on and off, side by side</a>.</p></body></html>\n')
    name = "moxie"
    parts = lessons()
    flat = [(p, s, t, txt) for p, ls in parts for (s, t, txt) in ls]
    dia = "learn: true\n"
    # the sidebar: one list per dialect, in docs/_includes, shared by every lesson page
    nav = ["<ul>"]
    nav.append('<li class="back"><a href="index.html">MOXIE MIXER’S GUIDE</a></li>')
    _POS.clear()
    _POS.update({s_: i + 1 for i, (p_, s_, t_, txt_) in enumerate(flat)})
    k = 0
    for p, ls in parts:
        nav.append(f'<li class="part">{p}</li>')
        for s, t, _ in ls:
            k += 1
            nav.append(f'<li><a href="{s}.html">{num_of(s)}. {SHORT.get(s, t)}</a></li>')
    nav.append("</ul>")
    inc = os.path.join(ROOT, "docs", "_includes")
    os.makedirs(inc, exist_ok=True)
    open(os.path.join(inc, "learn-nav.html"), "w", encoding="utf-8").write("\n".join(nav) + "\n")
    idx = [f"---\nlayout: default\n{dia}title: \"{name.capitalize()} Mixer’s Guide\"\n---\n# {name.upper()} MIXER’S GUIDE\n"]
    idx.append(open(os.path.join(SRC, "_intro.md"), encoding="utf-8").read().strip().replace("{{name}}", name) + "\n")
    n = 0
    import html as _html, re as _re
    def _code(text):
        # escape, then turn `code` spans into <code> so the HTML list reads the same as before
        return _re.sub(r"`([^`]+)`", lambda m: "<code>" + _html.escape(m.group(1)) + "</code>", text) if "`" in text else _html.escape(text)
    for p, ls in parts:
        idx.append(f"\n## {p}\n")
        # HTML list with an explicit start number, so numbering continues across sections
        # and does not restart at 1 on small screens
        idx.append(f'<ol class="lessons" start="{num_of(ls[0][0])}">')
        for s, t, _ in ls:
            n += 1
            idx.append(f'<li><a href="{s}.html">{_code(SHORT.get(s, t))}</a></li>')
        idx.append("</ol>")
    open(os.path.join(base, "index.md"), "w", encoding="utf-8").write("\n".join(idx) + "\n")
    sl = spec_lines()
    links = links_table()
    nums = {re.sub(r'^[0-9]+[a-z]?-', '', s): num_of(s) for (p, s, t, txt) in flat}
    titles = {re.sub(r'^[0-9]+[a-z]?-', '', s): t for (p, s, t, txt) in flat}
    for s_ in flat:
        assert re.sub(r'^[0-9]+[a-z]?-', '', s_[1]) in links, "no _links.txt entry for " + s_[1]
    for i, (p, s, t, txt) in enumerate(flat):
        body = render(txt).replace("{{FP}}", "../")   # the FP Overview sits at the site root
        body = resolve(body, s + ".md", links, nums, titles)
        if s in sl:
            refs = ", ".join(f"[{h[1]}](../spec.html#{sid})" for sid, h in sl[s])
            body = re.sub(r"^(# .+)$", lambda m: m.group(1) + f"\n\nIn the Spec: {refs}\n{{: .specref}}", body, 1, flags=re.M)
        body = re.sub(r"^# (.+)$", lambda m: f"# {num_of(s)}. {m.group(1)}", body, 1, flags=re.M)
        nv = []
        if i > 0:
            nv.append(f"[← {flat[i - 1][2]}]({flat[i - 1][1]}.html)")
        nv.append("[Contents](./)")
        if i + 1 < len(flat):
            nv.append(f"[{flat[i + 1][2]} →]({flat[i + 1][1]}.html)")
        page = f"---\nlayout: default\n{dia}title: \"{t} · {name.capitalize()} Mixer’s Guide\"\n---\n{body.rstrip()}\n\n---\n\n" + " · ".join(nv) + "\n"
        open(os.path.join(base, s + ".md"), "w", encoding="utf-8").write(page)
    return len(flat)


if __name__ == "__main__":
    print(str(build()) + " lessons")
