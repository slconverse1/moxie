"""A Ring prints as Ring(...) with its items oldest first, and the print form uses the live items only."""
import os, subprocess, sys, tempfile
root = os.path.join(os.path.dirname(__file__), "..")
src = "r = Ring[Int](3)\nr = r + 1\nr = r + 2\nr = r + 3\nr = r + 4\nprintln(r)\nprintln(Ring[Int](2))\n"
with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
    f.write(src)
out = subprocess.run([sys.executable, "-m", "moxie", "--gc", "run", f.name], cwd=root, capture_output=True, text=True)
os.unlink(f.name)
want = "Ring[3](2, 3, 4)\nRing[2]()\n"
ok = out.stdout == want
print("ok    ring prints oldest first" if ok else "FAIL  ring prints: %r %r" % (out.stdout, out.stderr[-200:]))
sys.exit(0 if ok else 1)
