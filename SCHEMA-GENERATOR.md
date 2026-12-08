# Schema generation for moxie: a design note

Written 2026-12-04. Question: should moxie derive tuple types from external data, as F# type providers do, and if so, in what form?

Nothing here changes syntax or the Spec. The example syntax is a sketch.

## Where moxie stands

- **SQL schema checking.** The compiler reads the schema named in `[database]`, checks that every table and column a query names exists (suggesting a near miss), and types each column and each `sql` block's row (Spec, Tooling section).
- **`deriving dyn` (built).** A tuple declaration generates `to_dyn` and `from_dyn` from its field types. This runs from the type to the data, not from data to the type.
- **`moxie bindgen` (built).** Foreign C declarations become moxie declarations at build time, written as source the programmer reads.
- **JSON and CSV.** Nothing, until `moxie schema` (see Status). Before it, a program that read a JSON or CSV file wrote its record types by hand, and nothing checked them against the file.

So the closest gap is data files. SQL already has the schema-checking half; the rest is about types that come from a sample.

## The idea

A generator, run by hand, reads a sample file and writes a `.mxi` file of tuple declarations. The generated file is ordinary source, reviewed and committed like any other. The compiler never reads the sample.

```
// $ moxie schema users.json > users_types.mxi
[{"name": "Ada", "age": 36, "admin": true, "tags": ["math"], "email": null}]
```

```
tuple User deriving dyn
  name String
  age Int
  admin Bool
  tags List[String]
  email Option[String]
```

## Why generative, not erased

F# has two kinds of provider. An **erased** provider makes types exist only inside the compiler, so an IDE sees them and the runtime does not. A **generative** provider writes real types into the output.

Moxie should take the generative form. It matches `moxie bindgen`, it keeps "what you read is what runs" (the Spec's linking rule), and it needs no compiler hook into external files. An erased provider would make the compiler depend on the sample at every build, which is the coupling the design avoids. The cost is that a sample change needs a regeneration step, and that step is a visible diff, which is the point.

## Rules

- **Inference from values.** An integer literal gives `Int`, a number with a fraction gives `Float`, `true` or `false` gives `Bool`, text gives `String`, and an array gives `List[T]`.
- **One field, several samples.** If a field holds `Int` in one record and `Float` in another, the field is `Float`. Any other mix is an error that names the field and the two values, so the author chooses the type.
- **Null.** A field that is `null` in any sample is `Option[T]`, where `T` comes from its other values. A field that is only `null` is an error.
- **Empty arrays.** An empty array has no element type, so the generator reports it and asks for more samples. It never guesses `List[String]`.
- **Nested objects.** Each nested object becomes a tuple named from its field, in `PascalCase`, unless the author renames it in the output.
- **Names.** Keys are kept as field names. A key that is not a valid moxie name is an error with the key shown, so no silent renaming.
- **Dyn.** Generated tuples derive `dyn` by default, so the decoding side is checked against the declared shape.

## CSV

A header row gives the field names, and each column's type is inferred from its cells by the same rules: an empty cell is null, `true` or `false` is `Bool`, an integer is `Int`, a decimal is `Float`, anything else is `String`. Quoted cells and embedded commas are handled by Python's `csv` module, which the generator runs in, so moxie's standard library needs no CSV parser for this. A column with only empty cells is an error. A CSV file with no data rows is refused, as is a file with one data row unless `--allow-one-record` is given.

## SQL

Out of scope. The schema checker's column-type gap would need work on every query's type, and there is no current use for it, so this note does not plan it.

## Non-goals

- No compile-time network access. A sample is a file on disk, named on the command line.
- No erased types and no IDE plug-in.
- No effects. A generated tuple is data, so it does not touch the purity rules.

## Decisions

- **One record is refused by default.** A sample with fewer than two records cannot show which fields are optional. `--allow-one-record` overrides this.
- **Drift is checked by `moxie schema --check`.** It regenerates the declarations in memory and fails when the file on disk differs, so a build or test can catch a changed sample. It works like `moxie bindgen --check`.
- **Optional fields read as `None` when the key is missing.** `deriving dyn` now supports `Option[T]` fields: `None` is written as `null`, and a missing key or a `null` reads back as `None`. Before this, `deriving dyn` refused `Option` fields.
- **Generated tuples derive `dyn` and `show`,** so the output can be printed and decoded without more code.

## Still open

- **Large samples.** Inference reads the whole file. A prefix would be faster but can miss fields, so the whole file stays the default.
- **Single-record samples with `--allow-one-record`.** The generator cannot tell which fields are optional, so the author has to check the output by hand.

## Status

Built in this session: `moxie schema` for JSON and CSV, the refusal rules, `--check`, and `Option` support in `deriving dyn`. Tests are in `tests/run_schema.py`.

## Plan: SQL and CSV

Goal: a moxie program that reads a database or a CSV file gets types from the source, and the compiler checks the code that reads them. SQL column and row types are one feature in two steps, and CSV is the same idea with a sample file.

### Where the code is today

- `moxie/sqlcheck.py` reads the schema by regex (`load_schema`). It keeps each column's declared type as text but no checker uses it. `check_sql_text` checks table and column names, the accepted SQL subset, and parameters.
- `moxie/check_fields.py` gives every `sql(...)` block no type (`e_SqlE` returns `(None, None)`), so code that reads a query's rows is never checked.
- `moxie/sqlrt.py` runs the query and returns a stream of rows (`SqlIter`). Nothing compares those rows with a declared shape.
- `moxie schema` (JSON and CSV) is built and committed.

### Steps

1. **Typed schema (SQL column types). Built and committed:** `moxie/sqlcheck.py` parses `CREATE TABLE` into `Column(type, nullable)`, tests in `tests/run_sql_schema.py`. Parse `CREATE TABLE` into `{table: {column: (type, nullable)}}`. Map the SQLite types: `INTEGER` to `Int`, `REAL` to `Float`, `TEXT` to `String`, `BOOLEAN` to `Bool`. A column is `Option` unless it is `NOT NULL` or the primary key. An unknown type is an error that names the column. Replace the regex parse with a tokenizer, since the regex breaks on nested parentheses.
2. **Expression types in the checker. Built and committed:** `moxie/sqltypes.py` types a statement from the typed schema. A `?` compared with a column must have a compatible type, `LIKE` needs text, `SUM` needs a number, and two result columns can't share a name. The result shape is kept on the node as `row_shape` for step 3. Tests in `tests/run_sql_types.py`. Give each `sql` block a type. The select list resolves to columns: a column reference takes the column's type, an alias renames it, `COUNT(*)` is `Int`, `SUM`, `MIN`, and `MAX` take their argument's type, and `*` expands the tables in `FROM` and `JOIN` in order. Qualified names (`t.col`) resolve through aliases. A `WHERE` comparison between a column and a parameter must have matching types, so a `String` column compared with an `Int` is an error at the `$name` site.
3. **Row types. Built and committed (inferred, as decided):** a SELECT in a `sql` block has type `Result[Stream[(name T, ...)], Error]`, with the row an anonymous labelled tuple built from its select list, nullable columns as `Option`. The checker reads the schema through `check_program(sql_schema=...)`. At run time `sqlrt` builds each row with those types: `Option` values for nullable columns, and `Bool` from 0 and 1. Tests in `tests/run_sql_rows.py`.
4. **Runtime. Built and committed:** `sqlrt` checks each row against the checked shape. A query whose column count differs from the checked row aborts and says to run `moxie schema --sql --check`. A value that no longer fits its column's type (an `Int` column holding text, for example) aborts and names the column. Tests in `tests/run_sql_rows.py`.
5. **Drift check for SQL. Built and committed:** `moxie schema --sql --check --db FILE [--schema FILE]` compares the database's tables and columns (`PRAGMA table_info`) with the schema file and exits 1 on a missing table or column on either side, a type or nullability difference, or an extra column. There are no declared row tuples to compare, because rows are inferred. Tests in `tests/run_schema_sql.py`.
6. **CSV.** Built as `moxie schema FILE.csv`. The lesson (`30a-schemas-from-samples`) and the Spec's tooling entry for `moxie schema` are written.
7. **Spec and tests.** Make spec section (Schema checking, line 950) match what the reference interpreter does; line 1111 says column and row types are not checked yet, and that line changes when step 2 lands. Add `tests/run_sql_types.py` covering each mapping, nullability, `*` expansion, a type mismatch in `WHERE`, and a row tuple that does not match.
8. **Lessons. Built and committed:** `35a-typed-rows` (after the SQL lesson) and `30a-schemas-from-samples` (after the JSON lesson), both in `lessons/_toc.txt`, with spec and link entries. One lesson on typed database rows, placed after the SQL lesson, and one on files (JSON and CSV schema generation), placed after the JSON lesson.

### Decisions

- **Block syntax:** `sql[RowType](conn):` names the row type, using the bracket form already used for explicit type arguments. Agreed.
- **Booleans:** `BOOLEAN` maps to `Bool`, stored as 0 and 1. A value other than 0 or 1 in a `Bool` column is a run-time error naming the column. Agreed.
- **`*`:** allowed in checked queries. With a declared row type, `SELECT *` must match the tuple's fields in order, so adding a column is a compile error. Agreed.
- **Row type:** inferred. Each `sql` block's rows are anonymous tuples built from the select list, as proposed in `ANONYMOUS-ROWS.md`. The Spec already has anonymous tuples and structural aliases, so no new type kind is needed. Declared tuples are used only when a row needs `deriving`, methods, or defaults, through the existing conversion. Agreed.

### Order and rough size

Steps 1 to 6 and 8 are committed (releases 1.0.0028 to 1.0.0030). Remaining: step 7 (spec and tests), where the spec already matches the code (spec and schema types), then step 2 (expression types), then steps 3 and 4 (row types), then 5 (drift) and 8 (lessons). Steps 2 to 4 carry most of the risk; steps 1, 5, and 6 are small.
