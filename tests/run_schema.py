"""Tests for `moxie schema`: inference, refusals, --check, and that the generated declarations compile and decode."""
import io
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from moxie.schema import generate, SchemaError, main  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


def write(d, name, text):
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def gen(path, allow_one=False):
    return generate(path, allow_one)


def refused(path, needle, allow_one=False):
    try:
        gen(path, allow_one)
    except SchemaError as e:
        return needle in str(e), str(e)
    return False, "no error"


with tempfile.TemporaryDirectory() as d:
    users = write(d, "users.json", '[{"name": "Ada", "age": 36, "tags": ["math"], "email": "a@x"},'
                                   ' {"name": "Bo", "age": 1.5, "tags": [], "email": null, "addr": {"city": "Rome"}}]')
    out = gen(users)
    check("Int and Float in one field give Float", "  age Float" in out, out)
    check("null in one record gives Option", "  email Option[String]" in out, out)
    check("missing key gives Option", "  addr Option[Addr]" in out, out)
    check("nested object becomes its own tuple", "tuple Addr deriving dyn, show" in out, out)
    check("empty list takes its element type from another record", "  tags List[String]" in out, out)
    check("root tuple named from file stem", "tuple Users deriving dyn, show" in out, out)

    one = write(d, "one.json", '{"name": "Ada"}')
    ok, msg = refused(one, "one record")
    check("one record is refused by default", ok, msg)
    check("one record is allowed with --allow-one-record", "tuple One" in gen(one, True))

    mix = write(d, "mix.json", '[{"id": 1}, {"id": "x"}]')
    ok, msg = refused(mix, "field `id` has values of different kinds")
    check("a mixed field is an error that names the field", ok, msg)

    nested_mix = write(d, "nested.json", '[{"a": {"n": 1}}, {"a": {"n": "x"}}]')
    ok, msg = refused(nested_mix, "field `a.n`")
    check("a mixed nested field is named by its path", ok, msg)

    only_null = write(d, "null.json", '[{"x": null}, {"x": null}]')
    ok, msg = refused(only_null, "only null")
    check("a field that is only null is an error", ok, msg)

    empty = write(d, "empty.json", '[{"x": []}, {"x": []}]')
    ok, msg = refused(empty, "element type is unknown")
    check("a list that is empty everywhere is an error", ok, msg)

    bad_key = write(d, "keys.json", '[{"Name": 1}, {"Name": 2}]')
    ok, msg = refused(bad_key, "not a moxie field name")
    check("a key that is not a moxie name is refused", ok, msg)

    people = write(d, "people.csv", 'name,age,admin,email\nAda,36,true,a@x\n"Smith, Jane",1.5,false,\n')
    out = gen(people)
    check("CSV columns are inferred with a quoted comma", "tuple People deriving dyn, show" in out, out)
    check("CSV empty cell gives Option", "  email Option[String]" in out, out)
    check("CSV true/false gives Bool", "  admin Bool" in out, out)

    header_only = write(d, "h.csv", "name,age\n")
    ok, msg = refused(header_only, "no rows")
    check("a CSV with no rows is refused", ok, msg)

    target = os.path.join(d, "types.mxi")
    buf, err = io.StringIO(), io.StringIO()
    main([users, "-o", target], out=buf, err=err)
    check("writing with -o creates the file", os.path.exists(target))
    buf, err = io.StringIO(), io.StringIO()
    code = main([users, "-o", target, "--check"], out=buf, err=err)
    check("--check passes on an up-to-date file", code == 0, err.getvalue())
    ints = write(d, "ints.json", '[{"age": 36}, {"age": 40}]')
    t2 = os.path.join(d, "ints.mxi")
    main([ints, "-o", t2], out=io.StringIO(), err=io.StringIO())
    write(d, "ints.json", '[{"age": 36}, {"age": 40.5}]')
    buf, err = io.StringIO(), io.StringIO()
    code = main([ints, "-o", t2, "--check"], out=buf, err=err)
    check("--check fails once the sample changes a type", code == 1 and "out of date" in err.getvalue(), err.getvalue())

    # the generated declarations compile and decode the sample's data
    write(d, "users.json", '[{"name": "Ada", "age": 36, "tags": ["math"], "email": "a@x"},'
                           ' {"name": "Bo", "age": 1.5, "tags": [], "email": null, "addr": {"city": "Rome"}}]')
    main([users, "-o", target], out=io.StringIO(), err=io.StringIO())
    prog = os.path.join(d, "main.mxi")
    with open(target, encoding="utf-8") as fh:
        decls = fh.read()
    with open(prog, "w", encoding="utf-8") as fh:
        fh.write("import json\n" + decls +
                 '\ndynamic fn load(text String) Result[Users, Error]\n  Users.from_dyn(json.parse(text)?)\n'
                 'println(load("{\\"name\\": \\"Al\\", \\"age\\": 3, \\"tags\\": [], \\"addr\\": {\\"city\\": \\"Oslo\\"}}"))\n'
                 'println(load("{\\"name\\": \\"Al\\", \\"age\\": 3, \\"tags\\": [], \\"email\\": null}"))\n')
    r = subprocess.run([sys.executable, "-m", "moxie", "run", prog], cwd=ROOT, capture_output=True, text=True,
                       timeout=180)
    lines = r.stdout.strip().splitlines()
    check("generated declarations compile and decode a missing and a null Option field",
          r.returncode == 0 and len(lines) == 2 and all(l.startswith("Ok(Users(") for l in lines),
          r.stdout + r.stderr)

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
