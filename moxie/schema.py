"""moxie schema: write tuple declarations from a sample JSON or CSV file.

    moxie schema SAMPLE [-o FILE] [--name NAME] [--allow-one-record] [--check]

The generated file is ordinary moxie source, reviewed and committed like any other. The compiler never reads
the sample. `--check` regenerates the declarations in memory and fails when the file on disk differs, so a
build or test can notice a sample that has changed.

Inference (see SCHEMA-GENERATOR.md):
  - an integer is Int, a number with a fraction is Float, true/false is Bool, text is String, an array is List[T]
  - a field that is Int in one record and Float in another is Float; any other mix is an error naming the field
  - a field that is null in some records is Option[T]; a field that is only null is an error
  - a field missing from some records is Option[T]
  - an empty array takes its element type from the other records; if none has one, it is an error
  - a nested object becomes a tuple named from its key (PascalCase)
  - a sample with fewer than two records is refused unless --allow-one-record is given
"""
import csv
import io
import json
import os
import re
import sys

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
INT_RE = re.compile(r"^-?\d+$")
FLOAT_RE = re.compile(r"^-?\d+\.\d+([eE][-+]?\d+)?$|^-?\d+[eE][-+]?\d+$")


class SchemaError(Exception):
    pass


# Type trees: "Int" | "Float" | "Bool" | "String" | "null" | ("List", t_or_None) | ("Opt", t) | ("Obj", {key: t})
# A None element type means "no value seen yet" (an empty list).

def kind_name(t):
    if isinstance(t, str):
        return {"null": "null"}.get(t, t)
    if t[0] == "List":
        return "a list"
    if t[0] == "Opt":
        return kind_name(t[1])
    return "an object"


def unify(a, b, path):
    if a is None:
        return b
    if b is None:
        return a
    if a == b:
        return a
    if isinstance(a, str) and isinstance(b, str):
        if {a, b} == {"Int", "Float"}:
            return "Float"
        if a == "null":
            return ("Opt", b)
        if b == "null":
            return ("Opt", a)
    if isinstance(a, tuple) and a[0] == "Opt":
        inner = a[1] if b == "null" else unify(a[1], b, path)
        return ("Opt", inner)
    if isinstance(b, tuple) and b[0] == "Opt":
        return unify(b, a, path)
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == "List":
        return ("List", unify(a[1], b[1], path + "[]"))
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == b[0] == "Obj":
        fields = {}
        for k in list(a[1]) + [k for k in b[1] if k not in a[1]]:
            if k in a[1] and k in b[1]:
                fields[k] = unify(a[1][k], b[1][k], path + "." + k if path else k)
            else:
                t = a[1].get(k, b[1].get(k))
                fields[k] = t if isinstance(t, tuple) and t[0] == "Opt" else ("Opt", t)
        return ("Obj", fields)
    raise SchemaError(f"field `{path or 'top level'}` has values of different kinds ({kind_name(a)} and {kind_name(b)}); "
                      f"make them one kind, or write the type by hand")


def infer_value(v, path):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "Bool"
    if isinstance(v, int):
        return "Int"
    if isinstance(v, float):
        return "Float"
    if isinstance(v, str):
        return "String"
    if isinstance(v, list):
        elem = None
        for i, x in enumerate(v):
            elem = unify(elem, infer_value(x, path + "[]"), path + "[]")
        return ("List", elem)
    if isinstance(v, dict):
        fields = {}
        for k, x in v.items():
            if not NAME_RE.match(k):
                raise SchemaError(f"key `{k}` at `{path or 'top level'}` is not a moxie field name (lower_snake_case)")
            fields[k] = infer_value(x, path + "." + k if path else k)
        return ("Obj", fields)
    raise SchemaError(f"unsupported JSON value at `{path}`")


def records_from_json(text, allow_one):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SchemaError(f"not valid JSON: {e}")
    if isinstance(data, dict):
        records = [data]
        if not allow_one:
            raise SchemaError("the sample has one record; one record cannot show which fields are optional. "
                              "Add more records, or pass --allow-one-record")
    elif isinstance(data, list):
        if not data or not all(isinstance(x, dict) for x in data):
            raise SchemaError("expected an object or a non-empty array of objects")
        records = data
        if len(records) < 2 and not allow_one:
            raise SchemaError("the sample has one record; one record cannot show which fields are optional. "
                              "Add more records, or pass --allow-one-record")
    else:
        raise SchemaError("expected an object or an array of objects at the top level")
    t = None
    for r in records:
        t = unify(t, infer_value(r, ""), "")
    return t


def cell_type(s):
    if s == "":
        return "null"
    if s in ("true", "false"):
        return "Bool"
    if INT_RE.match(s):
        return "Int"
    if FLOAT_RE.match(s):
        return "Float"
    return "String"


def records_from_csv(text, allow_one):
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise SchemaError("the CSV file is empty")
    header = rows[0]
    if len(set(header)) != len(header):
        raise SchemaError("the CSV header has a repeated column name")
    for h in header:
        if not NAME_RE.match(h):
            raise SchemaError(f"column `{h}` is not a moxie field name (lower_snake_case)")
    body = rows[1:]
    if not body:
        raise SchemaError("the CSV file has a header and no rows; a row is needed to infer types")
    if len(body) < 2 and not allow_one:
        raise SchemaError("the sample has one row; one row cannot show which fields are optional. "
                          "Add more rows, or pass --allow-one-record")
    fields = {}
    for i, h in enumerate(header):
        t = None
        for r in body:
            if len(r) != len(header):
                raise SchemaError(f"row {r} has {len(r)} cells; the header has {len(header)}")
            t = unify(t, cell_type(r[i]), h)
        fields[h] = t
    return ("Obj", fields)


def pascal(key):
    parts = [p for p in re.split(r"_+", key) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "Record"


def render_type(t, name_hint, decls, used):
    """Return the moxie spelling of t, adding any nested tuple declarations to decls (in dependency order)."""
    if isinstance(t, str):
        if t == "null":
            raise SchemaError(f"field `{name_hint}` is only null in the sample; give it a value in some record")
        return t
    if t[0] == "List":
        if t[1] is None:
            raise SchemaError(f"field `{name_hint}` is an empty list in every record, so its element type is unknown; "
                              "add a record with items")
        return f"List[{render_type(t[1], name_hint, decls, used)}]"
    if t[0] == "Opt":
        return f"Option[{render_type(t[1], name_hint, decls, used)}]"
    fields = t[1]
    name = pascal(name_hint.split(".")[-1])
    if name in used:
        name = pascal(name_hint.replace(".", "_"))
    if name in used:
        raise SchemaError(f"two nested objects would both be named `{name}`; rename one key in the sample")
    used.add(name)
    lines = []
    for k, ft in fields.items():
        lines.append(f"  {k} {render_type(ft, name_hint + '.' + k, decls, used)}")
    decls.append(f"tuple {name} deriving dyn, show\n" + "\n".join(lines))
    return name


def declarations(tree, root_name, sample_name):
    if tree[0] != "Obj":
        raise SchemaError("the sample is not a record")
    decls, used = [], set()
    if root_name in used:
        raise SchemaError(f"the root name `{root_name}` is used twice")
    used.add(root_name)
    lines = []
    for k, ft in tree[1].items():
        lines.append(f"  {k} {render_type(ft, k, decls, used)}")
    decls.append(f"tuple {root_name} deriving dyn, show\n" + "\n".join(lines))
    header = f"// Generated by `moxie schema {sample_name}`. Do not edit by hand: change the sample and run the command again.\n"
    return header + "\n\n".join(decls) + "\n"


def generate(path, allow_one, root_name=None):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if path.lower().endswith(".csv"):
        tree = records_from_csv(text, allow_one)
    else:
        tree = records_from_json(text, allow_one)
    if root_name is None:
        stem = os.path.splitext(os.path.basename(path))[0]
        root_name = pascal(stem)
    return declarations(tree, root_name, os.path.basename(path))


USAGE = ("usage: moxie schema SAMPLE [-o FILE] [--name NAME] [--allow-one-record] [--check]\n"
         "       moxie schema --sql --check --db FILE [--schema FILE]\n")


def sql_differences(schema, conn):
    """Each way the database behind `conn` differs from the parsed schema (see sqlcheck.parse_schema_text)."""
    from .sqlcheck import TYPE_MAP
    problems = []
    existing = {r[0] for r in conn.execute("select name from sqlite_master where type = 'table'")}
    for table, cols in schema.items():
        if table not in existing:
            problems.append(f"table `{table}` is in the schema but not in the database")
            continue
        db_cols = {}
        for _cid, name, decl, notnull, _dflt, pk in conn.execute(f"pragma table_info({table})"):
            word = (decl or "").split("(")[0].strip().split(" ")[0].upper() if decl else ""
            db_cols[name] = (word, bool(notnull) or bool(pk))
        for name, col in cols.items():
            if name not in db_cols:
                problems.append(f"column `{table}.{name}` is in the schema but not in the database")
                continue
            word, not_null = db_cols[name]
            if word not in TYPE_MAP:
                problems.append(f"column `{table}.{name}` has the database type `{word or 'none'}`, which moxie does not map")
            elif TYPE_MAP[word] != col.type:
                problems.append(f"column `{table}.{name}` is {col.type} in the schema but {TYPE_MAP[word]} in the database")
            elif col.nullable == not_null:
                problems.append(f"column `{table}.{name}` is {'nullable' if col.nullable else 'NOT NULL'} in the schema "
                                f"but {'NOT NULL' if not_null else 'nullable'} in the database")
        for name in db_cols:
            if name not in cols:
                problems.append(f"column `{table}.{name}` is in the database but not in the schema")
    return problems


def sql_check(schema_path, db_path, out, err):
    import sqlite3
    from .sqlcheck import parse_schema_text
    try:
        with open(schema_path, encoding="utf-8") as fh:
            schema = parse_schema_text(fh.read())
    except OSError as e:
        err.write(f"moxie schema: cannot read {schema_path}: {e.strerror or e}\n")
        return 1
    except ValueError as e:
        err.write(f"moxie schema: {schema_path}: {e}\n")
        return 1
    if not os.path.exists(db_path):
        err.write(f"moxie schema: {db_path} does not exist\n")
        return 1
    from .sqlrt import floor_problem
    floor = floor_problem(sqlite3.sqlite_version_info)
    if floor:
        err.write(f"moxie schema: {floor}\n")
        return 1
    conn = sqlite3.connect(db_path)
    try:
        problems = sql_differences(schema, conn)
    finally:
        conn.close()
    if problems:
        for p in problems:
            err.write(f"moxie schema: {p}\n")
        err.write(f"moxie schema: {db_path} does not match {schema_path}\n")
        return 1
    out.write(f"{db_path} matches {schema_path}\n")
    return 0


def main(argv, out=None, err=None):
    out = out or sys.stdout
    err = err or sys.stderr
    sample = target = name = None
    allow_one = check = sql = False
    db = None
    schema_path = "schema.sql"
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "-o":
            target = argv[i + 1]; i += 1
        elif a == "--name":
            name = argv[i + 1]; i += 1
        elif a == "--db":
            db = argv[i + 1]; i += 1
        elif a == "--schema":
            schema_path = argv[i + 1]; i += 1
        elif a == "--sql":
            sql = True
        elif a == "--allow-one-record":
            allow_one = True
        elif a == "--check":
            check = True
        elif a.startswith("-"):
            err.write(USAGE)
            return 2
        else:
            sample = a
        i += 1
    if sql:
        if not check or not db or sample:
            err.write("moxie schema: the SQL form is `moxie schema --sql --check --db FILE [--schema FILE]`\n")
            return 2
        return sql_check(schema_path, db, out, err)
    if not sample:
        err.write(USAGE)
        return 2
    if check and not target:
        err.write("moxie schema: --check needs -o FILE, the file to compare with\n")
        return 2
    try:
        text = generate(sample, allow_one, name)
    except SchemaError as e:
        err.write(f"moxie schema: {e}\n")
        return 1
    except OSError as e:
        err.write(f"moxie schema: {e}\n")
        return 1
    if check:
        try:
            with open(target, encoding="utf-8") as fh:
                current = fh.read()
        except OSError:
            err.write(f"moxie schema: {target} does not exist; run moxie schema {sample} -o {target}\n")
            return 1
        if current != text:
            err.write(f"moxie schema: {target} is out of date with {sample}; run moxie schema {sample} -o {target}\n")
            return 1
        out.write(f"{target} is up to date\n")
        return 0
    if target:
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        out.write(text)
    return 0
