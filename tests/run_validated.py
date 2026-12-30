"""The `fp.validated` package and the `and` blocks that use it: every error is collected, in both dialects.  Run: python3 tests/run_validated.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = '''import names (Validated, Valid, Invalid) from fp.validated
fn check_age(n Int) Validated[Int, List[String]]
  if n < 0
    Invalid(List("age is negative"))
  else
    Valid(n)
fn check_name(s String) Validated[String, List[String]]
  if s == ""
    Invalid(List("name is empty"))
  else
    Valid(s)
'''
CASES = [
 ("both errors are collected", HEAD + 'r = for\n  and a in check_age(-1)\n  and b in check_name("")\n  yield (a, b)\nprintln(r)\n', 0, 'Validated.Invalid(errors: List("age is negative", "name is empty"))'),
 ("one error is kept", HEAD + 'r = for\n  and a in check_age(-1)\n  and b in check_name("Ann")\n  yield (a, b)\nprintln(r)\n', 0, 'Validated.Invalid(errors: List("age is negative"))'),
 ("all valid", HEAD + 'r = for\n  and a in check_age(3)\n  and b in check_name("Ann")\n  yield (a, b)\nprintln(r)\n', 0, 'Validated.Valid(value: (3, "Ann"))'),
 ("map changes a valid value", HEAD + 'println(check_age(4).fmap((n) -> n * 10))\n', 0, 'Validated.Valid(value: 40)'),
 ("an error passes through map", HEAD + 'println(check_age(-4).fmap((n) -> n * 10))\n', 0, 'Validated.Invalid(errors: List("age is negative"))'),
]
fails = []
for name, src, rc_want, want in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and want in out
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if flags else "") + ("" if ok else f"  rc={rc} {out[:200]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
