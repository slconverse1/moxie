"""Free style enum declarations: a case's fields on indented lines under its name, and a header's values under each case.  Run: python3 tests/run_enum_free.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run(src, flags=()):
    with tempfile.NamedTemporaryFile("w", suffix=".mxi", delete=False) as f:
        f.write(src)
    try:
        r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", f.name], cwd=ROOT, capture_output=True, timeout=60)
        rc, out = r.returncode, r.stdout.decode() + r.stderr.decode()
    except subprocess.TimeoutExpired:
        rc, out = -9, "TIMEOUT"
    os.unlink(f.name)
    return rc, out

fails = []
def chk(name, src, rc_want, *wants):
    for flags in ((), ("--gc",)):
        rc, out = run(src, flags)
        ok = rc == rc_want and all(w in out for w in wants)
        label = name + (" (gc)" if flags else "")
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[:300]!r}"))
        if not ok: fails.append(label)

SHAPE = '''enum Shape deriving show
  Circle
    r Int
  Rect
    w Int
    h Int
  Dot
'''
chk("Circle and Rect take their fields on indented lines",
    SHAPE + 'println(Circle(2))\nprintln(Rect(3, 4))\nprintln(Dot)\n', 0, "Circle(r: 2)\nRect(w: 3, h: 4)\nDot")
chk("a free-style case matches in a when arm",
    SHAPE + 'when Rect(3, 4)\n  Rect(w, h) -> println(w * h)\n  Circle(r) -> println(r)\n  Dot -> println(0)\n', 0, "12")
chk("the strict form still works",
    'enum Shape deriving show\n  Circle(r Int)\n  Rect(w Int, h Int)\nprintln(Rect(3, 4))\n', 0, "Rect(w: 3, h: 4)")
PLANET = '''enum Planet(
  mass Double
  radius Double
)
  MERCURY
    mass: 3.303e23
    radius: 2.4397e6
  VENUS
    mass: 4.869e24
    radius: 6.0518e6
  EARTH
    mass: 5.976e24
    radius: 6.3781e6

impl Planet
  fn surface_gravity() Double
    6.673e-11 * mass / (radius * radius)
'''
chk("a free-style Planet header with values under each case",
    PLANET + 'println(len(Planet.values()))\nprintln(Planet.EARTH.surface_gravity())\n', 0, "3\n9.802775697614821")
chk("a case block with a line that is not a field",
    'enum Shape\n  Circle\n    1 Int\n', 2, "a case field is a name and a type")
print(f"{len(fails)} failed")
sys.exit(1 if fails else 0)
