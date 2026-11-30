"""The type unifier written in moxie (moxie/selfhost/tys.mxi) gives the same joins as moxie/tys.py: `join` on the scalar types below,
and `join_ty` on every pair of the structured types below (applied types, tuples and function types, with the unknown type inside).
Run: python3 tests/run_selfhost_tys.py"""
import os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from moxie import tys

NAMES = ["", "Int", "Int8", "Int64", "UInt8", "Float", "Decimal", "String", "Bool"]
SIZED = {"Int8", "Int16", "Int32", "Int64", "UInt8", "UInt16", "UInt32", "UInt64"}

# Structured types: None is the unknown type; a string is a scalar; ("app", head, args), ("tup", items), ("fn", params, ret).
STRUCTS = [
    None, "Int", "Int8", "Float", "String",
    ("app", "List", (None,)), ("app", "List", ("Int",)), ("app", "List", ("Int8",)), ("app", "List", ("Float",)),
    ("app", "List", ("String",)), ("app", "Map", ("Int", "String")), ("app", "Map", (None, "String")),
    ("app", "List", (("app", "List", ("Int",)),)), ("app", "List", ()),
    ("tup", ("Int", "String")), ("tup", ("Int",)), ("tup", (None, "Bool")),
    ("fn", ("Int",), "Bool"), ("fn", ("Int",), None), ("fn", ("Int8",), "Bool"), ("fn", (), "Int"),
]

def py_type(n):
    """The checker's form of a type: a sized integer is a Sized, and a structured type's parts are converted the same way."""
    if n is None:
        return None
    if isinstance(n, str):
        if n == "":
            return None
        return tys.Sized(n) if n in SIZED else n
    if n[0] == "app":
        return ("app", n[1], tuple(py_type(a) for a in n[2]))
    if n[0] == "tup":
        return ("tup", tuple(py_type(a) for a in n[1]))
    return ("fn", tuple(py_type(a) for a in n[1]), py_type(n[2]))

def render(t):
    """One string per type, the same for the Python and the moxie results."""
    if t is None:
        return "?"
    if isinstance(t, tys.Sized):
        return t.wt
    if isinstance(t, str):
        return t
    if t[0] == "app":
        return f"{t[1]}<{','.join(render(a) for a in t[2])}>"
    if t[0] == "tup":
        return f"({','.join(render(a) for a in t[1])})"
    return f"fn({','.join(render(a) for a in t[1])})->{render(t[2])}"

def mx(n):
    """The moxie expression for a structured type."""
    if n is None:
        return "Unknown"
    if isinstance(n, str):
        return f'Scalar("{n}")'
    if n[0] == "app":
        return f'App("{n[1]}", List({", ".join(mx(a) for a in n[2])}))'
    if n[0] == "tup":
        return f'Tup(List({", ".join(mx(a) for a in n[1])}))'
    return f'Fn(List({", ".join(mx(a) for a in n[1])}), {mx(n[2])})'

def expected():
    out = []
    for a in NAMES:
        for b in NAMES:
            r = tys.join(py_type(a), py_type(b))
            out.append(f"{a}|{b}|{'' if r is None else 'conflict' if r == 'conflict' else render(r)}")
    for a in STRUCTS:
        for b in STRUCTS:
            r = tys.join(py_type(a), py_type(b))
            out.append(render(r) if r != "conflict" else "conflict")
    return out

def main():
    lib = open(os.path.join(ROOT, "moxie", "selfhost", "tys.mxi"), encoding="utf-8").read()
    calls = []
    for a in NAMES:
        for b in NAMES:
            calls.append(f'println("{a}|{b}|" + join("{a}", "{b}"))')
    # render is written in moxie too, so that both sides print the same text
    lib += '''
forward fn render_all(xs List[Ty], i Int) String

fn render(t Ty) String
  when t
    Unknown -> "?"
    Scalar(n) -> n
    App(h, xs) -> "${h}<${render_all(xs, 0)}>"
    Tup(xs) -> "(${render_all(xs, 0)})"
    Fn(ps, r) -> "fn(${render_all(ps, 0)})->${render(r)}"
    Conflict -> "conflict"

fn render_all(xs List[Ty], i Int) String
  if i >= len(xs)
    ""
  elif i == len(xs) - 1
    render(xs(i))
  else
    render(xs(i)) + "," + render_all(xs, i + 1)
'''
    for a in STRUCTS:
        for b in STRUCTS:
            calls.append(f"println(render(join_ty({mx(a)}, {mx(b)})))")
    path = os.path.join(ROOT, "tests", "_selfhost_tys_driver.mxi")
    open(path, "w", encoding="utf-8").write(lib + "\n" + "\n".join(calls) + "\n")
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", "run", path], capture_output=True, text=True, cwd=ROOT, timeout=600)
    finally:
        os.unlink(path)
    if r.returncode != 0:
        print("FAIL: the moxie slice did not run:", (r.stdout + r.stderr)[-600:])
        return 1
    got = r.stdout.rstrip("\n").split("\n")
    want = expected()
    bad = [(g, w) for g, w in zip(got, want) if g != w]
    if len(got) == len(want) and not bad:
        print(f"ok    {len(want)} joins agree with moxie/tys.py: {len(NAMES) ** 2} scalar, {len(STRUCTS) ** 2} structured")
        return 0
    print("FAIL:", bad[:5] if bad else f"{len(got)} lines, expected {len(want)}")
    return 1

sys.exit(main())
