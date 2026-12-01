"""Anonymous tuples: conversion to declared tuples and union arms (ANONYMOUS-RECORDS.md, decision 1 and open question 2).
A program that the checker accepts must not fail with a type error at run time; a mismatch is a compile error.
Run: python3 tests/run_anonymous.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = '''tuple Dog(name String)
tuple Cat(name String, lives Int)
union type Pet = Dog | Cat
'''
fails = []

def case(name, body, rc_want, *wants):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(body)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    os.unlink(f.name)
    out = r.stdout + r.stderr
    ok = (r.returncode == 0) == (rc_want == 0) and all(w in out for w in wants) and "type error in call" not in out
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out.strip()[:200]!r}"))
    if not ok:
        fails.append(name)

# decision 1: conversion at a declared tuple parameter
case("an anonymous tuple converts to a declared tuple parameter",
     PRE + 'fn dog(d Dog) String = d.name\nprintln(dog((name: "Rex")))\n', 0, "Rex")
case("a declared tuple with an extra field is a compile error",
     PRE + 'fn dog(d Dog) String = d.name\nprintln(dog((name: "Rex", age: 3)))\n', 2, "extra field `age`")
# decided 2026-12-01: a union is judged one member at a time; exactly one fitting member converts
case("an anonymous tuple that fits one union member converts to it",
     PRE + 'fn who(p Pet) String = when p\n  Dog(name) -> "dog ${name}"\n  Cat(name, lives) -> "cat ${name}"\nprintln(who((name: "Rex")))\n', 0, "dog Rex")
case("an anonymous union member with a missing field is not chosen; the declared member that fits is",
     'tuple Dog(name String)\nunion type Pet = Dog | (name String, lives Int)\n'
     'fn who(p Pet) String = when p\n  Dog(name) -> "dog ${name}"\n  (name: n, lives: l) -> "anon ${n} ${l}"\nprintln(who((name: "Rex")))\n', 0, "dog Rex")
case("an anonymous union member with all fields runs",
     'tuple Dog(name String)\nunion type Pet = Dog | (name String, lives Int)\n'
     'fn who(p Pet) String = when p\n  Dog(name) -> "dog ${name}"\n  (name: n, lives: l) -> "anon ${n} ${l}"\nprintln(who(Dog("Rex")))\nprintln(who((name: "Rex", lives: 9)))\n', 0, "dog Rex", "anon Rex 9")
case("two members with the same fields: the call is ambiguous and names both",
     'tuple Dog(name String)\ntuple Cat(name String)\nunion type Pet = Dog | Cat\n'
     'fn who(p Pet) String = "x"\nprintln(who((name: "Rex")))\n', 2, "more than one member of `Pet`: Dog, Cat")
case("a when arm narrows an anonymous union member",
     'union type Thing = (name String) | Int\nfn show(t Thing) String = when t\n  (name: n) -> "named ${n}"\n  _ -> "other"\nprintln(show((name: "Ann")))\n', 0, "named Ann")
# decided 2026-12-01: an untyped lambda field blocks conversion; typed lambdas and named functions convert
case("an untyped lambda field blocks conversion",
     'tuple Button(label String, on_click (Int) -> Int)\nfn press(b Button) Int = b.on_click(1)\n'
     'println(press((label: "ok", on_click: (x) -> x + 1)))\n', 2, "untyped lambda")
case("a typed lambda field converts",
     'tuple Button(label String, on_click (Int) -> Int)\nfn press(b Button) Int = b.on_click(1)\n'
     'println(press((label: "ok", on_click: (x Int) -> x + 1)))\n', 0, "2")
case("a named function field converts",
     'tuple Button(label String, on_click (Int) -> Int)\nfn press(b Button) Int = b.on_click(1)\nfn inc(x Int) Int = x + 1\n'
     'println(press((label: "ok", on_click: inc)))\n', 0, "2")

print()
print("FAILURES: " + ", ".join(fails) if fails else "all anonymous-tuple tests passed")
sys.exit(1 if fails else 0)
