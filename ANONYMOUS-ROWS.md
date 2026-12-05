# Proposal: inferred row types for `sql` blocks

Status: adopted in part. The row-type rule and the alias note are in the Spec (Schema checking, Row types, and section 7). Open: a row that does not match an alias is a run-time error, not the compile-time error this proposal intended. Written 2026-12-04.

## Correction to the earlier plan

The plan in `SCHEMA-GENERATOR.md` said inferred rows need an anonymous tuple type that the Spec does not yet have. That was wrong. The Spec already has:

- **Anonymous tuples.** `(age: 30, city: "NYC")` is a value with named fields, and `(10, 20)` is one with positional fields. Lookup is `t.name` or `t(0)`.
- **Structural aliases.** `type Vector3 = (x Double, y Double, z Double)` names a shape, and everything with that shape is the same type. An alias has no defaults, no `deriving`, and no `impl` blocks.
- **Conversion to a declared tuple.** An anonymous tuple converts to a matching declared tuple and back. Two declared tuples never convert directly.

So inferred row types need no new kind of type. They need only a rule that gives a `sql` block a shape, and the rest of the language already handles it.

## What the proposal adds

1. **A `sql` block with a `SELECT` has a stream type.** Its element type is the anonymous tuple whose fields are the select list. A column reference keeps its name, `AS` renames it, and `COUNT(*)` is named `count` unless aliased. Nullable columns are `Option` fields.
2. **Types come from the schema.** The checker takes each column's type from the typed schema (plan step 1), so the row's shape is known at compile time.
3. **A row can be named by an alias.** `type Person = (name String, age Int)` gives the shape a name, and a function written against it accepts any row of that shape.
4. **A declared tuple is a choice, not a requirement.** When a row needs methods, `deriving`, or defaults, convert it to a declared tuple with the conversion the Spec already has.

Sketch, with the syntax to be checked against the Spec:

```moxie
rows = sql(conn):
  SELECT name, age FROM people WHERE admin = $admin
for row in rows
  println(row.name)
```

Here `row` has the type `(name String, age Int)`.

## Limits

- **Exact matching.** An alias matches only a shape with the same fields. A function that takes `(name String)` will not accept a row `(name, age)`. Width subtyping (accepting extra fields) would make the type system more complex, and the Spec's rule that a shape is one type would weaken. This proposal does not add it. Use a narrower `SELECT` instead.
- **No `dyn` on rows.** An alias can't derive `dyn`. Rows don't need it, because the database returns typed values and `sqlrt` builds the tuple directly. `dyn` is still needed for JSON, where the data arrives untyped.
- **Errors show the shape.** A type error names the alias if there is one, and otherwise prints the whole shape. This is the cost of not naming rows.

## What the Spec needs

- A rule in the `sql` block section that gives a `SELECT` its stream-of-tuple type, with the naming rules above.
- A note in the structural-alias section that a row can be matched with an alias.
- The correction in section 10, which says column types are not checked by the reference interpreter. That line changes when the typed schema lands.

## Decision for you

- **Inferred rows** (this proposal): the row is an anonymous tuple, named by an alias only when wanted, and converted to a declared tuple when methods or `deriving` are needed.
- **Declared rows** (the plan's earlier recommendation): each query names its row tuple in the block, `sql[PersonRow](conn):`.

Inferred rows are more flexible: a query can change its select list without another declaration. Declared rows are more explicit, and every row type is named in the source. Since the Spec already has the pieces, inferred rows are the better fit for a language meant for exploring data. The only thing they give up is a named type in every error message.
