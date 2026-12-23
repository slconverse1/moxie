"""Guard for the binding fast path: wherever Interp.no_convert says a value needs no conversion, coerce must return that same
object, and the Moxie programs still give the same results. Run: python3 tests/run_coerce_fast.py"""
import io, os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie.interp import Interp
from moxie.ast import TName
from moxie.values import ListV, DLListV, F32, FixedInt

I = Interp(out=io.StringIO(), err=io.StringIO())
bad = 0

def t(name, groups=None):
    return TName([name], groups or [], line=0)

def elem(name):
    return [[t(name)]]

CASES = [
    (5, t("Int")), (-3, t("Int")), (True, t("Int")), (2.5, t("Int")),
    (F32.of(1.5), t("Float")), (1.5, t("Float")), (3, t("Float")),
    ("hi", t("String")), (1, t("String")), (True, t("Bool")), (1, t("Bool")),
    (ListV([1, 2], None), t("List", elem("Int"))),
    (ListV([1, 2], None), t("List", elem("Float"))),
    (DLListV.of([1.5, 2.5], None), t("List", elem("Float"))),
    (ListV([1], None), t("List", elem("Point"))),
]
for v, ty in CASES:
    skip = I.no_convert(v, ty)
    if skip:
        out = I.coerce(v, ty, I.module_env)
        if out is not v:
            bad += 1
            print("FAIL: skipped but coerce changed", v, ty.path)
# the cases that must NOT be skipped
for v, ty in [(1.5, t("Float")), (3, t("Float")), (True, t("Int")), (2, t("Float")), (ListV([1], None), t("List", elem("Point")))]:
    if I.no_convert(v, ty):
        bad += 1
        print("FAIL: skipped a value that needs conversion", v, ty.path)
# a ListV whose elements were not marked needs the rebuild; a marked one does not
lv = ListV([1.0, 2.0], None)
if I.no_convert(lv, t("List", elem("Float"))):
    bad += 1; print("FAIL: unmarked list skipped")
print("predicate cases", len(CASES), "bad", bad)

PROG = '''fn size(xs List[Int]) Int
  len(xs)

fn scale(x Float) Float
  x * 2.0

fn word(s String, n Int) String
  s + "!"

println(size(List(6, 2, 3)))
println(scale(1.5))
println(word("hi", 2))
'''
with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
    f.write(PROG)
r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
os.unlink(f.name)
print(r.stdout.strip())
if r.returncode != 0 or r.stdout.split()[:1] != ["3"] or "hi!" not in r.stdout:
    bad += 1; print("FAIL: program output", r.stdout, r.stderr)
# indexing uses parentheses: xs(0), grid(1, 2), nested(1)(0); brackets on a variable are a compile error
IDX = '''fn first(xs List[Int]) Int
  xs(0)

word = "hello"
println(first(List(6, 2, 3)))
println(word(1) == 101)
nested = List(List(1, 2), List(3, 4))
println(nested(1)(0))
'''
BRACKET = """xs = List(6, 2, 3)
println(xs[0])
"""
def run_src(src):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    return r
r = run_src(IDX)
if r.returncode != 0 or r.stdout.split() != ["6", "true", "3"]:
    bad += 1; print("FAIL: parenthesis indexing", r.stdout, r.stderr)
r = run_src(BRACKET)
if r.returncode == 0 or "write `xs(0)`" not in (r.stdout + r.stderr):
    bad += 1; print("FAIL: bracket index was not rejected", r.stdout, r.stderr)
print("indexing ok" if bad == 0 else "indexing failed")
print("ok" if bad == 0 else f"{bad} failed")
sys.exit(1 if bad else 0)

