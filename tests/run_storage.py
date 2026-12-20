"""Storage delegates: `level Double by Percent` keeps a field's value in its stored form. A write or construction encodes the value
and the value reads back decoded, so a stored value can round. `delegate as D by C` runs the field delegate's rule first, then
stores the result, and D must hold only the stored value. Errors: `lazy` with `by`, a name that is not a storage delegate in
this file, a storage delegate for another type, missing or non-static encode and decode, and a field delegate that holds more
than the value. Run: python3 tests/run_storage.py"""
import os, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = []
D = tempfile.mkdtemp(prefix="mxstorage")

PCT = ("tuple Percent\n  hundredths Int16\n\nimpl Storage[Double, Int16] for Percent\n"
       "  static fn encode(v Double) Int16\n    cast[Int16](round(v * 100.0))\n"
       "  static fn decode(r Int16) Double\n    cast[Double](r) / 100.0\n\n")

CLAMP = ("tuple Clamp\n  value Int\n\nimpl FieldHandler[Int] for Clamp\n  fn get_value(self) Int\n    value\n"
         "  fn set_value(ref self, new_value Int) Unit\n    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value\n\n"
         "tuple Small\n  stored Int16\n\nimpl Storage[Int, Int16] for Small\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
         "  static fn decode(r Int16) Int\n    cast[Int](r)\n\n")


def run(src, *flags):
    p = os.path.join(D, "t.mx")
    open(p, "w").write(src)
    r = subprocess.run([sys.executable, "-m", "moxie", *flags, "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr


CASES = [
    ("a stored value reads back in its rounded form",
     PCT + "tuple Meter deriving show\n  level Double by Percent\nm = Meter(level: 2.555)\nprintln(m)\n", 0, ["Meter(level: 2.56)"], []),
    ("a write encodes, and the read decodes",
     PCT + "tuple Meter deriving show\n  level Double by Percent\nm = Meter(level: 1.0)\nm.level = 1.2\nprintln(\"${m.level}\")\n", 0, ["1.2"], []),
    ("a storage delegate with a field delegate: the setter runs first, then the value is stored",
     CLAMP + "tuple Gauge\n  level Int delegate as Clamp by Small\ng = Gauge(level: 150)\nprintln(\"${g.level}\")\ng.level = -20\nprintln(\"${g.level}\")\n",
     0, ["100", "0"], []),
    ("a lazy field cannot have a storage delegate",
     PCT + "tuple Meter\n  lazy level Double by Percent\n", 2, [], ["is `lazy` and has a storage delegate"]),
    ("a storage delegate must be declared in this file",
     "tuple Meter\n  level Double by Percent\n", 2, [], ["is not a storage delegate: write"]),
    ("a storage delegate for another type is an error",
     "tuple Percent\n  hundredths Int16\n\nimpl Storage[Int, Int16] for Percent\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
     "  static fn decode(r Int16) Int\n    cast[Int](r)\n\ntuple Meter\n  level Double by Percent\n", 2, [], ["is for `Int`, but"]),
    ("encode must be present",
     "tuple Percent\n  hundredths Int16\n\nimpl Storage[Double, Int16] for Percent\n  static fn decode(r Int16) Double\n    cast[Double](r) / 100.0\n\n"
     "tuple Meter\n  level Double by Percent\n", 2, [], ["needs `static fn encode"]),
    ("encode must be static",
     "tuple Percent\n  hundredths Int16\n\nimpl Storage[Double, Int16] for Percent\n  fn encode(v Double) Int16\n    cast[Int16](round(v * 100.0))\n"
     "  static fn decode(r Int16) Double\n    cast[Double](r) / 100.0\n\ntuple Meter\n  level Double by Percent\n", 2, [], ["needs `static fn encode"]),
    ("a field delegate with a storage delegate holds only the stored value",
     "tuple Wide\n  value Int\n  extra Int\n\nimpl FieldHandler[Int] for Wide\n  fn get_value(self) Int\n    value\n"
     "  fn set_value(ref self, new_value Int) Unit\n    value = new_value\n\n"
     "tuple Small\n  stored Int16\n\nimpl Storage[Int, Int16] for Small\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
     "  static fn decode(r Int16) Int\n    cast[Int](r)\n\ntuple Gauge\n  level Int delegate as Wide by Small\n",
     2, [], ["must have one field, of the field's type"]),
]

CASES.append(("a pattern binds a storage field's decoded value",
     PCT + "tuple Meter deriving show\n  level Double by Percent\n  name String\nm = Meter(level: 2.5, name: \"a\")\n"
     "Meter(level: lv, name: nm) = m\nprintln(\"${lv} ${nm}\")\n", 0, ["2.5 a"], []))

LIB = (PCT.replace("tuple Percent", "export tuple Percent").replace("impl Storage", "export impl Storage")
       + "export tuple Clamp\n  value Int\n\nexport impl FieldHandler[Int] for Clamp\n  fn get_value(self) Int\n    value\n"
         "  fn set_value(ref self, new_value Int) Unit\n    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value\n")


EXT_LIB = ("export cell = Atom(0)\n\nexport tuple Counter\n\nexport impl Storage[Int, Int16] for Counter\n"
           "  static fn encode(v Int) Int16\n    cast[Int16](v)\n  static fn decode(r Int16) Int\n    cast[Int](r)\n"
           "  static fn load() Int16\n    cast[Int16](@cell)\n  static fn save(r Int16) Unit\n    reset(cell, cast[Int](r))\n    ()\n")


def run_with_lib(main, lib=None):
    d = tempfile.mkdtemp(prefix="mxstorelib")
    open(os.path.join(d, "lib.mxi"), "w").write(LIB if lib is None else lib)
    p = os.path.join(d, "main.mxi")
    open(p, "w").write(main)
    r = subprocess.run([sys.executable, "-m", "moxie", "run", p], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    return r.returncode, r.stdout + r.stderr


IMPORTED_EXT = [
    ("external state from an imported package reads and writes its resource",
     "import lib\n\ntuple Hits deriving show\n  n Int by lib.Counter\n\nh = Hits(n: 5)\nprintln(h)\nprintln(@lib.cell)\n"
     "h.n = 9\nprintln(h.n)\n", 0, ["Hits(n: 5)", "5", "9"], []),
]

IMPORTED = [
    ("an imported storage delegate rounds a stored value",
     "import lib\ntuple Meter deriving show\n  level Double by lib.Percent\nprintln(Meter(level: 2.555))\n", 0, ["Meter(level: 2.56)"], []),
    ("an imported field delegate with a local storage delegate",
     "import lib\ntuple Small\n  stored Int16\n\nimpl Storage[Int, Int16] for Small\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
     "  static fn decode(r Int16) Int\n    cast[Int](r)\n\n"
     "tuple Gauge\n  level Int delegate as lib.Clamp by Small\nprintln(\"${Gauge(level: 150).level}\")\n", 0, ["100"], []),
    ("a storage delegate from a package that is not imported",
     "tuple Meter\n  level Double by nope.Percent\n", 2, [], ["is not a storage delegate"]),
    ("a name in an imported package that is not a storage delegate",
     "import lib\ntuple Meter\n  level Double by lib.Clamp\n", 2, [], ["is not a storage delegate"]),
]


EXTERNAL = [
    ("external state reads the resource on each read",
     'cell = Atom(0)\n\ntuple Counter\n\nimpl Storage[Int, Int16] for Counter\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n  static fn decode(r Int16) Int\n    cast[Int](r)\n  static fn load() Int16\n    cast[Int16](@cell)\n  static fn save(r Int16) Unit\n    store = fn(_ Int) Int\n      cast[Int](r)\n    swap(cell, store)\n    ()\n\ntuple Hits deriving show\n  n Int by Counter\n\n' + "h = Hits(n: 5)\nnine = fn(_ Int) Int\n  9\nswap(cell, nine)\nprintln(h.n)\n", 0, ["9"], []),
    ("a write to external state goes to its resource",
     'cell = Atom(0)\n\ntuple Counter\n\nimpl Storage[Int, Int16] for Counter\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n  static fn decode(r Int16) Int\n    cast[Int](r)\n  static fn load() Int16\n    cast[Int16](@cell)\n  static fn save(r Int16) Unit\n    store = fn(_ Int) Int\n      cast[Int](r)\n    swap(cell, store)\n    ()\n\ntuple Hits deriving show\n  n Int by Counter\n\n' + "h = Hits(n: 5)\nh.n = 7\nprintln(@cell)\nprintln(h)\n", 0, ["7", "Hits(n: 7)"], []),
    ("a pure function may not read external state",
     'cell = Atom(0)\n\ntuple Counter\n\nimpl Storage[Int, Int16] for Counter\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n  static fn decode(r Int16) Int\n    cast[Int](r)\n  static fn load() Int16\n    cast[Int16](@cell)\n  static fn save(r Int16) Unit\n    store = fn(_ Int) Int\n      cast[Int](r)\n    swap(cell, store)\n    ()\n\ntuple Hits deriving show\n  n Int by Counter\n\n' + "pure fn peek(h Hits) Int\n  h.n\nprintln(peek(Hits(n: 1)))\n", 2, [], ["uses a resource"]),
    ("external state needs load and save",
     "tuple Counter\n\nimpl Storage[Int, Int16] for Counter\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
     "  static fn decode(r Int16) Int\n    cast[Int](r)\n  static fn load() Int16\n    0\n\n"
     "tuple Hits\n  n Int by Counter\n", 2, [], ["needs `static fn load() R` and `static fn save"]),
    ("a field delegate with external state: the setter runs, then the value goes to the resource, and reads run the getter",
     "cell = Atom(0)\n\ntuple Clamp\n  value Int\n\nimpl FieldHandler[Int] for Clamp\n  fn get_value(self) Int\n    value\n"
     "  fn set_value(ref self, new_value Int) Unit\n    value = if new_value < 0 then 0 elif new_value > 100 then 100 else new_value\n\n"
     "tuple Counter\n\nimpl Storage[Int, Int16] for Counter\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
     "  static fn decode(r Int16) Int\n    cast[Int](r)\n  static fn load() Int16\n    cast[Int16](@cell)\n  static fn save(r Int16) Unit\n"
     "    store = fn(_ Int) Int\n      cast[Int](r)\n    swap(cell, store)\n    ()\n\n"
     "tuple Hits deriving show\n  n Int delegate as Clamp by Counter\n\n"
     "h = Hits(n: 150)\nprintln(@cell)\nprintln(h.n)\nh.n = -5\nprintln(@cell)\nprintln(h.n)\nprintln(h)\n",
     0, ["100", "0", "Hits(n: 0)"], []),
]

VALUE = [
    ("a value storage delegate's encode cannot use an atom",
     "cell = Atom(0)\n\ntuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n"
     "    bump = fn(_ Int) Int\n      1\n    swap(cell, bump)\n    if v then 1 else 0\n  fn decode(self, r Int16) Bool\n    r == 1\n\n"
     "tuple Settings deriving show\n  dark Bool by Cell[\"dark_mode\"]\n\nprintln(Settings(dark: true))\n",
     2, [], ["of a value storage delegate uses a resource"]),
    ("a value storage delegate's decode cannot reach an atom through a helper",
     "cell = Atom(0)\n\nfn peek() Int\n  @cell\n\ntuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n"
     "    if v then 1 else 0\n  fn decode(self, r Int16) Bool\n    peek() == 0 and r == 1\n\n"
     "tuple Settings deriving show\n  dark Bool by Cell[\"dark_mode\"]\n\nprintln(Settings(dark: true))\n",
     2, [], ["of a value storage delegate uses a resource"]),
    ("each stateful field gets its own instance, built from its literal",
     "tuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n    if v then 1 else 0\n"
     "  fn decode(self, r Int16) Bool\n    if self.key == \"dark_mode\" then r == 1 else r == 2\n\n"
     "tuple Settings deriving show\n  dark Bool by Cell[\"dark_mode\"]\n  mode Bool by Cell[\"mode\"]\n\n"
     "println(Settings(dark: true, mode: true))\n", 0, ["Settings(dark: true, mode: false)"], []),
    ("a stateful storage delegate round trips a value",
     "tuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n    if v then 1 else 0\n"
     "  fn decode(self, r Int16) Bool\n    r == 1\n\ntuple Settings deriving show\n  dark Bool by Cell[\"dark_mode\"]\n\n"
     "println(Settings(dark: true))\n", 0, ["Settings(dark: true)"], []),
    ("a stateful storage delegate takes string literals",
     "tuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n    if v then 1 else 0\n"
     "  fn decode(self, r Int16) Bool\n    r == 1\n\ntuple Settings\n  dark Bool by Cell[5]\n", 2, [], ["takes string literals"]),
    ("a stateful storage delegate takes one type argument for each type parameter",
     "tuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n    if v then 1 else 0\n"
     "  fn decode(self, r Int16) Bool\n    r == 1\n\ntuple Settings\n  dark Bool by Cell[\"a\", \"b\"]\n", 2, [], ["type argument(s)"]),
    ("a stateful storage delegate's fields must be its type parameters",
     "tuple Cell[K]\n  key Int\n\nimpl Storage[Bool, Int16] for Cell[K]\n  fn encode(self, v Bool) Int16\n    if v then 1 else 0\n"
     "  fn decode(self, r Int16) Bool\n    r == 1\n\ntuple Settings\n  dark Bool by Cell[\"a\"]\n", 2, [], ["must be its type parameters"]),
    ("a stateful storage delegate's members take self, not static",
     "tuple Cell[K]\n  key K\n\nimpl Storage[Bool, Int16] for Cell[K]\n  static fn encode(v Bool) Int16\n    1\n"
     "  static fn decode(r Int16) Bool\n    r == 1\n\ntuple Settings\n  dark Bool by Cell[\"a\"]\n", 2, [], ["not static"]),
]

LAYOUT = """
import sys
sys.path.insert(0, %r)
from moxie.parser import parse_program
from moxie.check import check_program
from moxie.layout import layout, type_decls
from moxie.ast import TName
prog = parse_program(%r, "t.mx")
check_program(prog, set())
print(layout(TName(["Meter"], []), type_decls(prog)))
"""


def layout_case():
    src = PCT + "tuple Meter\n  level Double by Percent\n  extra Int8\n"
    r = subprocess.run([sys.executable, "-I", "-c", LAYOUT % (ROOT, src)], capture_output=True, text=True, timeout=120)
    label = "a storage field is sized by its stored type"
    ok = r.returncode == 0 and r.stdout.strip() == "(4, 2)"
    print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  {r.stdout!r} {r.stderr[-300:]!r}"))
    if not ok:
        fails.append(label)


CASES.append(("a storage field hashes, and a set or dict finds an equal value by it",
    "tuple Small\n  stored Int16\n\nimpl Storage[Int, Int16] for Small\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
    "  static fn decode(r Int16) Int\n    cast[Int](r)\n\ntuple Gauge deriving show, eq, hash\n  level Int by Small\n\n"
    "a = Gauge(level: 7)\nb = Gauge(level: 7)\nprintln(hash(a) == hash(b))\ns = Set[Gauge]() + a\nprintln(len(s))\n"
    "println(s.contains(b))\nd = Dict[Gauge, String]() + (a, \"x\")\nprintln(d(b))\n", 0, ["true", "1", "Ok(\"x\")"], []))
CASES.append(("a stored value that does not fit its stored type aborts, naming the value",
    "tuple Small\n  stored Int16\n\nimpl Storage[Int, Int16] for Small\n  static fn encode(v Int) Int16\n    cast[Int16](v)\n"
    "  static fn decode(r Int16) Int\n    cast[Int](r)\n\ntuple Gauge\n  level Int by Small\n\n"
    "g = Gauge(level: 40000)\nprintln(g.level)\n", 1, [], ["40000 does not fit Int16"]))

for name, src, rc_want, outs, errs in CASES:
    for flags in ((), ("--gc",)):
        label = name + (" (gc)" if flags else "")
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[-400:]!r}"))
        if not ok:
            fails.append(label)
for name, src, rc_want, outs, errs in EXTERNAL:
    for flags in ((), ("--gc",)):
        label = name + (" (gc)" if flags else "")
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[-400:]!r}"))
        if not ok:
            fails.append(label)
for name, src, rc_want, outs, errs in VALUE:
    for flags in ((), ("--gc",)):
        label = name + (" (gc)" if flags else "")
        rc, out = run(src, *flags)
        ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
        print(("ok    " if ok else "FAIL  ") + label + ("" if ok else f"  (rc {rc}) {out[-400:]!r}"))
        if not ok:
            fails.append(label)
for name, src, rc_want, outs, errs in IMPORTED_EXT:
    rc, out = run_with_lib(src, EXT_LIB)
    ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[-400:]!r}"))
    if not ok:
        fails.append(name)
for name, src, rc_want, outs, errs in IMPORTED:
    rc, out = run_with_lib(src)
    ok = rc == rc_want and all(o in out for o in outs) and all(e in out for e in errs)
    print(("ok    " if ok else "FAIL  ") + name + ("" if ok else f"  (rc {rc}) {out[-400:]!r}"))
    if not ok:
        fails.append(name)
layout_case()
print(f"{len(fails)} failed" if fails else "all storage checks passed")
sys.exit(1 if fails else 0)
