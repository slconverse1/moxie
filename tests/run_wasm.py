"""The WebAssembly spike (moxie/wasm) gives the same output as the reference interpreter for the programs below, and refuses the
ones outside its subset. The modules run under Node (moxie/wasm/run.js). Run: python3 tests/run_wasm.py"""
import os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.abspath(__file__)) + "/.."
sys.path.insert(0, ROOT)
from moxie.parser import parse_program
from moxie.check import check_program
from moxie.wasm.compile import compile_program, Unsupported

PROGRAMS = [
    ("arithmetic and precedence", "println(1 + 2 * 3)\nprintln((1 + 2) * 3)\nprintln(17 / 5)\nprintln(17 % 5)\nprintln(-4 + 1)\n"),
    ("a function", "fn sq(x Int) Int = x * x\nprintln(sq(7))\n"),
    ("recursion", "fn fib(n Int) Int\n  if n < 2 then n else fib(n - 1) + fib(n - 2)\nprintln(fib(10))\nprintln(fib(15))\n"),
    ("comparisons and Bool operators", "fn between(x Int, lo Int, hi Int) Int\n  if x >= lo and x <= hi then 1 else 0\nprintln(between(5, 1, 9))\nprintln(between(12, 1, 9))\n"),
    ("not", "fn pos(x Int) Int\n  if not (x < 0) then x else 0 - x\nprintln(pos(-3))\nprintln(pos(4))\n"),
    ("several functions", "fn add(a Int, b Int) Int = a + b\nfn twice(x Int) Int = add(x, x)\nprintln(twice(add(1, 2)))\n"),
]
OUTSIDE = [
    ("a String", "println(\"hi\")\n"),
    ("a Float function", "fn half(x Float) Float = x / 2.0\nprintln(1)\n"),
]

def interp(src):
    d = tempfile.mkdtemp()
    try:
        path = os.path.join(d, "p.mxi")
        open(path, "w", encoding="utf-8").write(src)
        r = subprocess.run([sys.executable, "-m", "moxie", "run", path], cwd=ROOT, capture_output=True, text=True, timeout=300)
        return r.stdout
    finally:
        shutil.rmtree(d)

def prelude_names():
    from moxie.interp import Interp
    return set(Interp().prelude.vars)

def wasm(src):
    prog = parse_program(src, "p.mxi")
    diags = check_program(prog, PRELUDE)
    if diags:
        raise AssertionError(f"the checker rejected the program: {diags[0].msg}")
    return compile_program(prog)

def run_node(data):
    d = tempfile.mkdtemp()
    try:
        path = os.path.join(d, "p.wasm")
        open(path, "wb").write(data)
        r = subprocess.run(["node", os.path.join(ROOT, "moxie", "wasm", "run.js"), path], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout, r.stderr
    finally:
        shutil.rmtree(d)

PRELUDE = prelude_names()

def main():
    bad = 0
    for name, src in PROGRAMS:
        want = interp(src)
        try:
            rc, got, err = run_node(wasm(src))
        except Exception as e:
            bad += 1
            print(f"FAIL  {name}: {e}")
            continue
        if rc == 0 and got == want:
            print(f"ok    {name}")
        else:
            bad += 1
            print(f"FAIL  {name}: rc {rc}\n  want {want!r}\n  got  {got!r}\n  {err[-300:]}")
    for name, src in OUTSIDE:
        prog = parse_program(src, "p.mxi")
        check_program(prog, PRELUDE)
        try:
            compile_program(prog)
            bad += 1
            print(f"FAIL  {name}: compiled, but it is outside the subset")
        except Unsupported:
            print(f"ok    {name} is refused")
    print(f"{len(PROGRAMS) + len(OUTSIDE) - bad} of {len(PROGRAMS) + len(OUTSIDE)} passed")
    return 1 if bad else 0

sys.exit(main())
