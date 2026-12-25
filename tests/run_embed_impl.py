"""An impl of an interface that embeds others must supply every part's members.  Run: python3 tests/run_embed_impl.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('an impl of an embedding interface must supply the embedded members', 'interface Named\n  fn name(self) String\n\ninterface Greeter\n  Named\n  fn hello(self) String\n\ntuple Dog deriving show\n  n String\n\nimpl Greeter for Dog\n  override fn hello(self) String\n    "hi"\n\nfn greet[T Greeter](x T) String\n  x.hello()\n\nprintln(greet(Dog("rex")))\n', 'BAD', 'is missing `name`, which `Greeter` requires'),
 ('a separate impl of the embedded part counts', 'interface Named\n  fn name(self) String\n\ninterface Greeter\n  Named\n  fn hello(self) String\n\ntuple Dog deriving show\n  n String\n\nimpl Named for Dog\n  override fn name(self) String\n    self.n\n\nimpl Greeter for Dog\n  override fn hello(self) String\n    "hi"\n\nfn greet[T Greeter](x T) String\n  x.hello()\n\nprintln(greet(Dog("rex")))\n', 'OK', 'hi'),
 ('one impl of the combined interface supplies every part', 'interface Named\n  fn name(self) String\n\ninterface Greeter\n  Named\n  fn hello(self) String\n\ntuple Dog deriving show\n  n String\n\nimpl Greeter for Dog\n  override fn hello(self) String\n    "hi"\n\n  override fn name(self) String\n    self.n\n\nfn greet[T Greeter](x T) String\n  x.name()\n\nprintln(greet(Dog("rex")))\n', 'OK', 'rex'),
 ('a type with no impl of the combined interface', 'interface Named\n  fn name(self) String\n\ninterface Greeter\n  Named\n  fn hello(self) String\n\ntuple Dog deriving show\n  n String\n\nimpl Named for Dog\n  override fn name(self) String\n    self.n\n\nfn greet[T Greeter](x T) String\n  x.hello()\n\nprintln(greet(Dog("rex")))\n', 'BAD', "doesn't implement `Greeter`"),
]

fails = []
for name, src, want, word in CASES:
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    if want == "WARN":
        cmd = [sys.executable, "-m", "moxie", "check", p]
        good_rc = lambda rc: rc == 0
    elif want == "BAD":
        cmd = [sys.executable, "-m", "moxie", "--prove", "check", p]
        good_rc = lambda rc: rc != 0
    elif want == "RUN":
        cmd = [sys.executable, "-m", "moxie", "run", p]
        good_rc = lambda rc: rc != 0
    else:
        cmd = [sys.executable, "-m", "moxie", "run", p]
        good_rc = lambda rc: rc == 0
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    o = r.stdout + r.stderr
    good = good_rc(r.returncode) and (word in o if word else True)
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  -> rc={r.returncode} {o.strip()[:300]!r}"))
    if not good:
        fails.append(name)
print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
