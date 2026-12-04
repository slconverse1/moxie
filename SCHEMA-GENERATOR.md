# Schema generation for moxie: a design note

Written 2026-12-04. Question: should moxie derive tuple types from external data, as F# type providers do, and if so, in what form?

Nothing here changes syntax or the Spec. The example syntax is a sketch.

## Where moxie stands

- **SQL schema checking (partial).** The compiler reads the schema named in `[database]` and checks that every table and column a query names exists, suggesting a near miss. Column types and row types are not yet checked (Spec, Tooling section).
- **`deriving dyn` (built).** A tuple declaration generates `to_dyn` and `from_dyn` from its field types. This runs from the type to the data, not from data to the type.
- **`moxie bindgen` (built).** Foreign C declarations become moxie declarations at build time, written as source the programmer reads.
- **JSON and CSV.** Nothing. A program that reads a JSON or CSV file writes its record types by hand, and nothing checks them against the file.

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

A header row gives the field names. Each column's type is inferred from its values by the same rules. A column with no values is an error. The generator needs a CSV parser that handles quoted fields and embedded commas. Moxie's standard library has none today (the Spec does not mention CSV), so step 3 would add one, and the generator and the reader would share it.

## SQL

The schema checker already reads the `[database]` schema. Its open item, column types, is the same inference problem in reverse: the declared column types should give the row type of a query. This note recommends finishing that item before adding a generator for SQL, since it needs no new command.

## Non-goals

- No compile-time network access. A sample is a file on disk, named on the command line.
- No erased types and no IDE plug-in.
- No effects. A generated tuple is data, so it does not touch the purity rules.

## Open questions

- **Drift.** A sample can change after the types are generated. A `moxie schema --check` mode that regenerates in memory and fails on any difference would let a build or test notice. Is that worth a command, or should it be a test the author writes?
- **Lying samples.** A sample with only one record can miss an optional field. The generator reports this as a warning and cannot know the real shape. Should it refuse single-record samples by default?
- **Optional keys.** Keys missing from some records could become `Option` fields or defaults. Defaults would change the constructor, so this needs a choice.
- **Large samples.** Inference should read the whole file, or a stated prefix. A prefix is faster and can miss fields, so the default should be the whole file.

## Suggested order

1. Finish column types in the SQL schema checker.
2. `moxie schema` for JSON, with inference, the one-field rule, and nulls, in the reference interpreter.
3. CSV, with a parser added to the standard library and shared by the generator and the reader.
4. Decide on drift checking from what step 2 shows about how often samples change.

Steps 2 to 4 are each small enough to review on their own. Step 1 is the largest, since it touches the type of every query.
