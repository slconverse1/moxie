"""Haskell-style sequences `hs{...}` (HASKELL-SEQUENCES.md): Haskell's fixities inside, `<$>` and `<*>` only there, `>>=` and `>>`
desugar to flat_map, moxie words and moxie-only operators are errors inside.  Run: python3 tests/run_hs.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = '''sq = (x Int) -> x * x
r1 Result[Int, Error] = Ok(1)
r2 Result[Int, Error] = Ok(2)
xs = List(1, 2, 3)
'''
fails = []

def case(name, body, cmd, rc_want, *wants):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(PRE + body)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", cmd, f.name], cwd=ROOT, capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(f.name)
    out = r.stdout + r.stderr
    ok = (r.returncode == 0) == (rc_want == 0) and all(w in out for w in wants)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out.strip()[:200]!r}"))
    if not ok:
        fails.append(name)

case("fmap inside hs", 'println(hs{sq <$> xs})\n', "run", 0, "List(1, 4, 9)")
case("Haskell precedence: * before +", 'println(hs{1 + 2 * 3})\n', "run", 0, "7")
case("bind with >>= inside hs", 'println(hs{sq <$> Some(4) >>= (x Int) -> Some(x + 1)})\n', "run", 0, "Some(17)")
case("applicative <*> inside hs", 'println(hs{curry((a, b) -> a + b) <$> r1 <*> r2})\n', "run", 0, "Ok(3)")
case(">> runs the next step on success", 'println(hs{r1 >> Ok(7)})\n', "run", 0, "Ok(7)")
case("<$> outside hs is an error", 'println(sq <$> xs)\n', "check", 2, "only allowed inside `hs{...}`")
case("<*> outside hs is an error", 'println(r1 <*> r2)\n', "check", 2, "only allowed inside `hs{...}`")
case("<$> and == don't chain without parentheses", 'println(hs{sq <$> xs == xs})\n', "check", 2, "don't chain")
case("== chains are an error inside hs", 'println(hs{1 == 2 == true})\n', "check", 2, "don't chain")
case("and is a moxie word inside hs", 'println(hs{true and false})\n', "check", 2, "moxie word")
case("|> inside hs is an error", 'println(hs{xs |> len})\n', "check", 2, "isn't allowed inside `hs{...}`")
case("an empty hs{} is an error", 'println(hs{})\n', "check", 2, "empty")
case("shift still works outside hs", 'println(1 >> 2)\n', "run", 0, "0")

print()
print("FAILURES: " + ", ".join(fails) if fails else "all hs tests passed")
sys.exit(1 if fails else 0)
