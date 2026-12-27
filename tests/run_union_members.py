"""Union members: a method or an interface bound must hold for every member the checker can tell about.  Run: python3 tests/run_union_members.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = tempfile.mkdtemp()
GET = 'fn get(xs List[Int], i Int where i >= 0 and i < len(xs)) Int\n  xs(i)\n'
POS = 'fn half(n Int where n > 0) Int\n  n / 2\n'
OK, BAD, RUN = 0, 2, 1
CASES = [
 ('a method the built-in member lacks is an error', 'interface Speaker\n  fn speak(self) String\n\ntuple Dog deriving show\n  name String\n\nimpl Speaker for Dog\n  override fn speak(self) String\n    self.name\n\nfn talk(x Dog | Int) String\n  x.speak()\n\nprintln(talk(Dog("rex")))\n', 'BAD', 'which has no method `speak`'),
 ('an impl on a built-in member is used', 'interface Speaker\n  fn speak(self) String\n\nimpl Speaker for Int\n  override fn speak(self) String\n    "int"\n\nimpl Speaker for String\n  override fn speak(self) String\n    "str"\n\nfn talk(x Int | String) String\n  x.speak()\n\nprintln(talk(4))\n', 'OK', 'int'),
 ('a union passed to an interface bound must implement it', 'interface Speaker\n  fn speak(self) String\n\ntuple Dog deriving show\n  name String\n\nimpl Speaker for Dog\n  override fn speak(self) String\n    self.name\n\nfn talk[T Speaker](x T) String\n  x.speak()\n\nfn route(x Dog | Int) String\n  talk(x)\n\nprintln(route(Dog("rex")))\n', 'BAD', "doesn't implement `Speaker`"),
 ('a prelude function applies to every member', 'interface Speaker\n  fn speak(self) String\n\nfn talk(x Int | String) String\n  show(x)\n\nprintln(talk(5))\n', 'OK', '5'),
]

fails = []
for name, src, want, word in CASES:
    p = os.path.join(D, "t.mxi")
    open(p, "w").write(src)
    if want == "BAD":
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
