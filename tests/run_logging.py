"""The `logging` package: levels, thresholds, fields, and the output lines, in both dialects.  Run: python3 tests/run_logging.py"""
import os, subprocess, sys, tempfile
from modeproj import trim_imports
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(trim_imports(src))
    r = subprocess.run([sys.executable, "-m", "moxie", "run", *flags, f.name], cwd=ROOT, capture_output=True, timeout=120)
    os.unlink(f.name)
    return r.returncode, (r.stdout + r.stderr).decode()

HEAD = "import names (Level, Debug, Info, Warn, Severe, logger, debug, info, warn, severe, emit, enabled) from logging\n"
CASES = [
 ("a message at the threshold is written", HEAD + 'info(logger("app", Info), "starting")\n', 0, "INFO app: starting"),
 ("a message below the threshold is dropped", HEAD + 'debug(logger("app", Info), "hidden")\n', 0, "hidden"),
 ("warn and severe are written", HEAD + 'warn(logger("app", Info), "disk low")\nsevere(logger("app", Info), "failed")\n', 0, "WARN app: disk low\nSEVERE app: failed"),
 ("fields are written in order", HEAD + 'emit(logger("app", Debug), Info, "done", List(("code", "7"), ("file", "a.txt")))\n', 0, "INFO app: done code=7 file=a.txt"),
 ("enabled follows the threshold", HEAD + 'println(enabled(logger("app", Warn), Info))\nprintln(enabled(logger("app", Warn), Severe))\n', 0, "false\ntrue"),
]
fails = []
for name, src, rc_want, want in CASES:
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and want in out
        if name == "a message below the threshold is dropped":
            ok = rc == rc_want and "hidden" not in out
        print(("ok    " if ok else "FAIL  ") + name + (" (gc)" if flags else "") + ("" if ok else f"  rc={rc} {out[:200]!r}"))
        if not ok: fails.append(name)
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
