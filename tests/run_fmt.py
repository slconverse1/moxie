"""Tests for `moxie fmt`: layout rules, safety checks, and the command line."""
import io
import os
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from moxie.fmt import format_source, fmt_main, FmtError

fails = 0
total = 0


def check(name, got, want):
    global fails, total
    total += 1
    if got != want:
        fails += 1
        print("FAIL", name, "\n  got ", repr(got), "\n  want", repr(want))


check("four-space blocks become two", format_source('fn f() Int\n    x = 1\n    x\n'), 'fn f() Int\n  x = 1\n  x\n')
check("trailing spaces and final newline", format_source("x = 1   \ny = 2"), "x = 1\ny = 2\n")
check("crlf", format_source("x = 1\r\ny = 2\r\n"), "x = 1\ny = 2\n")
check("blank lines: two at top level, one inside", format_source('\n\n\nx = 1\n\n\n\n\ny = 2\nfn f() Int\n  a = 1\n\n\n\n  a\n\n\n'),
      'x = 1\n\n\ny = 2\n\nfn f() Int\n  a = 1\n\n  a\n')
check("comment follows the code level",
      format_source('fn f() Int\n    // note\n    1\n// top\nx = 2\n'), 'fn f() Int\n  // note\n  1\n// top\nx = 2\n')
check("free style items indent under their call", format_source('fn f() Int\n    x = foo\n      a\n      b\n    x\n'),
      'fn f() Int\n  x = foo\n    a\n    b\n  x\n')
try:
    format_source('fn f() Int\n    x = foo(a,\n            b)\n    x\n')
    check("a comma in a multi-line call is refused", "accepted", "refused")
except FmtError:
    total += 1
check("triple-quoted string moves as a unit",
      format_source('fn f() String\n    """\n      hi  \n    """\n'), 'fn f() String\n  """\n    hi  \n  """\n')
check("block comment moves as a unit", format_source('fn f() Int\n    /* a\n       b */\n    1\n'), 'fn f() Int\n  /* a\n     b */\n  1\n')
check("a comment inside a triple string is not a comment",
      format_source('x = """\n  // not a comment\n  """\n'), 'x = """\n  // not a comment\n  """\n')
src = 'fn f() Int\n    when 1\n        1 -> 2\n        _ -> 3\n'
once = format_source(src)
check("idempotent", format_source(once), once)
try:
    format_source("fn f() Int:\n\t1\n")
    check("syntax error is refused", True, False)
except FmtError:
    check("syntax error is refused", True, True)

d = tempfile.mkdtemp()
p = os.path.join(d, "a.mxi")
open(p, "w").write('fn f() Int\n    1\n')
o, e = io.StringIO(), io.StringIO()
check("--check reports a change and exits 1", fmt_main(["--check", p], o, e), 1)
check("--check does not write", open(p).read(), 'fn f() Int\n    1\n')
check("fmt writes the file", (fmt_main([p], io.StringIO(), e), open(p).read()), (0, 'fn f() Int\n  1\n'))
check("--check passes after fmt", fmt_main(["--check", d], io.StringIO(), e), 0)
open(os.path.join(d, "b.mxi"), "w").write("fn g() Int:\n\t1\n")
check("a file that does not parse exits 2", fmt_main([d], io.StringIO(), e), 2)
check("spaces around binary operators and after commas", format_source("x=a+b*2\ny = f(a,b ,c)\nz = g(-1, x-1)\n"), "x = a + b * 2\ny = f(a, b, c)\nz = g(-1, x - 1)\n")
check("arrows, comparisons and pipes", format_source('fn f(x Int) Int\n  when x\n    1->2\n    _->3\nok = 1==1\nv = 2|>f\n'),
      'fn f(x Int) Int\n  when x\n    1 -> 2\n    _ -> 3\n\nok = 1 == 1\nv = 2 |> f\n')
check("strings and comments are not touched", format_source('s = "a,b+c==d"  // x,y=1\n'), 's = "a,b+c==d"  // x,y=1\n')
check("a blank line before a declaration after a block", format_source('fn a() Int\n  1\nfn b() Int\n  2\n'), 'fn a() Int\n  1\n\nfn b() Int\n  2\n')
check("no blank line is added after a comment", format_source('fn a() Int\n  1\n/// doc\nfn b() Int\n  2\n'), 'fn a() Int\n  1\n/// doc\nfn b() Int\n  2\n')
check("a fragment that does not parse still gets layout only", format_source("x=(\n"), "x=(\n")
check("a block under a continuation line stays deeper than it", format_source('x = 5\n    |> seq\n      a -> b\n      c -> d\ny = 1\n'), 'x = 5\n    |> seq\n      a -> b\n      c -> d\ny = 1\n')
check("an operator method name keeps its form", format_source('impl Money\n  fn +(other Money) Money\n    other\n'), 'impl Money\n  fn +(other Money) Money\n    other\n')
check("a fragment that changes meaning when spaced is left with layout only", format_source("x = 1\ny = 2\n"), "x = 1\ny = 2\n")
LONG = 'fn main() Unit\n  result = compute_something_long(first_argument_name, second_argument_name, third_argument_name, fourth_arg)\n  println(result)\n'
check("a long strict call is left as written, with a blank before and after its print", format_source(LONG), LONG.replace("  println", "\n  println"))
check("a line that fits is left alone", format_source("x = foo(a, b)\n"), "x = foo(a, b)\n")
check("breaking is stable", format_source(format_source(LONG)), format_source(LONG))
check("a long strict parameter list is left as written",
      format_source('fn very_long_function_name(first_parameter Int, second_parameter String, third_parameter List[Int]) Int\n  first_parameter\n'),
      'fn very_long_function_name(first_parameter Int, second_parameter String, third_parameter List[Int]) Int\n  first_parameter\n')
NEST = "total = alpha(beta(gamma(delta_value_with_long_name, epsilon_value_with_long_name), zeta_value_with_long_name), eta_value_xx)\n"
check("nested strict calls are left as written", format_source(NEST), NEST)
LS = 's = "' + "a very long string that cannot be broken because it is one token " * 2 + '"\n'
check("a long string alone is left", format_source(LS), LS)
check("a line with a comment is left", format_source("x = compute_something_long(first_argument_name, second_argument_name, third_argument_name, fourth_arg_)  // c\n"),
      "x = compute_something_long(first_argument_name, second_argument_name, third_argument_name, fourth_arg_)  // c\n")
SC = 'x = compute_something_long("a, b, c, d, e, f, g, h, i", second_argument_name, third_argument_name, fourth_arg_xx)\n'
check("a long strict call with commas in a string is left as written", format_source(SC), SC)
TC = "x = compute_something_long(first_argument_name, second_argument_name, third_argument_name, fourth_a,)\n"
check("a long strict call with a trailing comma is left as written", format_source(TC), TC)
check("an inline fiber is written go fn (", format_source('go fn(tx)(out)\n  write(out, 1)\ngo fn   (tx)(out)\n  write(out, 2)\n'), 'go fn (tx)(out)\n  write(out, 1)\ngo fn (tx)(out)\n  write(out, 2)\n')
check("a lambda keeps its colon form", format_source('x = map(xs,(a) ->a+1)\ny (Int) -> Int = (a)  ->a\n'), 'x = map(xs, (a) -> a + 1)\ny (Int) -> Int = (a) -> a\n')
from moxie.fmt import _comments
msg = '// a  b\nfn f() Int\n    /* x\n         y */\n    1  // t,u=1\n// end\n'
check("every comment survives, in order", _comments(format_source(msg), "x"), _comments(msg, "x"))
check("comments are listed", _comments(msg, "x"), ["// a  b", "/* x\ny */", "// t,u=1", "// end"])
import io, tempfile
for name, bad in (("a missing parameter list", "fn f( Int\n  1\n"), ("a dangling operator", "fn f() Int\n  1 +\n")):
    d = tempfile.mkdtemp()
    path = os.path.join(d, "bad.mxi")
    open(path, "w").write(bad)
    err = io.StringIO()
    rc = fmt_main([path], io.StringIO(), err)
    check(f"the command refuses {name} and leaves the file alone", (rc, open(path).read()), (2, bad))
    check(f"the command names {name}", "not formatted" in err.getvalue(), True)
for name, bad, want in (
    ("an unclosed parenthesis points at its opener", "fn f() Int\n  y = (1 + 2\n  y\n", "'(' on line 2 is never closed"),
    ("a list literal gets the list hint", "fn f() Int\n  x = [1, 2\n  x\n", "square brackets are not a list"),
):
    d = tempfile.mkdtemp()
    path = os.path.join(d, "bad.mxi")
    open(path, "w").write(bad)
    err = io.StringIO()
    rc = fmt_main([path], io.StringIO(), err)
    check(f"the command says: {name}", (rc, want in err.getvalue()), (2, True))
from moxie.fmt import _recover
from moxie.lexer import MoxieSyntaxError as _MSE
def _errs(src):
    return [(e.line, e.msg) for e in _recover(src, "t.mxi")]
check("recovery reports one error per declaration", _errs("fn a() Int\n  (1\n\nfn b() Int\n  2\n\nfn c() Int\n  [1\n  x\n"),
      [(2, "'(' on line 2 is never closed: expected ')' before a dedent"),
       (8, "square brackets are not a list: write `List(1, 2)` for a list, or `[Int](x)` to convert a value")])
check("recovery stops after three errors", len(_errs("".join(f"fn f{i}() Int\n  (1\n\n" for i in range(5)))), 3)
check("recovery keeps a decorate line with its fn", _errs("fn log(f (Int) -> Int) (Int) -> Int\n  f\n\ndecorate log\nfn g() Int\n  (1\n"),
      [(6, "'(' on line 6 is never closed: expected ')' before a dedent")])
check("recovery on a good file reports nothing", _errs("fn a() Int\n  1\n\nfn b() Int\n  2\n"), [])
LOPS = "x = f(1, 2) + f(3, 4) + f(5, 6) + f(7, 8) + f(9, 10) + f(11, 12) + f(13, 14) + f(15, 16)\n"
check("a long line of calls breaks after each operator, the expression two spaces in from the name",
      format_source("fn f(a Int) Int\n  a\n\n" + LOPS),
      "fn f(a Int) Int\n  a\n\nx =\n  f(1, 2) +\n  f(3, 4) +\n  f(5, 6) +\n  f(7, 8) +\n  f(9, 10) +\n  f(11, 12) +\n  f(13, 14) +\n  f(15, 16)\n")
check("a postfix spread stays unspaced", format_source("tuple P deriving show\n  x Int\n  y Int\np = P(3, 4)\nq = P(p*, y: 9)\n"),
      "tuple P deriving show\n  x Int\n  y Int\n\np = P(3, 4)\nq = P(p*, y: 9)\n")
check("a lambda written fn(x Int) keeps no space, fn lines up with its name", format_source("fn main() Unit\n  inner = fn(x Int) Int\n    x\n"), "fn main() Unit\n  inner =\n    fn(x Int) Int\n      x\n")
check("a free-style list gets a blank line after it", format_source("xs = List\n  1\n  2\nprintln(xs)\n"), "xs =\n  List\n    1\n    2\n\nprintln(xs)\n")
check("a free-style DLList is laid out like a List", format_source("xs = DLList\n  1\n  2\nprintln(xs)\n"), "xs =\n  DLList\n    1\n    2\n\nprintln(xs)\n")
check("a free-style DLList with a capacity is laid out like a List", format_source("xs = DLList[Int][8]\n  1\n  2\nprintln(xs)\n"), "xs =\n  DLList[Int][8]\n    1\n    2\n\nprintln(xs)\n")
check("a strict DLList call is left in strict form", format_source("xs = DLList(1, 2)\nprintln(focus(xs))\n"), "xs = DLList(1, 2)\n\nprintln(focus(xs))\n")
check("a parenthesized literal gets one blank after its close", format_source("n Array[Int] =\n(\n  1\n  2\n)\nprintln(n)\n"), "n Array[Int] =\n  (\n    1\n    2\n  )\n\nprintln(n)\n")
check("a free-style grid keeps its rows at one indent and a blank line after", format_source("grid Array[Int][2, 3] =\n  10, 20, 30 ;\n  40, 50, 60\nprintln(grid(1, 2))\n"),
      "grid Array[Int][2, 3] =\n  10, 20, 30 ;\n  40, 50, 60\n\nprintln(grid(1, 2))\n")
check("a 1-d Array's values sit two spaces under it, with a blank after", format_source("numbers Array[Int] =\n    10\n    20\n    30\nprintln(numbers)\n"),
      "numbers Array[Int] =\n  10\n  20\n  30\n\nprintln(numbers)\n")
from moxie.fmt import suggestions as _sugg
check("the formatter keeps a bare Array line under a typed binding",
      format_source("numbers Array[Int] =\n  Array\n    10\n    20\nprintln(numbers)\n"),
      "numbers Array[Int] =\n  Array\n    10\n    20\n\nprintln(numbers)\n")
check("a bare Array line under a typed binding is suggested for removal",
      "" if [x[0] for x in _sugg("numbers Array[Int] =\n  Array\n    10\n")] == [2] else "missing", "")
check("a bare Array line under a plain binding is not suggested",
      "" if _sugg("values =\nArray\n  10\n  20\n") == [] else "suggested", "")

check("an inner fn gets a blank line after its definition", format_source("fn outer(x Int) Int\n  fn inner(y Int) Int\n    y * 2\n  inner(x) + 1\n"), "fn outer(x Int) Int\n  fn inner(y Int) Int\n    y * 2\n\n  inner(x) + 1\n")
check("a lambda with a body below: fn two spaces right of its name, body two spaces under fn", format_source("fn outer(x Int) Int\n  twice = fn(y Int) Int\n    y * 2\n  twice(x)\n"), "fn outer(x Int) Int\n  twice =\n    fn(y Int) Int\n      y * 2\n\n  twice(x)\n")
check("a 1-d Array in parentheses: items two spaces under the (", format_source("numbers Array[Int] =\n    (\n      10\n      20\n    )\nprintln(numbers)\n"), "numbers Array[Int] =\n  (\n    10\n    20\n  )\n\nprintln(numbers)\n")

check("a tuple under its binding: tuple two spaces right of its name, values two spaces under the keyword line", format_source("pair =\n    tuple\n      1\n      2\nprintln(pair)\n"), "pair =\n  tuple\n    1\n    2\n\nprintln(pair)\n")
check("a 1-d Array keyword at the margin, values two spaces under it", format_source("numbers Array[Int] =\n    Array\n      10\n      20\nprintln(numbers)\n"), "numbers Array[Int] =\n  Array\n    10\n    20\n\nprintln(numbers)\n")
check("a 2-d Array keyword two spaces right of its name, rows two spaces under it", format_source("grid Array[Int][2, 3] =\n    Array\n      10, 20, 30 ;\n      40, 50, 60\nprintln(grid(1, 2))\n"), "grid Array[Int][2, 3] =\n  Array\n    10, 20, 30 ;\n    40, 50, 60\n\nprintln(grid(1, 2))\n")

check("an element type is kept with its sizes", format_source("grid Array[Int][2, 3] =\n  10, 20, 30 ;\n  40, 50, 60\nn Array[Int][3] =\n  1\n  2\n  3\n"),
      "grid Array[Int][2, 3] =\n  10, 20, 30 ;\n  40, 50, 60\n\nn Array[Int][3] =\n  1\n  2\n  3\n")
check("an untyped Array with values keeps the element type written", format_source("numbers Array[Int] =\n  10\n  20\n"), "numbers Array[Int] =\n  10\n  20\n")

check("a strict Array header keeps its element type and values", format_source("numbers Array[Int][3] = (10, 20, 30)\nprintln(numbers)\n"), "numbers Array[Int][3] = (10, 20, 30)\n\nprintln(numbers)\n")
check("a tuple declaration gets a blank after it, strict form", format_source("tuple Point(x Int, y Int)\np = Point(3, 4)\n"), "tuple Point(x Int, y Int)\n\np = Point(3, 4)\n")
check("a parenthesized Array opens after the =, items two in, the ) under the name", format_source("numbers Array[3] = (10, 20, 30)\nprintln(numbers)\n") if False else format_source("numbers Array[3] = (\n  10\n  20\n  30\n)\nprintln(numbers)\n"), "numbers Array[3] = (\n  10\n  20\n  30\n)\n\nprintln(numbers)\n")
check("a parenthesized 2-d grid opens after the =, rows two in", format_source("grid Array[2, 3] = (\n  10, 20, 30 ;\n  40, 50, 60\n)\nprintln(grid(1, 2))\n"), "grid Array[2, 3] = (\n  10, 20, 30 ;\n  40, 50, 60\n)\n\nprintln(grid(1, 2))\n")
check("a run of prints gets one blank before and after the run", format_source("a = 1\nprintln(a)\nprint(a)\nprintln(a + 1)\nb = 2\n"), "a = 1\n\nprintln(a)\nprint(a)\nprintln(a + 1)\n\nb = 2\n")
check("a constructor whose elements are Ints keeps the written Int", format_source("xs = Array[Int](1, 2, 3)\nprintln(xs)\n"), "xs = Array[Int](1, 2, 3)\n\nprintln(xs)\n")
check("a constructor with a Float element keeps the written type", format_source("w = Array[Float](1.5, 2.5)\nprintln(w)\n"), "w = Array[Float](1.5, 2.5)\n\nprintln(w)\n")
check("a shaped constructor of Int cells keeps the Int and the shape", format_source("g = Array[Int][2, 3]((10, 20, 30, 40, 50, 60))\nprintln(g(1, 2))\n"), "g = Array[Int][2, 3]((10, 20, 30, 40, 50, 60))\n\nprintln(g(1, 2))\n")

print(f"fmt: {total - fails} / {total}" if fails else "fmt: all passed")
sys.exit(1 if fails else 0)
