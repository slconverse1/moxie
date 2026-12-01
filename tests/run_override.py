"""Kotlin's override rule: a member of an impl that corresponds to a member of its interface is written `override`;
`override` names a member the interface has; an impl with no interface has no overrides.  Run: python3 tests/run_override.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
IFACE = '''interface Named
  fn name(self) String
  fn tag(self) String
tuple Cat deriving show
  nm String
'''

def case(name, body, rc_want, *wants):
    d = tempfile.mkdtemp(prefix="mxovr")
    p = os.path.join(d, "t.mxi")
    open(p, "w").write(IFACE + body)
    r = subprocess.run([sys.executable, "-m", "moxie", "check", p], cwd=ROOT, capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    ok = (r.returncode == 0) == (rc_want == 0) and all(w in out for w in wants)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {r.returncode}) {out[:300]!r}"))
    if not ok:
        fails.append(name)

case("an interface member written override is fine",
     'impl Named for Cat\n  override fn name(self) String = self.nm\n  override fn tag(self) String = "c"\n', 0)
case("an interface member without override is an error",
     'impl Named for Cat\n  fn name(self) String = self.nm\n  override fn tag(self) String = "c"\n', 2, "must write `override name`")
case("override on a name the interface lacks is an error",
     'impl Named for Cat\n  override fn name(self) String = self.nm\n  override fn tag(self) String = "c"\n  override fn extra(self) Int = 1\n', 2, "has no member `extra`")
case("an impl-specific function needs no override",
     'impl Named for Cat\n  override fn name(self) String = self.nm\n  override fn tag(self) String = "c"\n  fn shout(self) String = self.nm\n', 0)
case("override in an inherent impl is an error",
     'impl Cat\n  override fn shout(self) String = self.nm\n', 2, "has no interface to override")
case("an unmarked inherent function is fine",
     'impl Cat\n  fn shout(self) String = self.nm\n', 0)

print()
print("FAILURES: " + ", ".join(fails) if fails else "all override tests passed")
sys.exit(1 if fails else 0)
