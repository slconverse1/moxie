"""Contextual parameters (`using`): found by type from the call's scope.  Run: python3 tests/run_using.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CTX = '''tuple Context deriving show
  user String
fn send(url String, using ctx Context) Unit
  println("${url} ${ctx.user}")
'''

# (name, source, how, text): how is "run" (exit 0 and text in output) or "fail" (nonzero exit and text in output)
CASES = [
 ("a call that leaves out using, with nothing in scope, is a compile error",
  'tuple Context deriving show\n  name String\nfn greet(msg String, using ctx Context) String\n  "$(ctx.name): $msg"\nprintln(greet("hi"))\n', "fail", "no `using` value of type `Context` in scope"),
 ("a top-level using is found by type, whatever the names",
  CTX + 'using c = Context(user: "ann")\nsend("u", using)\n', "run", "u ann"),
 ("a using declared inside a function body is found at the call",
  CTX + 'fn begin() Unit\n  using c = Context(user: "ann")\n  send("u", using)\nbegin()\n', "run", "u ann"),
 ("the innermost scope wins",
  CTX + 'using c = Context(user: "outer")\nfn begin() Unit\n  using d = Context(user: "inner")\n  send("u", using)\nbegin()\nsend("v", using)\n', "run", "u inner\nv outer"),
 ("two values of the type in one scope are ambiguous",
  CTX + 'using a = Context(user: "ann")\nusing b = Context(user: "bob")\nsend("u", using)\n', "fail", "ambiguous"),
 ("two in one function scope are ambiguous too",
  CTX + 'fn begin() Unit\n  using a = Context(user: "ann")\n  using b = Context(user: "bob")\n  send("u", using)\nbegin()\n', "fail", "ambiguous"),
 ("values of different types don't clash",
  CTX + 'tuple Other deriving show\n  n Int\nusing a = Context(user: "ann")\nusing b = Other(n: 1)\nsend("u", using)\n', "run", "u ann"),
 ("a using parameter is a candidate for calls in the body",
  'tuple Context deriving show\n  user String\nfn inner(using ctx Context) Unit\n  println("inner ${ctx.user}")\nfn outer(n Int, using ctx Context) Unit\n  inner(using)\nfn begin() Unit\n  using c = Context(user: "zed")\n  outer(1, using)\nbegin()\n', "run", "inner zed"),
 ("an interface-typed using parameter with no implementing value in scope is a compile error",
  'interface Clock\n  fn (Self) now() Int\ntuple Fixed\n  t Int\nimpl Clock for Fixed\n  override fn (Self) now() Int = self.t\nfn stamp(using c Clock) Int = c.now() + 1\nfn outer() Int\n  using c = Fixed(t: 100)\n  stamp()\nprintln(outer())\nprintln(stamp())\n', "fail", "no `using` value implementing `Clock`"),
 ("an interface-typed using value in a block scope is found",
  'interface Clock\n  fn (Self) now() Int\ntuple Fixed\n  t Int\nimpl Clock for Fixed\n  override fn (Self) now() Int = self.t\nfn stamp(using c Clock) Int = c.now() + 1\nfn inner() Int\n  if true\n    using c = Fixed(t: 900)\n    stamp()\n  else\n    0\nprintln(inner())\n', "run", "901"),
 ("a top-level using used in a constant assignment runs (the compiler does not fold it early)",
  'fn stamp(using c Int) Int = c + 1\nusing c = 5\nx = stamp()\nprintln(x)\n', "run", "6"),
 ("no value in scope is an error",
  CTX + 'send("u", using)\n', "fail", "no `using` value of type `Context`"),
 ("a using of another type doesn't count",
  CTX + 'tuple Other deriving show\n  n Int\nusing b = Other(n: 1)\nsend("u", using)\n', "fail", "no `using` value of type `Context`"),
 ("a using declared later at the top level still serves a function body",
  CTX + 'fn begin() Unit\n  send("u", using)\nusing c = Context(user: "late")\nbegin()\n', "run", "u late"),
 ("a using in an enclosing function serves a lambda",
  CTX + 'fn begin() Unit\n  using c = Context(user: "ann")\n  f = fn () Unit\n    send("u", using)\n  f()\nbegin()\n', "run", "u ann"),
 ("a using parameter needs a name",
  CTX + 'fn outer(using Context) Unit\n  send("u", using)\nprintln(1)\n', "fail", "needs a name"),
 ("`using _` is not a name either",
  CTX + 'fn outer(using _ Context) Unit\n  send("u", using)\nprintln(1)\n', "fail", "needs a name"),
 ("a named using parameter is passed along",
  CTX + 'fn outer(n Int, using ctx Context) Unit\n  send("u", using)\n  println("outer ${n}")\nusing c = Context(user: "ann")\nouter(1, using)\n', "run", "u ann\nouter 1"),
]

fails = []
for name, src, how, word in CASES:
    for gc in (False, True):
        if how == "nogc-fail" and gc:
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
            f.write(src)
        cmd = [sys.executable, "-m", "moxie"] + (["--gc"] if gc else []) + ["run", f.name]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        os.unlink(f.name)
        o = r.stdout + r.stderr
        want_fail = how in ("fail", "nogc-fail")
        ok = ((r.returncode != 0) if want_fail else (r.returncode == 0)) and word in o
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if gc else "") + ("" if ok else f"  -> rc={r.returncode} {o.strip()[:300]}"))
        if not ok:
            fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
