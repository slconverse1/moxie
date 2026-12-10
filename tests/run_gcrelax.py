"""moxie/gc stores capturing closures anywhere; GC-free moxie still refuses.  Run: python3 tests/run_gcrelax.py"""
import subprocess, sys, os, tempfile
from modeproj import make, drop, cli_flags
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = 'tuple H deriving show\n  f (Int) -> Int\nfn make(k Int) H\n  H(f: (x) -> x + k)\nhl = List(make(1), make(2))\nprintln(hl(1).f(10))\nds = Dict("a" -> (x) -> x * 3)\nprintln(ds("a").unwrap()(4))\n'
CASES = [("moxie/gc stores a capturing closure", ["--gc"], "12\n12", None),
         ("GC-free moxie refuses it", [], None, "only plain functions can be stored")]
fails = []
for name, flags, out_has, err_has in CASES:
    f = make(SRC, "--gc" in flags, "t.mx")
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *cli_flags(flags), f], capture_output=True, text=True, cwd=ROOT, timeout=120)
    drop(f)
    ok = (out_has is None or out_has in r.stdout) and (err_has is None or err_has in r.stdout + r.stderr) and "Traceback" not in r.stderr
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  -> {(r.stdout + r.stderr).strip()[-200:]!r}"))
    if not ok:
        fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
