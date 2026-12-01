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
     PRE + 'fn dog(d Dog) String = d.name\nprintln(dog((name: "Rex", age: 3)))\n', 2, "Dog")
# open question 2: an anonymous tuple at a union parameter (not a declared tuple, so decision 1 gives no conversion)
case("an anonymous tuple at a union parameter is a compile error, not a run-time abort",
     PRE + 'fn who(p Pet) String = when p\n  Dog(name) -> "dog ${name}"\n  Cat(name, lives) -> "cat ${name}"\nprintln(who((name: "Rex")))\n', 2, "Pet")
case("an anonymous union member with a missing field is a compile error",
     'tuple Dog(name String)\nunion type Pet = Dog | (name String, lives Int)\n'
     'fn who(p Pet) String = when p\n  Dog(name) -> "dog ${name}"\n  (name: n, lives: l) -> "anon ${n} ${l}"\nprintln(who((name: "Rex")))\n', 2, "lives")
# when on a union arm narrows an anonymous member
case("a when arm narrows an anonymous union member",
     'union type Thing = (name String) | Int\nfn show(t Thing) String = when t\n  (name: n) -> "named ${n}"\n  _ -> "other"\nprintln(show((name: "Ann")))\n', 0, "named Ann")
case("an anonymous union member with all fields runs",
     'tuple Dog(name String)\nunion type Pet = Dog | (name String, lives Int)\n'
     'fn who(p Pet) String = when p\n  Dog(name) -> "dog ${name}"\n  (name: n, lives: l) -> "anon ${n} ${l}"\nprintln(who(Dog("Rex")))\nprintln(who((name: "Rex", lives: 9)))\n', 0, "dog Rex", "anon Rex 9")

print()
print("FAILURES: " + ", ".join(fails) if fails else "all anonymous-tuple tests passed")
sys.exit(1 if fails else 0)
