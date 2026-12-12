"""Check the GC wording in docs/spec.md sections 10-29 (see tools/check_gc_coverage.py).

Also checks that the detector itself catches an un-noted GC claim, so the
check cannot pass by doing nothing.
"""
import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("chk", ROOT / "tools" / "check_gc_coverage.py")
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)

failed = 0

def report(ok, name):
    global failed
    print(("ok    " if ok else "FAIL  ") + name)
    if not ok:
        failed += 1

# 1. The detector flags a GC-only claim with no GC note.
bad = "## 21. Test {#s21}\n\n- **Pools.** The compiler tallies the atoms in the pool header.\n"
with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
    f.write(bad)
chk.SPEC = Path(f.name)
report(chk.main(["--strict"]) == 1, "detector flags an un-noted pool claim")

# 2. The detector passes the same claim once it has a GC note.
good = bad.replace("pool header.", "pool header. If GC is on, there are no pools.")
with open(f.name, "w", encoding="utf-8") as g:
    g.write(good)
report(chk.main(["--strict"]) == 0, "detector passes a noted pool claim")
Path(f.name).unlink()

# 3. The real spec, sections 10-29, has no flagged bullets.
chk.SPEC = ROOT / "docs" / "spec.md"
report(chk.main(["--strict"]) == 0, "docs/spec.md sections 10-29 have GC wording wherever needed")

sys.exit(1 if failed else 0)
