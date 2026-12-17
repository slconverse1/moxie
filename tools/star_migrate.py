"""Rewrite the prefix `...` spread and rest forms in Moxie code to the postfix `*` forms.

  python3 tools/star_migrate.py FILE...          rewrite .mxi files whole
  python3 tools/star_migrate.py --md FILE...     rewrite only the Moxie fenced code blocks in Markdown files

Rules (applied only where `...` is directly followed by a name, or stands alone before `,`, `)`, `]` or the end of a line):
  numbers ...Int   -> numbers Int*       (variadic parameter)
  ...rest Ps       -> rest Ps*           (forwarding parameter)
  (H, ...T)        -> (H, T*)            (rest of a tuple, type or pattern, or a spread in a tuple)
  f(...xs)         -> f(xs*)             (call spread)
  List(h, ...t)    -> List(h, t*)        (rest pattern)
  List(h, ...)     -> List(h, *)         (bare skip)
  ...items         -> items*             (block children, at a line end)
Lines that are not Moxie code are left alone in --md mode. Prints each changed line count."""
import re, sys

NAME = r"[A-Za-z_]\w*"
R_TYPED_PREFIX = re.compile(r"\.\.\.(" + NAME + r") +(" + NAME + r")")      # ...rest Ps
R_TYPED_INFIX = re.compile(r"(?<=[\w\]\)]) \.\.\.(" + NAME + r")(?= *(?:[,)\]\n]|$))")  # placeholder, replaced below
R_INFIX = re.compile(r"(" + NAME + r") \.\.\.(" + NAME + r")(?=[ \n]|$|[,)\]])")       # numbers ...Int
R_NAME = re.compile(r"\.\.\.(" + NAME + r")(?=\s*(?:[,)\]\n]|$))", re.M)              # ...xs before , ) ] or line end
R_INDEXED = re.compile(r"\.\.\.(" + NAME + r"\[[^\[\]\n]*\])(?=\s*(?:[,)\]\n]|$))", re.M)   # ...Concat[T, B] before , ) ]
R_BARE = re.compile(r"\.\.\.(?=\s*(?:[,)\]\n]|$))", re.M)                              # a bare ... skip

def convert(text):
    text = R_TYPED_PREFIX.sub(lambda m: f"{m.group(1)} {m.group(2)}*", text)
    text = R_INFIX.sub(lambda m: f"{m.group(1)} {m.group(2)}*", text)
    text = R_INDEXED.sub(lambda m: f"{m.group(1)}*", text)
    text = R_NAME.sub(lambda m: f"{m.group(1)}*", text)
    text = R_BARE.sub("*", text)
    return text

def convert_md(text):
    out, inside, lang = [], False, ""
    for line in text.split("\n"):
        m = re.match(r"^(\s*)```(\S*)\s*$", line)
        if m and not inside:
            inside, lang = True, m.group(2)
            out.append(line)
            continue
        if m and inside:
            inside = False
            out.append(line)
            continue
        if inside and lang in ("moxie", "mxi", "moxie-gc", "moxie-nocheck", ""):
            out.append(convert(line))
        else:
            out.append(line)
    return "\n".join(out)

if __name__ == "__main__":
    args = sys.argv[1:]
    md = "--md" in args
    files = [a for a in args if a != "--md"]
    for f in files:
        src = open(f, encoding="utf-8").read()
        new = convert_md(src) if md else convert(src)
        if new != src:
            open(f, "w", encoding="utf-8").write(new)
            print(f"rewrote {f}")
