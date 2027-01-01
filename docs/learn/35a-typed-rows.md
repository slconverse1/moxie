---
layout: default
learn: true
title: "Typed rows and the schema · Moxie Mixer’s Guide"
---
# 53. Typed rows and the schema

In the Spec: [Permissions](../spec.html#s21d), [Database access](../spec.html#s23)
{: .specref}

The schema in `Moxie.toml` does more than check names. It gives every column a type, and the rows of a query get a type from the columns they select. So the compiler knows the fields of each row before the program runs, and a mistake with a field or a comparison is a compile error.

## The schema gives the types

Each column's type comes from its declaration in the schema file:

| Declared in the schema | Moxie type |
|---|---|
| `INTEGER`, `INT`, `BIGINT`, `SMALLINT`, `TINYINT` | `Int` |
| `REAL`, `FLOAT`, `DOUBLE` | `Float` |
| `TEXT`, `VARCHAR`, `CHAR`, `CLOB` | `String` |
| `BOOLEAN` | `Bool` |

A column is nullable unless it is declared `NOT NULL` or `PRIMARY KEY`, and a nullable column is an `Option` in a row. Any other declared type is a schema error, and so is a column with no type.

## Rows have the types of the select list

A `SELECT` in a `sql` block gives a stream of rows. Each row has a field for each column the query selects, with the column's type. Here is a project with its schema:

**`Moxie.toml`**

```moxie
name = "staff"
entry = "main.mxi"
files = ["main.mxi"]

[database]
schema = "schema.sql"
driver = "sqlite"
```
**`schema.sql`**

```sql
create table staff (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, dept TEXT NOT NULL, active BOOLEAN NOT NULL);
```

The program reads the rows. `age` is nullable, so it is an `Option`, and `get_or` supplies a value when it is missing:

```moxie
conn = Connection.open("staff.db")?
rows = sql(conn)
  SELECT id, name, age, active FROM staff ORDER BY id
for r in rows?
  println("${r.name}: ${r.age.get_or(0)} ${r.active}")
```
**Output:**

```
main.mxi: ok
```

The check passes, so `moxie check` reports only the file it checked.

## Mistakes the compiler finds

The same project catches three mistakes before the program runs: a parameter of the wrong type, arithmetic on an `Option`, and a field the query does not select. Each example runs in its own project, so the bad program comes with the same manifest and schema:

**`Moxie.toml`**

```moxie
name = "staff"
entry = "main.mxi"
files = ["main.mxi"]

[database]
schema = "schema.sql"
driver = "sqlite"
```
**`schema.sql`**

```sql
create table staff (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, dept TEXT NOT NULL, active BOOLEAN NOT NULL);
```
```moxie
conn = Connection.open("staff.db")?
n = 3
rows = sql(conn)
  SELECT id, name, age FROM staff WHERE name = $n ORDER BY id
for r in rows?
  println(r.age + 1)
  println(r.salary)
```
**The compiler says:**

```
main.mxi:6: error: cannot apply `+` to `Option[Int]` and a number; take the value out first (`get_or`, `when`)
main.mxi:7: error: `(id: Int, name: String, age: Option[Int])` has no field `salary` (it has `id`, `name`, `age`)
main.mxi:3: error: `staff.name` is String but the `?` is Int; compare values of one type
```

The compiler reports the three errors in the order it finds them: the arithmetic on `age` and the missing `salary` in the loop, then the comparison in the `sql` block. The `?` in a comparison must have the type of the column it is compared with, so `name = $n` fails when `n` is an `Int`. `r.age + 1` fails because `age` may be missing, and `r.salary` fails because the query does not select `salary`. Each message names the value and the type that does not fit.

## Rows at run time

At run time the values carry the checked types. A nullable column holds `Some(v)` or `None`, and a `BOOLEAN` column reads the stored 0 and 1 as `false` and `true`. A `NULL` in a column the schema declares `NOT NULL` stops the program with an error that names the column, because the schema promised it would never be empty.

Only queries in the typed subset get a row type. A select item the checker does not understand, such as an arithmetic expression, leaves the row type unknown, and the rest of the program is not checked against it. Name such a column with an alias in a query whose rows you need typed.

## Checking the database against the schema

The compiler reads the schema file and never the database. To check that the database still matches the file, run `moxie schema --sql --check --db data.db`. It compares each table and column with the schema, and exits with status 1 if any differ: a missing table or column, a type or nullability that changed, or an extra column. An extra column matters because `SELECT *` would return it. An extra table in the database is not reported. The `--schema` option names the schema file, and it defaults to `schema.sql`. Run the check in a test or a build step, so that a database that changed underneath the program is found before the program runs. When a query's columns no longer match at run time, the error says to run this command.

## What to remember

- A query's rows have the types the schema gives its columns.
- A nullable column is an `Option`. Use `get_or`, `when`, or `?` before arithmetic on it.
- A `?` in a comparison must match the column's type, and a field the query does not select is a compile error.
- An `INSERT` is checked too: a value must have its column's type, `NULL` goes only to a nullable column, and a NOT NULL column with no default must be given a value.
- The compiler checks these against the schema file. It does not open the database to do it.
- `moxie schema --sql --check --db FILE` compares the database with the schema file.

---

[← Databases with SQLite](35-sql.html) · [Contents](./) · [Overview →](82-libraries-overview.html)
