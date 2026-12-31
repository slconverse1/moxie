"""Blank lines the formatter adds around some blocks (docs/formatting-proposal.md). Each case is input and the exact output.
Run: python3 tests/run_fmtblank.py"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie.fmt import format_source

BIN_ARM = 'fn r(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      -> "a"\n'
CASES = [
 ("standalone do gets blanks before and after",
  'println("a")\ndo\n  println("b")\nprintln("c")\n',
  'println("a")\n\ndo\n  println("b")\n\nprintln("c")\n'),
 ("do inside an if gets a blank after only",
  'x = 1\nif x > 0\n  do\n    println("pos")\n  println("after")\n',
  'x = 1\nif x > 0\n  do\n    println("pos")\n\n  println("after")\n'),
 ("a single multi-line clause gets no blanks",
  BIN_ARM, BIN_ARM),
 ("a first multi-line clause gets a blank after, and else gets none",
  'fn r(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      -> "a"\n    Bin(0xFF) -> "b"\n  else "c"\n',
  'fn r(p Array[Byte]) String\n  when p\n    Bin\n      0xCA\n      -> "a"\n\n    Bin(0xFF) -> "b"\n  else "c"\n'),
 ("an else after one-line clauses gets no blank before it",
  'fn r(p Array[Byte]) String\n  when p\n    Bin(0xFF) -> "b"\n  else "c"\n',
  'fn r(p Array[Byte]) String\n  when p\n    Bin(0xFF) -> "b"\n  else "c"\n'),
 ("a select with one case and an aligned else gets no blanks around its case or else",
  'rx, tx = Chan[Int][1]()\nselect\n  v = read(rx) -> println("got")\nelse println("nothing")\nprintln(1)\n',
  'rx, tx = Chan[Int][1]()\n\nselect\n  v = read(rx) -> println("got")\nelse println("nothing")\n\nprintln(1)\n'),
 ("a top-level fn is followed by a blank line before other code",
  'fn neg(n Int) Int\n  0 - n\na = 500\nprintln(a)\n',
  'fn neg(n Int) Int\n  0 - n\n\na = 500\n\nprintln(a)\n'),
 ("a when starts on its own line under `name =`, and gets a blank after the else",
  'n = 2\nr = when n\n  1 -> 2\nelse 3\nprintln(r)\n',
  'n = 2\n\nr =\n  when n\n    1 -> 2\n  else 3\n\nprintln(r)\n'),
 ("a block that starts on the next line gets a blank before it",
  'n = 2\nr =\nwhen n\n  1 -> 2\nelse 3\nprintln(r)\n',
  'n = 2\n\nr =\n  when n\n    1 -> 2\n  else 3\n\nprintln(r)\n'),
 ("a pipe into a seq on the next line gets a blank before it, and a stage piped after the else stays with it",
  'a = 500 |>\nseq\n  is_big -> halve()\nelse neg()\n|> show()\nprintln(a)\n',
  'a = 500 |>\nseq\n  is_big -> halve()\nelse neg()\n|> show()\n\nprintln(a)\n'),
 ("inside a function, the block starts under `name =` at the body's margin, with no blank under the header",
  'fn f(n Int) Int\n  r = when n\n    1 -> 2\n  else 3\n  r\n',
  'fn f(n Int) Int\n  r =\n    when n\n      1 -> 2\n    else 3\n\n  r\n'),
 ("a pipeline of two seqs has no blanks inside it, only before the next statement",
  'a = 500 |>\nseq\n  is_big -> halve()\nelse neg()\n|>\nseq\n  is_big -> halve()\nelse neg()\nprintln(a)\n',
  'a = 500 |>\nseq\n  is_big -> halve()\nelse neg()\n|>\nseq\n  is_big -> halve()\nelse neg()\n\nprintln(a)\n'),
 ("a select that starts under name = gets its blank before name =, not between them",
  'rx, tx = Chan[Int][1]()\nr = select\n  v = read(rx) -> v\nelse 0\nprintln(r)\n',
  'rx, tx = Chan[Int][1]()\n\nr =\n  select\n    v = read(rx) -> v\n  else 0\n\nprintln(r)\n'),
 ("an else as the only clause gets no blank",
  'fn r(p Array[Byte]) String\n  when p\n  else "c"\n',
  'fn r(p Array[Byte]) String\n  when p\n  else "c"\n'),
 ("a last multi-line clause gets a blank before",
  'fn r(p Array[Byte]) String\n  when p\n    Bin(0xFF) -> "b"\n    Bin\n      0xCA\n      -> "a"\n',
  'fn r(p Array[Byte]) String\n  when p\n    Bin(0xFF) -> "b"\n\n    Bin\n      0xCA\n      -> "a"\n'),
 ("a middle multi-line clause gets a blank on both sides, but not before else",
  'fn r(p Array[Byte]) String\n  when p\n    Bin(0xFF) -> "b"\n    Bin\n      0xCA\n      -> "a"\n  else "c"\n',
  'fn r(p Array[Byte]) String\n  when p\n    Bin(0xFF) -> "b"\n\n    Bin\n      0xCA\n      -> "a"\n  else "c"\n'),
 ("select cases get blanks before and after",
  'fn r(s String) Int\n  select\n    read(s) -> 1\n    closed(s) -> 2\n  0\n',
  'fn r(s String) Int\n  select\n\n    read(s) -> 1\n\n    closed(s) -> 2\n\n  0\n'),
 ("a single-line seq arm gets no blank",
  'fn f(xs List[Int]) List[Int]\n  seq\n    x -> x\n    y -> y\n',
  'fn f(xs List[Int]) List[Int]\n  seq\n    x -> x\n    y -> y\n'),
 ("a last multi-line seq arm gets a blank before",
  'fn f(xs List[Int]) List[Int]\n  seq\n    x -> x\n    y ->\n      y\n      y\n',
  'fn f(xs List[Int]) List[Int]\n  seq\n    x -> x\n\n    y ->\n      y\n      y\n'),
]
fails = []
for name, src, want in CASES:
    got = format_source(src, "t.mxi")
    ok = got == want
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"\n      got:\n{got}"))
    if not ok:
        fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
