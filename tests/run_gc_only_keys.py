"""A pool or memory-budget setting with mode gc-on is an error: those settings apply only with GC off (lesson 53).
Run: python3 tests/run_gc_only_keys.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []

def chk(name, manifest, want_ok, needle=None):
    d = tempfile.mkdtemp(prefix="mxmode")
    open(os.path.join(d, "Moxie.toml"), "w").write(manifest)
    open(os.path.join(d, "main.mxi"), "w").write("println(1)\n")
    r = subprocess.run([sys.executable, "-m", "moxie", "check", "main.mxi"], cwd=d,
                       env=dict(os.environ, PYTHONPATH=ROOT), capture_output=True, timeout=60)
    out = r.stdout.decode() + r.stderr.decode()
    ok = (r.returncode == 0) == want_ok and (needle is None or needle in out)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[:300]!r}"))
    if not ok: fails.append(name)

chk("gc-on with [fibers] strings and temps is an error",
    'name = "app"\nmode = "gc-on"\n\n[fibers]\nstrings = "24KiB"\ntemps = "40KiB"\n', False, "GC off only")
chk("gc-on with [fibers] memory is an error",
    'name = "app"\nmode = "gc-on"\n\n[fibers]\nmemory = "64KiB"\n', False, "[fibers] memory")
chk("gc-on with [program] memory is an error",
    'name = "app"\nmode = "gc-on"\n\n[program]\nmemory = "1MiB"\n', False, "[program] memory")
chk("gc-on with [pools] warn_threshold is an error",
    'name = "app"\nmode = "gc-on"\n\n[pools]\nwarn_threshold = 5\n', False, "[pools] warn_threshold")
chk("no mode (gc-on) with a budget is an error",
    'name = "app"\n\n[fibers]\nstack = "16KiB"\n', False, "GC off only")
chk("gc-on with only fiber limit is fine",
    'name = "app"\nmode = "gc-on"\n\n[fibers]\nlimit = 2\n', True)
chk("gc-off with budgets is fine",
    'name = "app"\nmode = "gc-off"\n\n[fibers]\nstrings = "24KiB"\ntemps = "40KiB"\n', True)
print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
