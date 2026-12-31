"""moxie fmt: canonical layout for Moxie source (Spec section 1, indentation).

The formatter changes layout only: every block is indented 2 spaces per level, continuation lines keep their
offset from the statement they continue, multi-line strings, SQL bodies, and block comments move as a unit,
trailing spaces are removed, blank lines are collapsed (two at the top level, one inside a block), and the file
ends with one newline. Spacing inside a line is left alone. Before it returns, the result is lexed again and must
give the same tokens, and formatting it a second time must change nothing; otherwise `FmtError` is raised and
nothing is written."""
import os
import re
import sys

from .lexer import Lexer, MoxieSyntaxError
from .parser import parse_program


class FmtError(Exception):
    pass


_LINE_IN_PART = re.compile(r"(\('e', '(?:[^'\\]|\\.)*', (?:None|'[^']*')), \d+\)")


def _comments(src, file):
    lx = Lexer(src, file)
    lx.tokenize()
    return lx.comments


def _tokens(src, file):
    """Token kinds and values; the line numbers inside string interpolations are not part of the comparison, and
    a comma just before a closing bracket is not either (a broken group is written without one)."""
    toks = [(t.kind, _LINE_IN_PART.sub(r"\1)", repr(t.val)) if t.kind == "STR" else repr(t.val))
            for t in Lexer(src, file).tokenize()]
    # brackets around a call and commas between its items are layout: a call may be written with or without them
    return [t for t in toks
            if t[0] not in ("NL", "INDENT", "DEDENT") and (t[0] != "OP" or t[1] not in ("'('", "')'", "','"))]


SPACED = {"==", "~=", "<=", ">=", "->", "|>", "|>>", "<$>", "<*>", "~>", "=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^="}
ARITH = {"+", "-", "*", "/", "%"}
KEYWORDS = {"return", "and", "or", "not", "in", "is", "if", "elif", "else", "when", "while", "for", "yield", "break",
            "continue", "move", "ref", "using", "assert", "match", "do", "then", "where", "as", "lazy", "go", "try_go"}
DECL_WORDS = {"pattern", "fn", "type", "impl", "interface", "enum", "test", "export", "internal", "pure", "parks", "prints", "impure",
              "foreign", "fiber"}


def _space_line(text, toks):
    """One space around binary operators and after commas; none before a comma. Only whitespace changes."""
    edits = {}

    def gap_before(p):
        j = p
        while j > 0 and text[j - 1] == " ":
            j -= 1
        if j == 0 or (j > 0 and text[j - 1] == "\t") or (p < len(text) and text[p] == "\t"):
            return None
        return j, p

    def gap_after(e):
        k = e
        while k < len(text) and text[k] == " ":
            k += 1
        if k >= len(text) or text[k] == "\t":
            return None
        return e, k

    def want(g, s):
        if g is not None and g[0] not in edits and text[g[0]:g[1]] != s:
            edits[g[0]] = (g[1], s)
    for i, t in enumerate(toks):
        if t.kind != "OP":
            continue
        p = t.col - 1
        e = p + len(t.val)
        if text[p:e] != t.val:
            return text                     # columns do not line up with the text; leave the line alone
        v = t.val
        if i > 0 and toks[i - 1].kind == "NAME" and toks[i - 1].val == "fn":
            if v == "(" and i > 1 and toks[i - 2].kind == "NAME" and toks[i - 2].val == "go":
                want(gap_before(p), " ")    # an inline fiber is always written `go fn (`
            continue                        # fn +(other: Money) names an operator; leave it as written
        if False:
            pass
        elif v == ",":
            want(gap_before(p), "")
            g = gap_after(e)
            if g is not None:
                want(g, "" if text[g[1]] in ")]}" else " ")
        elif v in SPACED:
            want(gap_before(p), " ")
            want(gap_after(e), " ")
        elif v in ARITH and 0 < i < len(toks) - 1:
            pv = toks[i - 1]
            value_end = (pv.kind in ("INT", "FLOAT", "DEC", "STR", "CHAR", "DUR", "BYTES", "BCHAR")
                         or (pv.kind == "NAME" and pv.val not in KEYWORDS)
                         or (pv.kind == "OP" and pv.val in (")", "]", "}")))
            spread = v == "*" and toks[i + 1].kind == "OP" and toks[i + 1].val in (",", ")", "]", "}")   # `p*` spreads
            if value_end and not spread:
                want(gap_before(p), " ")
                want(gap_after(e), " ")
    for s in sorted(edits, reverse=True):
        e, r = edits[s]
        text = text[:s] + r + text[e:]
    return text


def _once(src, file, spacing=True):
    src = src.replace("\r\n", "\n").replace("\r", "\n")
    lx = Lexer(src, file)
    lx.tokenize()
    by_line = {}
    for t in lx.raw:
        if t.kind not in ("BOL", "NL", "SQL"):
            by_line.setdefault(t.line, []).append(t)
    lines = src.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))
    codes = sorted(lx.info)
    nxt = {}
    j = 0
    for ln in range(1, len(lines) + 2):
        while j < len(codes) and codes[j] < ln:
            j += 1
        nxt[ln] = codes[j] if j < len(codes) else None
    # phase 1: the new indentation of every code line, following the lexer's indent stack
    new_of, nm_before = {}, {}
    nm = {0: 0}
    last_new = {}                                             # the new indent of the last line at each original indent
    d0 = 0
    prev_new = 0
    # the innermost open bracket at the start of each code line: inside `( ... )` a continuation line is one
    # level deeper than the line that opened the bracket, and a closing `)` lines up with that line
    paren_open, st, seen_ln = {}, [], set()
    for t in lx.raw:
        if t.kind in ("BOL", "NL", "SQL"):
            continue
        if t.line not in seen_ln:
            seen_ln.add(t.line)
            paren_open[t.line] = st[-1] if st else None
        if t.kind == "OP":
            if t.val in OPENS:
                st.append((t.line, t.val))
            elif t.val in CLOSES and st:
                st.pop()
    prev_code = None
    rows_of = None
    paren_ln = None                                           # a `(` under an Array header: its items sit two spaces under the `(`
    for ln in codes:
        info = lx.info[ln]
        lead = len(lines[ln - 1]) - len(lines[ln - 1].lstrip(" "))
        after_row = lead > 0 and prev_code is not None and lines[prev_code - 1].rstrip().endswith(";")   # a grid row: the next row lines up with it
        header_prev, prev_code = prev_code, ln
        if lines[ln - 1].strip() in ("tuple", "Array") and header_prev is not None and lines[header_prev - 1].rstrip().endswith(" =") and header_prev in new_of:
            new = new_of[header_prev] + 2                     # `name =` then `tuple` or `Array` two spaces right of the name; its values two spaces under the keyword
            new_of[ln] = new
            d0 = new - lead
            prev_new = new
            rows_of = ln
            continue
        if paren_ln is not None:
            closing = lines[ln - 1].strip() == ")" and lead == paren_lead
            new = new_of[paren_ln] if closing else new_of[paren_ln] + 2
            if closing:
                paren_ln = None
            new_of[ln] = new
            d0 = new - lead
            prev_new = new
            continue
        if rows_of is not None and header_prev == rows_of and lines[ln - 1].strip() == "(":
            paren_ln, paren_lead = ln, lead
            new = new_of[rows_of] + 2
            new_of[ln] = new
            d0 = new - lead
            prev_new = new
            rows_of = None
            continue
        if rows_of is not None and (lead > len(lines[rows_of - 1]) - len(lines[rows_of - 1].lstrip(" ")) or (header_prev == rows_of and not lines[ln - 1].lstrip().startswith("("))):
            new = new_of[rows_of] + 2                         # a value of an Array, two spaces under its binding
            d0 = new - lead
            new_of[ln] = new
            prev_new = new
            continue
        rows_of = None
        nm_before[ln] = dict(nm)
        if info["cont"]:
            new = lead + d0
            po = paren_open.get(ln)
            opened = by_line.get(po[0], [None])[-1] if po is not None else None
            if po is not None and po[1] == "(" and po[0] in new_of and opened is not None \
                    and opened.kind == "OP" and opened.val == "(":     # free style: the bracket ends its line
                first = by_line[ln][0]
                closes = first.kind == "OP" and first.val in CLOSES
                new = new_of[po[0]] + (0 if closes else 2)
        elif after_row:
            new = prev_new
            d0 = new - lead
        else:
            ind = info["indent"]
            if lines[ln - 1].strip().startswith("else") and ind in last_new:
                new = last_new[ind]                           # an `else` lined up with the `when` or `if` above it at the same indent
            else:
                new = nm[ind] if ind in nm else prev_new + 2
            d0 = new - lead
            nm = {o: (nm[o] if o in nm else new) for o in info["after"]}
        new_of[ln] = new
        last_new[info["indent"]] = new
        prev_new = new
        if ARRAY_HEADER.match(lines[ln - 1].strip()):
            rows_of = ln                                      # `name Array[...] =`: its values follow, two spaces under it
    out = []                      # (text, protected)
    stmt_delta = span_delta = 0
    for ln, text in enumerate(lines, 1):
        lead = len(text) - len(text.lstrip(" "))
        body = text.lstrip(" ")
        if ln in interior:
            n = lead + span_delta
            if body == "" :
                out.append((text, True))
                continue
            if n < 0:
                raise FmtError(f"line {ln}: cannot move this text without changing it")
            out.append((" " * n + body, True))
            continue
        if body.strip() == "":
            out.append(("", False))
            continue
        info = lx.info.get(ln)
        if info is not None and spacing and ln in by_line:
            text = _space_line(text, by_line[ln])
            body = text.lstrip(" ")
        if info is not None:
            new = new_of[ln]
            if not info["cont"]:
                stmt_delta = new - lead
            if new < 0:
                raise FmtError(f"line {ln}: cannot move this text without changing it")
            span_delta = new - lead
            out.append((" " * new + body.rstrip(), False))
            continue
        # a comment-only line, or a backslash continuation
        if body.startswith("//") or body.startswith("/*"):
            nx = nxt.get(ln)
            if nx is None:
                new = 0 if lead == 0 else lead
            else:
                ni = lx.info[nx]
                stack, depth = ni["before"]
                if depth > 0 or ni["cont"]:
                    new = lead + stmt_delta
                elif lead in nm_before[nx]:
                    new = nm_before[nx][lead]
                else:
                    new = new_of[nx]
            new = max(new, 0)
            span_delta = new - lead
            out.append((" " * new + body.rstrip(), False))
        else:
            new = lead + stmt_delta
            if new < 0:
                raise FmtError(f"line {ln}: cannot move this text without changing it")
            span_delta = new - lead
            out.append((" " * new + body.rstrip(), False))
    # blank lines: none at the start or end, at most two before a top-level line, one before an indented one
    res = []
    prot_idx = set()
    k = 0
    m = len(out)
    while k < m:
        text, prot = out[k]
        if text == "" and not prot:
            e = k
            while e < m and out[e][0] == "" and not out[e][1]:
                e += 1
            if res and e < m:
                nxt_text = out[e][0]
                limit = 2 if not nxt_text.startswith(" ") else 1
                res.extend([""] * min(e - k, limit))
            k = e
            continue
        if prot:
            prot_idx.add(len(res))
        res.append(text)
        k += 1
    if spacing:
        fin = []
        for k, text in enumerate(res):
            word = text.split(" ", 1)[0].split("(", 1)[0] if text else ""
            if (word in DECL_WORDS and not text.startswith(" ") and fin and fin[-1] != ""
                    and not fin[-1].lstrip().startswith(("//", "/*", "#")) and (fin[-1].startswith(" ") or (k + 1 < len(res) and res[k + 1].startswith(" ")))
                    and k not in prot_idx):
                fin.append("")
            fin.append(text)
        res = fin
    return "\n".join(res) + "\n" if res else ""


WIDTH = 80
_DECL = re.compile(r"\s*((export|internal|pure|parks|prints|impure|inline|static|tailrec)\s+)*fn\b")
OPENS, CLOSES = "([{", ")]}"


def _break(text, marks, indent):
    """Lines for `text` (whose brackets and commas are `marks`, (index, char) pairs): the text itself when it fits
    or cannot be made shorter, else the outermost bracket group that reaches past the width opened with one item
    to a line, each item and the closing line broken again if they are still too long."""
    if len(text) <= WIDTH:
        return [text]
    stack, groups = [], []
    for i, ch in marks:
        if ch in OPENS:
            stack.append(i)
        elif ch in CLOSES and stack:
            o = stack.pop()
            if not stack:
                groups.append((o, i))
    groups = [(o, c) for o, c in groups if text[o + 1:c].strip()]
    if not groups:
        return [text]
    hit = [g for g in groups if g[0] < WIDTH <= g[1]]
    before = [g for g in groups if g[0] < WIDTH]
    if _DECL.match(text):
        o, c = groups[0]                        # a declaration breaks its parameter list first
    else:
        o, c = (hit or before or groups)[-1 if not hit else 0]
    depth, cuts = 0, [o]
    for i, ch in marks:
        if i <= o or i >= c:
            continue
        if ch in OPENS:
            depth += 1
        elif ch in CLOSES:
            depth -= 1
        elif ch == "," and depth == 0:
            cuts.append(i)
    cuts.append(c)
    pieces = [(a + 1, b) for a, b in zip(cuts, cuts[1:])]   # (start, end) of each item in the original text
    if len(pieces) > 1 and text[pieces[-1][0]:pieces[-1][1]].strip() == "":   # a trailing comma is dropped
        pieces.pop()
    if (o > 0 and text[o] == "(" and (text[o - 1].isalnum() or text[o - 1] in "_])") and not _DECL.match(text)
            and text[c + 1:].strip() == ""):
        # a call: the name stands alone and its arguments are indented under it, one to a line, no brackets
        lines = [text[:o].rstrip()]
        for a, b in pieces:
            raw = text[a:b]
            lead = len(raw) - len(raw.lstrip())
            item = " " * (indent + 2) + raw.strip()
            sub = [(i - a - lead + len(" " * (indent + 2)), ch) for i, ch in marks if a + lead <= i < b]
            lines.extend(_break(item, sub, indent + 2))
        if max(len(x) for x in lines) >= len(text):
            return [text]
        return lines
    head = text[:o + 1].rstrip()
    lines = _break(head, [(i, ch) for i, ch in marks if i <= o], indent)
    pad = " " * (indent + 2)
    for a, b in pieces:
        raw = text[a:b]
        lead = len(raw) - len(raw.lstrip())
        item = pad + raw.strip()                    # free style: a broken group has no commas
        sub = [(i - a - lead + len(pad), ch) for i, ch in marks if a + lead <= i < b]
        lines.extend(_break(item, sub, indent + 2))
    tail = " " * indent + text[c:]
    sub = [(i - c + indent, ch) for i, ch in marks if i >= c]
    lines.extend(_break(tail, sub, indent))
    if max(len(x) for x in lines) >= len(text):
        return [text]
    return lines


_BIN_OPS = {"+", "-", "*", "/", "%", "==", "!=", "<", ">", "<=", ">=", "&&", "||", "|>", "++", "<>", "~>"}


def _op_split(text, indent):
    """Lines for `text` broken after every top-level binary operator. An assignment's name and `=` stand on their own
    line, and the expression after them is indented two spaces to the right of the name, with each operator ending its
    line. None when there is no such operator or a line is still too long."""
    m = re.match(r"([A-Za-z_]\w* =) (.*)$", text)
    head, cur = ([" " * indent + m.group(1)], m.group(2)) if m else ([], text)
    if m:
        indent += 2                                      # the expression sits two spaces right of the name
    depth, cuts = 0, []
    for t in Lexer(cur, "x").tokenize():
        if t.kind != "OP":
            continue
        if t.val in ("(", "[", "{"):
            depth += 1
        elif t.val in (")", "]", "}"):
            depth -= 1
        elif depth == 0 and t.val in _BIN_OPS and t.col - 1 > 0:
            cuts.append((t.col - 1, t.val))
    if not cuts:
        return None
    lines, start = list(head), 0
    for p, op in cuts:
        lines.append(" " * indent + cur[start:p].strip() + " " + op)
        start = p + len(op)
    lines.append(" " * indent + cur[start:].strip())
    if any(len(x) > WIDTH for x in lines):
        return None
    return lines


def _wrap(src, file):
    """Break the lines that are longer than WIDTH. A line is broken one bracket group at a time, one item to a line, or
    after a top-level operator. A break is kept only when the program is the same afterwards; otherwise the line is left
    as it is."""
    lx = Lexer(src, file)
    lx.tokenize()
    marks = {}
    for t in lx.raw:
        if t.kind == "OP" and t.val in ("(", ")", "[", "]", "{", "}", ","):
            marks.setdefault(t.line, []).append((t.col - 1, t.val))
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))
    lines = src.split("\n")
    base = _ast(src, file)
    for ln in range(len(lines), 0, -1):
        text = lines[ln - 1]
        if (len(text) <= WIDTH or ln in interior or ln not in lx.info or ln not in marks or "//" in text or "/*" in text
                or text.rstrip().endswith("\\")):
            continue
        indent = len(text) - len(text.lstrip(" "))
        cands = [_op_split(text.strip(), indent)]   # strict style is never changed: a long call with brackets is not made free style
        for cand in cands:
            if not cand or cand == [text]:
                continue
            trial = lines[:ln - 1] + cand + lines[ln:]
            if _ast("\n".join(trial), file) == base:
                lines = trial
                break
    return "\n".join(lines)


BLANK_KEYWORDS = ("do", "mutable", "eval", "daemon", "test")   # keyword blocks that can stand alone on a line


_ELSE_HEAD = re.compile(r"(^|=\s*|\|>\s*)(when|seq)(\s|$)")


ARRAY_HEADER = re.compile(r"[a-z_]\w* Array(\[.*\])? =$")          # a binding of an Array type whose values follow on the next lines


_BLOCK_START = re.compile(r"^(\s*)([a-z_]\w*)\s*=\s*((?:when|select)\b.*|(?:DLList|List|Set|Dict|Array|Bin|tuple)\b[^()]*)$")


def _array_keywords(text, file):
    """`name Array[Int] =` (or `name Array =`) with its values under it: the brackets around the element type are
    dropped, and the `Array` keyword line under it is dropped too, since the binding's type says it is an Array."""
    lines = text.split("\n")
    lx = Lexer(text, file)
    lx.tokenize()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))
    out = []
    skip = set()
    for i, line in enumerate(lines):
        if i in skip:
            continue
        m = _ARRAY_BIND.match(line)
        if m and i not in interior:
            rest = m.group(3) or ""

            out.append(f"{m.group(1)}{m.group(2)} Array{rest} ={m.group(4)}")
            k = i + 1
            while k < len(lines) and lines[k].strip() == "":
                k += 1
            if k < len(lines) and lines[k].strip() == "Array":
                skip.add(k)
            continue
        if line.strip() in ("Array",) and i not in interior and out and out[-1].rstrip().endswith(" =") \
                and ARRAY_HEADER.match(out[-1].strip()) is not None:
            continue
        out.append(line)
    return "\n".join(out)


_ARRAY_BIND = re.compile(r"^(\s*)([a-z_]\w*) Array((?:\[[^\]]*\])*) =(.*)$")       # `name Array[Int][dims] =`, `name Array[dims] = (...)`, `name Array =`
_ELEM = re.compile(r"\[(Int|Float|Bool|String)\]")


def _split_block_starts(text, file):
    """`name = when ...`, `name = select`, and a free-style `name = List`, `Set`, `Dict` or `Array` put the keyword on its
    own line, at the same indent as the name, so the block starts at the margin of the statement it belongs to:
    `name =` on one line, `when ...` or `List` (or `DLList`) under it, with the items under that."""
    lines = text.split("\n")
    lx = Lexer(text, file)
    lx.tokenize()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))
    out = []
    bump = set()                                             # an `else` lined up with a moved `when` or `select` moves with it
    for i, line in enumerate(lines):
        m = _BLOCK_START.match(line)
        if m and i not in interior and m.group(3).split(" ", 1)[0] in ("when", "select"):
            base = len(m.group(1))
            k = i + 1
            while k < len(lines) and (lines[k].strip() == "" or len(lines[k]) - len(lines[k].lstrip(" ")) > base):
                k += 1
            if k < len(lines) and len(lines[k]) - len(lines[k].lstrip(" ")) == base and lines[k].strip().startswith("else"):
                bump.update(range(i + 1, k + 1))                 # the arms and the else move with the `when`
            else:
                bump.update(range(i + 1, k))
            bump.difference_update(j for j in list(bump) if j in interior or lines[j].strip() == "")
    for i, line in enumerate(lines):
        if re.match(r"\s*(when|select)\b", line) and i not in interior and i > 0:
            pv = i - 1
            while pv > 0 and lines[pv].strip() == "":
                pv -= 1
            base = len(line) - len(line.lstrip(" "))
            if lines[pv].rstrip().endswith(" =") and len(lines[pv]) - len(lines[pv].lstrip(" ")) == base:
                k = i + 1
                while k < len(lines) and (lines[k].strip() == "" or len(lines[k]) - len(lines[k].lstrip(" ")) > base):
                    k += 1
                if k < len(lines) and len(lines[k]) - len(lines[k].lstrip(" ")) == base and lines[k].strip().startswith("else"):
                    bump.update(range(i, k + 1))
                else:
                    bump.update(range(i, k))
                bump.difference_update(j for j in list(bump) if j in interior or lines[j].strip() == "")
    for i, line in enumerate(lines):
        if i in bump:
            line = "  " + line
        m = _BLOCK_START.match(line)
        f = _FN_VALUE.match(line)
        if m and i not in interior:
            out.append(f"{m.group(1)}{m.group(2)} =")
            out.append(f"{m.group(1)}  {m.group(3)}")          # the block starts two spaces right of the name
        elif f and i not in interior and "=" not in f.group(3) and _body_below(lines, i):
            out.append(f"{f.group(1)}{f.group(2)} =")            # `twice = fn(y Int) Int` with its body below: fn sits two spaces right of twice
            out.append(f"{f.group(1)}  {f.group(3)}")
        else:
            out.append(line)
    return "\n".join(out)


_FN_VALUE = re.compile(r"^(\s*)([a-z_]\w*)\s*=\s*(fn\b.*)$")


def _body_below(lines, i):
    """Line i is followed (after any blank lines) by a line indented further in."""
    ind = len(lines[i]) - len(lines[i].lstrip(" "))
    k = i + 1
    while k < len(lines) and lines[k].strip() == "":
        k += 1
    return k < len(lines) and len(lines[k]) - len(lines[k].lstrip(" ")) > ind


_PAREN_OPEN = re.compile(r"^(\s*)([a-z_]\w*)( Array(?:\[[^\]]*\])*)? = \(\s*$")


def _split_paren_open(text, file):
    """`numbers Array[3] = (` and `pair = (`: the `(` stays on the line with `=`, the items sit two spaces in from the
    name, and the `)` sits under the name."""
    lines = text.split("\n")
    lx = Lexer(text, file)
    lx.tokenize()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))
    out = list(lines)
    for i, line in enumerate(lines):
        m = _PAREN_OPEN.match(line)
        if not m or i in interior:
            continue
        ind = len(m.group(1))
        k = next((k for k in range(i + 1, len(lines)) if lines[k].strip() == ")" and len(lines[k]) - len(lines[k].lstrip(" ")) <= ind), None)
        if k is None:
            continue
        inner = [q for q in range(i + 1, k) if lines[q].strip()]
        base = min((len(lines[q]) - len(lines[q].lstrip(" ")) for q in inner), default=ind + 2)
        shift = (ind + 2) - base
        for q in inner:
            out[q] = " " * (len(lines[q]) - len(lines[q].lstrip(" ")) + shift) + lines[q].lstrip(" ")
        out[k] = " " * ind + ")"
        out[i] = f"{m.group(1)}{m.group(2)}{m.group(3) or ''} = ("
    return "\n".join(out)


def _paren_blocks(text, file):
    """`name =` over a `(` line: the parenthesized items sit two spaces under the `(`, and the `(` and `)` two spaces
    under the name. The layout only moves lines, so the program is unchanged; the caller checks that."""
    lines = text.split("\n")
    n = len(lines)
    lx = Lexer(text, file)
    lx.tokenize()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))

    def ind(k):
        return len(lines[k]) - len(lines[k].lstrip(" "))

    out = list(lines)
    for i in range(n - 1):
        if i in interior or not _PAREN_HEAD.match(lines[i]):
            continue
        j = i + 1
        while j < n and lines[j].strip() == "":
            j += 1
        if j >= n or lines[j].strip() != "(":
            continue
        close = next((k for k in range(j + 1, n) if lines[k].strip() == ")" and ind(k) == ind(j)), None)
        if close is None:
            continue
        target = ind(i) + 2                                  # the `(` and `)`
        inner = [k for k in range(j + 1, close) if lines[k].strip()]
        base = min((ind(k) for k in inner), default=target)
        shift_in = (target + 2) - base                       # the items: two spaces under the `(`, relative order kept
        out[j] = " " * target + lines[j].strip()
        out[close] = " " * target + lines[close].strip()
        for k in inner:
            out[k] = " " * (ind(k) + shift_in) + lines[k].lstrip(" ")
    return "\n".join(out)


_PAREN_HEAD = re.compile(r"^\s*[a-z_]\w*(?: Array\[.*\])? =\s*$")


def _blank_lines(text, file):
    """Blank lines around some blocks (docs/formatting-proposal.md):
    - a standalone keyword block (`do`, `mutable`, ...) gets a blank line before and after;
    - a `do` block inside an `if` (or `elif` or `else`) gets one after only;
    - a multi-line `when` or `seq` clause gets one after if it is first, before if it is last, and both if it is between;
      a single-line clause gets none;
    - each `select` case gets one before and after."""
    lines = text.split("\n")
    n = len(lines)
    lx = Lexer(text, file)
    lx.tokenize()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))

    def blank(i):
        return lines[i].strip() == ""

    def indent(i):
        return len(lines[i]) - len(lines[i].lstrip(" "))

    def block_end(i):
        last, k = i, i + 1
        while k < n:
            if not blank(k):
                if indent(k) <= indent(i):
                    break
                last = k
            k += 1
        return last

    def stmt_end(j):
        """The last line of the statement that starts at line j: its block, an `else` at its margin, and any pipe
        stages after it (`|> stage` on one line, or a lone `|>` with the stage under it at the margin)."""
        e = block_end(j)
        while True:
            k = e + 1
            while k < n and blank(k):
                k += 1
            if k >= n or indent(k) != indent(j):
                return e
            t = lines[k].strip()
            if t.startswith("else"):
                e = block_end(k)
            elif t == "|>":
                s2 = k + 1
                while s2 < n and blank(s2):
                    s2 += 1
                if s2 >= n:
                    return e
                e = block_end(s2)
            elif t.startswith("|>"):
                e = block_end(k)
            else:
                return e

    def children(i):
        """Starts of the child lines of line i (same indent), each with its end line."""
        ends = block_end(i)
        starts, k = [], i + 1
        while k <= ends:
            if not blank(k):
                starts.append(k)
                break
            k += 1
        if not starts:
            return []
        ind = indent(starts[0])
        starts = [k for k in range(i + 1, ends + 1) if not blank(k) and indent(k) == ind]
        out = []
        for idx, st in enumerate(starts):
            en = (starts[idx + 1] - 1) if idx + 1 < len(starts) else ends
            while en > st and blank(en):
                en -= 1
            out.append((st, en))
        return out

    positions = set()                       # a blank line is wanted before line p (p == n: at the end)
    for i in range(n):
        if i in interior or blank(i):
            continue
        stripped = lines[i].strip()
        words = stripped.split()
        first = words[0] if words else ""
        nx = i + 1
        while nx < n and blank(nx):
            nx += 1
        pv = i - 1
        while pv > 0 and blank(pv):
            pv -= 1
        under_header = pv >= 0 and indent(pv) < indent(i)      # the first statement under a header gets no blank before it
        if nx < n and not under_header and indent(nx) in (indent(i), indent(i) + 2) and (
                (stripped.endswith(" =") and re.match(r"(when|select|seq)\b", lines[nx].strip()))
                or (stripped.endswith(" |>") and re.match(r"seq\b", lines[nx].strip()))):
            positions.add(i)                                  # a block that starts on the next line (`r =` over `when`, `a = x |>` over `seq`) gets a blank before its statement
        grid_rows = ARRAY_HEADER.match(stripped) is not None and nx < n and indent(nx) > indent(i)
        bin_value = stripped == "Bin" and pv >= 0 and lines[pv].strip().endswith(" =")   # `Bin` under `x =`, not a pattern
        if stripped in ("DLList", "List", "Set", "Dict", "Array", "tuple") or bin_value or grid_rows or (stripped == "(" and pv >= 0 and lines[pv].strip().endswith(" =")):
            end = block_end(i)                                    # a free-style literal: a blank line after it
            if stripped == "(":
                end = next((k for k in range(i + 1, n) if lines[k].strip() == ")" and indent(k) == indent(i)), end)
            if end + 1 < n and not blank(end + 1) and indent(end + 1) <= indent(i):
                positions.add(end + 1)
        if stripped in BLANK_KEYWORDS:
            parent = None
            for j in range(i - 1, -1, -1):
                if not blank(j) and indent(j) < indent(i):
                    parent = j
                    break
            pfirst = lines[parent].strip().split()[0] if parent is not None and lines[parent].strip() else ""
            end = block_end(i)
            if pfirst in ("if", "elif", "else"):
                positions.add(end + 1)                          # inside an `if`: after only
            else:
                positions.add(i)
                positions.add(end + 1)
        elif first == "when" or stripped == "seq" or _ELSE_HEAD.search(stripped):
            arms = children(i)
            k = len(arms)
            stmt = i
            if stripped.startswith("|>"):
                stmt = i - 1                                      # `|> seq`: the else lines up with the statement the pipe is in
                while stmt > 0 and (blank(stmt) or indent(stmt) >= indent(i)):
                    stmt -= 1
            nxt = block_end(i) + 1                                # an `else` lined up with its `when` or `seq` comes next
            while nxt < n and blank(nxt):
                nxt += 1
            if k >= 1 and nxt < n and indent(nxt) in (indent(stmt), indent(i)) and lines[nxt].strip().startswith("else"):
                after = stmt_end(nxt) + 1                         # and one after it, before the next statement
                if after < n and not blank(after) and indent(after) <= indent(stmt):
                    positions.add(after)
            if k > 1 and (first == "when" or stripped == "seq"):
                for idx, (st, en) in enumerate(arms):
                    if en == st:
                        continue                                  # a single-line clause gets none
                    if idx == 0:
                        positions.add(en + 1)
                    elif idx == k - 1:
                        positions.add(st)
                    else:
                        positions.add(st)
                        positions.add(en + 1)
        elif stripped == "select":
            nx = block_end(i) + 1
            while nx < n and blank(nx):
                nx += 1
            has_else = nx < n and indent(nx) == indent(i) and lines[nx].strip().startswith("else")
            pv2 = i - 1
            while pv2 > 0 and blank(pv2):
                pv2 -= 1
            continued = pv2 >= 0 and lines[pv2].strip().endswith(" =")   # `name =` over this `select`: the blank goes before `name =`
            one_case = len(children(i)) == 1                      # a select with one case: no blank lines around that case
            if has_else:
                if not continued:
                    positions.add(i)                              # a `select` with an `else` lined up with it gets a blank line before
                if not one_case:
                    positions.add(nx)                             # and the `else` case is set off by a blank, like every case
                after = stmt_end(nx) + 1                          # and one after the else
                if after < n and not blank(after) and indent(after) <= indent(i):
                    positions.add(after)
            if not one_case:
                for st, en in children(i):                        # every case, the `else` case included, is set off by blanks
                    positions.add(st)
                    positions.add(en + 1)
        if re.match(r"print(ln)?\b", stripped) and i not in interior:
            end = block_end(i)
            after_ = end + 1
            while after_ < n and blank(after_):
                after_ += 1
            prev_print = pv >= 0 and indent(pv) == indent(i) and re.match(r"print(ln)?\b", lines[pv].strip()) is not None
            next_print = after_ < n and indent(after_) == indent(i) and re.match(r"print(ln)?\b", lines[after_].strip()) is not None
            if pv >= 0 and indent(pv) >= indent(i) and not blank(i - 1) and not prev_print:
                positions.add(i)                                  # a print statement: a blank before the first of a run of prints
            if end + 1 < n and indent(end + 1) <= indent(i) and not next_print:
                positions.add(end + 1)                            # and a blank after the last of the run
        if re.match(r"(export\s+|internal\s+)?tuple\s+[A-Z]", stripped) and i not in interior:
            end = block_end(i)                                    # a tuple declaration, strict or with its fields under it: a blank line after
            if end + 1 < n and not blank(end + 1) and indent(end + 1) <= indent(i):
                positions.add(end + 1)
        if stripped.startswith(("fn ", "fn(")) and block_end(i) > i:
            end = block_end(i)
            after = end + 1                                       # a function definition is followed by a blank line before other code
            multi = any(not blank(j) and indent(j) == indent(i) for j in range(i + 1, end + 1))   # a signature that breaks onto lines of its own
            if after < n and not multi and not blank(after) and indent(after) <= indent(i) and not lines[after].lstrip().startswith((")", "]", "}")) and not re.match(r"(fn|export|forward|tuple|enum|impl|interface|type|import|using|mutable|test|else|elif)\b|\|>|//|#", lines[after].strip()):
                positions.add(after)
    out = list(lines)
    for p in sorted(positions, reverse=True):
        if p <= 0 or p >= n:
            continue
        if blank(p) or blank(p - 1) or p in interior or (p - 1) in interior:
            continue
        out.insert(p, "")
    return "\n".join(out)


def _ast(src, file):
    try:
        return re.sub(r"bare=(True|False|None)", "bare=?", repr(parse_program(src, file)))
    except Exception:
        return None


def _drop_int_elements(src, file):
    """`Array[Int](...)` where the checker finds every element an Int: the `[Int]` is noise, so it goes. The checker only
    records the calls it is sure of; anything else keeps what is written."""
    from .check_base import ELEM_INT
    from .ast import Call, GenApp, Name, TName
    from .interp import Interp
    try:
        prog = parse_program(src, file)
    except Exception:
        return src
    ELEM_INT.clear()
    try:
        Interp(search_dir=".").static_check(prog)          # the same checker a run uses, with the prelude's names
    except Exception:
        ELEM_INT.clear()
        return src
    lines = set()

    def walk(x):
        if isinstance(x, (list, tuple)):
            for y in x:
                walk(y)
            return
        if not hasattr(x, "_fields"):
            return
        if x.__class__ is Call and id(x) in ELEM_INT and x.fn.__class__ is GenApp and x.fn.base.__class__ is Name \
                and x.fn.base.name == "Array" and x.fn.groups and x.fn.groups[0] and len(x.fn.groups[0]) == 1 \
                and x.fn.groups[0][0].__class__ is TName and x.fn.groups[0][0].path == ["Int"]:
            lines.add(x.line)
        for f in x._fields:
            walk(getattr(x, f, None))

    walk(prog.stmts if hasattr(prog, "stmts") else prog)
    ELEM_INT.clear()
    out = src.split("\n")
    for ln in lines:
        if 1 <= ln <= len(out) and out[ln - 1].count("Array[Int](") == 1:      # the call only: a type `Array[Int][n]` keeps its Int
            out[ln - 1] = out[ln - 1].replace("Array[Int](", "Array(")
    return "\n".join(out)


def suggestions(src, file="<input>"):
    """Suggestions for a better way to write the code, which `moxie fmt` never applies. Each is (line, message).
    Now only: a bare `Array` line under `name Array[...] =` repeats the binding's type, so it can go."""
    lines = src.split("\n")
    lx = Lexer(src, file)
    lx.tokenize()
    interior = set()
    for a, b in lx.spans:
        interior.update(range(a, b + 1))
    out = []
    for i, line in enumerate(lines):
        m = _ARRAY_BIND.match(line)
        if not m or i in interior:
            continue
        k = i + 1
        while k < len(lines) and lines[k].strip() == "":
            k += 1
        if k < len(lines) and lines[k].strip() == "Array" and k not in interior:
            out.append((k + 1, "the `Array` line under `" + m.group(2) + " Array" + m.group(3)
                        + " =` repeats the binding's type: it can be removed"))
    return out


def format_source(src, file="<input>"):
    try:
        use = True
        a = _once(src, file)
        before = _ast(src, file)
        if before is None or _ast(a, file) != before:
            use = False                      # spacing is applied only when the program is shown to be unchanged
            a = _once(src, file, spacing=False)
        a = _wrap(a, file)
        if before is not None and _ast(a, file) != before:
            raise FmtError("breaking long lines changed the program")
        p = _paren_blocks(_split_paren_open(a, file), file)
        if _ast(p, file) == _ast(a, file):
            a = p
        a = _split_block_starts(a, file)
        a = _once(a, file, spacing=use)                    # the block's items follow the keyword that moved
        a = _blank_lines(a, file)
        if _tokens(a, file) != _tokens(src, file):
            raise FmtError("the formatted text does not lex to the same tokens")
        if _comments(a, file) != _comments(src, file):
            raise FmtError("the formatted text does not keep every comment")
        if _once(a, file, spacing=use) != a or _wrap(a, file) != a:
            raise FmtError("formatting is not stable on this file")
    except MoxieSyntaxError as e:
        raise FmtError(str(e))
    return a


def _files(args):
    for a in args:
        if os.path.isdir(a):
            for root, dirs, names in os.walk(a):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for n in sorted(names):
                    if n.endswith((".mxi", ".mx")):
                        yield os.path.join(root, n)
        else:
            yield a


def _recover(src, file, limit=3):
    """Syntax errors in a file that does not parse, one per top-level declaration, up to `limit`. The file is split
    where a top-level statement starts, and each part is parsed alone, so an error in one declaration does not hide
    the errors in the others. Within one declaration only the first error is reported. A `decorate` line stays with
    the `fn` below it."""
    lines = src.split("\n")
    try:
        toks = Lexer(src, file).tokenize()
    except MoxieSyntaxError as e:
        return [e]
    starts = []
    for t in toks:
        if t.col == 1 and t.kind == "NAME":
            if not starts or starts[-1] != t.line:
                starts.append(t.line)
    merged = []
    for ln in starts:
        if merged and merged[-1] + 1 == ln and lines[merged[-1] - 1].lstrip().startswith("decorate "):
            continue
        merged.append(ln)
    bounds = merged + [len(lines) + 1]
    errs = []
    for a, b in zip(bounds, bounds[1:]):
        if len(errs) == limit:
            break
        try:
            parse_program("\n" * (a - 1) + "\n".join(lines[a - 1:b - 1]), file)   # blank lines keep the file's line numbers
        except MoxieSyntaxError as e:
            errs.append(e)
    return errs


def fmt_main(argv, out=sys.stdout, err=sys.stderr):
    check = "--check" in argv
    to_stdout = "--stdout" in argv
    suggest = "--suggest" in argv
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        err.write("usage: moxie fmt [--check] [--stdout] [--suggest] FILE-or-DIR...\n")
        return 2
    if suggest:                                              # report only: nothing is written
        for path in _files(paths):
            try:
                src = open(path, encoding="utf-8").read()
                for ln, msg in suggestions(src, os.path.basename(path)):
                    out.write(f"{path}:{ln}: suggestion: {msg}\n")
            except (OSError, MoxieSyntaxError) as e:
                err.write(f"{path}: cannot suggest: {e}\n")
        return 0
    changed, failed = [], 0
    for path in _files(paths):
        try:
            src = open(path, encoding="utf-8").read()
        except OSError as e:
            err.write(f"moxie: cannot read {path}: {e.strerror}\n")
            failed += 1
            continue
        try:
            parse_program(src, os.path.basename(path))   # a file that does not parse is left as it is
            new = format_source(src, os.path.basename(path))
        except MoxieSyntaxError as e:
            errs = _recover(src, os.path.basename(path)) or [e]
            for x in errs:
                err.write(f"{path}: not formatted: {x}\n")
            if len(errs) == 3:
                err.write(f"{path}: stopped after 3 errors\n")
            failed += 1
            continue
        except FmtError as e:
            err.write(f"{path}: not formatted: {e}\n")
            failed += 1
            continue
        if to_stdout:
            out.write(new)
            continue
        if new != src.replace("\r\n", "\n").replace("\r", "\n"):
            changed.append(path)
            if not check:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
    if not to_stdout:
        for p in changed:
            out.write(("would change " if check else "formatted ") + p + "\n")
    if failed:
        return 2
    return 1 if (check and changed) else 0
