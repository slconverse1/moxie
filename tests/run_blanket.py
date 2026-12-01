"""Blanket impls: `impl[T Bound] Iface for T` gives Iface to every type that has Bound. Run: python3 tests/run_blanket.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = ("interface Drawable\n  fn draw(self) String\ninterface Renderable\n  fn render(self) String\nimpl[T Drawable] Renderable for T\n  override fn render(self) String\n    \"<${self.draw()}>\"\ntuple Card(name String)\nimpl Drawable for Card\n  override fn draw(self) String\n    \"card ${self.name}\"\n")
def run(src, cmd="run"):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", cmd, f.name], cwd=ROOT, capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(f.name)
    return r.returncode, r.stdout + r.stderr
CASES = [
 ("a type with the bound gets the interface", HEAD + 'println(Card(name: "ace").render())\n', 0, "<card ace>\n"),
 ("a type without the bound does not",
  HEAD + 'tuple Rock(w Int)\nfn show(r Renderable) String\n  r.render()\nprintln(show(Rock(w: 1)))\n', 2, "doesn't implement `Renderable`"),
 ("an explicit impl and a blanket that reaches the same type is an error",
  HEAD + 'tuple Dot(x Int)\nimpl Drawable for Dot\n  fn draw(self) String\n    "dot"\nimpl Renderable for Dot\n  override fn render(self) String\n    "explicit"\nprintln(Dot(x: 1).render())\n', 2, "would be silently ignored"),
 ("an explicit impl is fine where the blanket doesn't reach",
  HEAD + 'tuple Dot(x Int)\nimpl Renderable for Dot\n  override fn render(self) String\n    "explicit"\nprintln(Dot(x: 1).render())\n', 0, "explicit\n"),
 ("a bounded generic function sees the blanket",
  HEAD + 'fn show[R Renderable](r R) String\n  r.render()\nprintln(show(Card(name: "k")))\n', 0, "<card k>\n"),
]
fails = []
for name, src, rc_want, want in CASES:
    rc, out = run(src)
    good = (rc == 0) == (rc_want == 0) and (want in out if rc_want else out == want)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={rc} {out.strip()[:200]!r}"))
    if not good:
        fails.append(name)
sys.exit(1 if fails else 0)
