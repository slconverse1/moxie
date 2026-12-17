---
layout: default
learn: true
title: "Databases with SQLite · Moxie Mixer’s Guide"
---
# 51. Databases with SQLite

In the Spec: [Database access](../spec.html#s23), [Permissions](../spec.html#s21d)
{: .specref}

Moxie checks SQLite queries the way it checks everything else: before the program runs. A query is written in place with `sql(conn)` and the SQL indented below, and its result has a type the compiler knows.

A real project names its schema in `Moxie.toml`, and the compiler then checks every query against it, so an unknown column is a compile error:

```toml
[database]
schema = "schema.sql"
driver = "postgres"
```

The examples in this lesson use a throwaway in-memory database, `Connection.memory()`, and create their tables as they go, so each one is complete and runs on its own. In a real program the entry file opens the connection with `Connection.open(path)`, which returns a `Result[Connection, Error]`, so the usual line is `conn = Connection.open(args(0))?`.

## Writing and reading

A statement that changes data returns a `Result` with the number of rows affected. A `SELECT` returns a `Result` holding a [*stream*](21-streams-and-pipelines.html) of rows, and each row is a named tuple of the selected columns:

```moxie
conn = Connection.memory()?
\sql(conn)
  CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN)
n = sql(conn)
  INSERT INTO telemetry VALUES (1, 0.9, true), (2, 0.2, true), (3, 0.7, true)
println(n)
rows = sql(conn)
  SELECT id, value FROM telemetry ORDER BY id
for t in rows?
  println("${t.id}: ${t.value}")
```
**Output:**

```
Ok(3)
1: 0.9
2: 0.2
3: 0.7
```

Moxie supports SQLite 3.35 or newer, for the query and data-change statements, except the forms the spec lists as refused: `BEGIN`, `COMMIT`, `END`, `ROLLBACK`, `SAVEPOINT`, and `RELEASE`. Instead, the `transaction` function commits and rolls back for you. See [Guide](#transactions).

Some accepted forms are not typed. Their results are marked unchecked in the spec, and they have no type at compile time.

<details markdown="1">
<summary>The SQLite version, and what else is accepted or refused</summary>

The version is a floor: moxie checks the library when the connection opens, and refuses an older one. Beyond the list above, moxie accepts `UNION`, `UNION ALL`, `INTERSECT`, and `EXCEPT`, `WITH` (without `RECURSIVE`), `RETURNING`, `ON CONFLICT`, `NATURAL JOIN` and `JOIN ... USING`, `CAST`, `GLOB`, `LIKE ... ESCAPE`, `FILTER`, `GROUP_CONCAT`, and the scalar functions. It also accepts the JSON functions and the math functions. Those two depend on how SQLite was built: a program that calls one fails at run time with a message if the library lacks it. The result of `json_extract` is not checked, so its values have no type at compile time.

Statements outside queries and data changes (`CREATE`, `DROP`, `ALTER`, `PRAGMA`, `ATTACH`, `DETACH`, `ANALYZE`, `VACUUM`, `REINDEX`, and `EXPLAIN`) are accepted and checked by SQLite, but they are not typed, and a schema change can make later queries' types wrong. Derived tables are accepted, named (`FROM (SELECT ...) AS name`) or not. Window functions (`OVER`, with `PARTITION BY`, `ORDER BY`, frames, and `WINDOW` clauses) are accepted and typed. Pipe syntax is accepted too: `FROM t |> WHERE ... |> SELECT ...`, with the operators WHERE, SELECT, EXTEND, AGGREGATE, JOIN, ORDER BY, LIMIT, DISTINCT, UNION, INTERSECT, EXCEPT, WINDOW, AS, DROP, RENAME, SET, PIVOT, and UNPIVOT. Moxie rewrites it into the SQLite SQL it stands for, so it runs the same way. Refused: a column list after a derived table's name. Refused: `BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`, and `END` (moxie manages transactions), BLOB literals (moxie has no blob type), `WITH RECURSIVE`, `RIGHT` and `FULL JOIN`, `IS [NOT] DISTINCT FROM` and `HAVING` without `GROUP BY` (both need SQLite 3.39), the JSON table functions and JSON aggregates, and anything else not listed.

</details>

## Parameters

A `$name` inside the SQL is a *bound parameter*: moxie sends its value separately from the query text, so there is no way to inject SQL through it.

```moxie
conn = Connection.memory()?
\sql(conn)
  CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN)
\sql(conn)
  INSERT INTO telemetry VALUES (1, 0.9, true), (2, 0.2, true), (3, 0.7, true)
min_value = 0.5
rows = sql(conn)
  SELECT id, value FROM telemetry
  WHERE value >= $min_value AND active = true
  ORDER BY id
for t in rows?
  println("${t.id}: ${t.value}")
```
**Output:**

```
1: 0.9
3: 0.7
```

A parameter stands for a *value*. A table or column name can't be a parameter (`${table}` as a table name is an error), because that is exactly where injection would sneak in.

## Query functions

A function that returns a query's stream is declared `inline fn`, because the stream is lazy and borrows the connection, so the function must not keep the connection past its own call. Naming the row type gives the rows a name:

```moxie
tuple Telemetry
  id Int,
  value Double

inline fn fetch_active(
  conn Connection
  min_value Double
) Result[Stream[Telemetry], Error]
  sql(conn)
    SELECT id, value FROM telemetry
    WHERE value >= $min_value AND active = true
    ORDER BY id

conn = Connection.memory()?
\sql(conn)
  CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN)
\sql(conn)
  INSERT INTO telemetry VALUES (1, 0.9, true), (2, 0.2, true), (3, 0.7, true)
rows = fetch_active(conn, 0.5)?
for t in rows
  println("${t.id}: ${t.value}")
```
**Output:**

```
1: 0.9
3: 0.7
```

A stream turns into a collection the usual way. Here the rows of a `config` table become a `List`, which can be searched and used long after the query is done:

```moxie
fn load_config(conn Connection) Result[List[(key String, value String)], Error]
  rows = sql(conn)
    SELECT key, value FROM config
  Ok(rows? |> collect())

conn = Connection.memory()?
\sql(conn)
  CREATE TABLE config (key TEXT, value TEXT)
\sql(conn)
  INSERT INTO config VALUES ('mode', 'fast'), ('level', '3')
cfg = load_config(conn)?
for row in cfg
  println("${row.key} = ${row.value}")
```
**Output:**

```
mode = fast
level = 3
```

## Rows and open types

The rows of a query are labeled tuples, so a function written for an [open type](12-tuples.html) takes them directly, whatever else the query selected:

```moxie
fn adult(r (age Int, *)) Bool = r.age >= 18
fn greet(r (name String, *)) String = "hi ${r.name}"

inline fn staff(
  conn Connection
  dept String
) Result[Stream[(name String, age Int)], Error]
  sql(conn)
    SELECT name, age FROM staff WHERE dept = $dept ORDER BY id

conn = Connection.memory()?
\sql(conn)
  CREATE TABLE staff (id INTEGER, name TEXT, age INTEGER, dept TEXT)
\sql(conn)
  INSERT INTO staff VALUES (1, 'Ana', 34, 'eng'), (2, 'Bo', 17, 'eng'), (3, 'Cy', 40, 'ops')
for p in staff(conn, "eng")? |> filter(adult)
  println(greet(p))
```
**Output:**

```
hi Ana
```

The same `greet` works on a query that selects `name, dept`, or on a tuple built in the program, so a report function can be written once and fed from SQLite, a file, or a test.

## Transactions

A transaction commits when its function returns `Ok` and rolls back when it returns `Err` or exits through `?`:

```moxie
fn move_funds(
  tx Connection
  from_id Int
  to_id Int
  amount Int
) Result[Unit, Error]
  debit = sql(tx)
    UPDATE accounts SET balance = balance - $amount WHERE id = $from_id
  _ = debit?
  credit = sql(tx)
    UPDATE accounts SET balance = balance + $amount WHERE id = $to_id
  _ = credit?
  Ok(())

fn transfer(
  conn Connection
  from_id Int
  to_id Int
  amount Int
) Result[Unit, Error]
  transaction(conn, move_funds(_, from_id, to_id, amount))

conn = Connection.memory()?
\sql(conn)
  CREATE TABLE accounts (id INTEGER, balance INTEGER)
\sql(conn)
  INSERT INTO accounts VALUES (1, 100), (2, 50)
println
  transfer
    conn
    1
    2
    30
bal = sql(conn)
  SELECT id, balance FROM accounts ORDER BY id
for r in bal?
  println("${r.id} ${r.balance}")
```
**Output:**

```
Ok(())
1 70
2 80
```

If either `UPDATE` failed, `?` would leave the function early and *neither* change would be kept.

## Pipe syntax

A query can also be written as a pipeline, starting from a table with `FROM` and adding one stage per `|>`. Each stage is a clause of SQL, and the stages run in the order they are written:

```moxie
conn = Connection.memory()?
\sql(conn)
  CREATE TABLE telemetry (id INTEGER, value REAL, active BOOLEAN)
\sql(conn)
  INSERT INTO telemetry VALUES (1, 0.9, true), (2, 0.2, true), (3, 0.7, false)
low = 0.5
rows = sql(conn)
  FROM telemetry
  |> WHERE active
  |> WHERE value >= $low
  |> SELECT id, value
  |> ORDER BY id
for r in rows?
  println("${r.id} ${r.value}")
```

**Output:**

**Output:**

```
1 0.9
```

Before the program runs, moxie rewrites the pipeline into the SQLite SQL it stands for, so the database sees ordinary SQL and the rules for types, parameters, and schema checks are the same. The stages are:

- `WHERE`, `SELECT`, `EXTEND` (adds columns), `AGGREGATE` with `GROUP BY ... AS name`, `ORDER BY`, `LIMIT ... OFFSET`, and `DISTINCT`.
- `JOIN`, `LEFT JOIN`, and the other join kinds, with `ON` or `USING`.
- `UNION`, `INTERSECT`, and `EXCEPT`, each followed by a parenthesized query.
- `DROP`, `RENAME`, `SET`, `PIVOT`, and `UNPIVOT`.

A stage after a `SELECT` or an `AGGREGATE` works on that output, so `WHERE` after `SELECT name` filters the names. A plain SQL query can also be the start of a pipeline, as in `SELECT name FROM people |> WHERE age > 1`.

A mistake in a stage is reported at the line of that stage, with the operator and the token it is near, and a schema-checked table or column is still a compile error.

## When the SQL is wrong

A statement the database rejects is an `Err`, not a crash:

```moxie
conn = Connection.memory()?
bad = sql(conn)
  SELEKT nonsense
println(bad)
```
**Output:**

```
Err(Error(code: 40, message: "near \"SELEKT\": syntax error"))
```

With a schema in `Moxie.toml`, many mistakes never reach this point: an unknown table or column is a compile error.

## What to remember

- `sql(conn)` with the SQL indented below; `$name` is a bound parameter, never pasted in.
- Writes give the rows affected; a `SELECT` gives a stream of named tuples.
- A function that returns a query's stream is `inline fn`.
- `transaction(conn, f)` commits on `Ok` and rolls back on `Err`.
- Don't nest transactions, send a transaction's connection to a channel, or open a `Connection` inside a loop.
- `sql` is not allowed at module level or in `init`; read configuration in the entry file before `daemon`.

---

[← Networking, deadlines, and parallel work](33-networking.html) · [Contents](./) · [Typed rows and the schema →](35a-typed-rows.html)
