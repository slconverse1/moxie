"""Column types for sql blocks (SQL plan step 2): parameter comparisons, LIKE, SUM, result shape."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from moxie.sqlcheck import parse_schema_text  # noqa: E402
from moxie.sqltypes import analyze, statement_kind, writes  # noqa: E402

failures = 0


def check(name, ok, detail=""):
    global failures
    if ok:
        print(f"ok    {name}")
    else:
        failures += 1
        print(f"FAIL  {name} {detail}")


SCHEMA = parse_schema_text("""create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT,
  admin BOOLEAN NOT NULL, score REAL);
create table pets (id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, label TEXT);""")

p, shape = analyze("SELECT name, age FROM people WHERE name = ?", SCHEMA, ["String"])
check("text column with a text parameter is fine", p == [], p)
check("result shape of two columns", shape == [("name", "String", False), ("age", "Int", True)], shape)

p, _ = analyze("SELECT name FROM people WHERE name = ?", SCHEMA, ["Int"])
check("text column with an Int parameter is an error", len(p) == 1 and "`people.name` is String" in p[0], p)

p, _ = analyze("SELECT age FROM people WHERE age = ?", SCHEMA, ["Float"])
check("Int column with a Float parameter is fine", p == [], p)

p, _ = analyze("SELECT age FROM people WHERE age = ?", SCHEMA, ["Option[Int]"])
check("an Option parameter is compared by its inner type", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE age = ?", SCHEMA, [None])
check("an unknown parameter type is not checked", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE admin = ?", SCHEMA, ["Int"])
check("a BOOLEAN column is Bool, not Int", len(p) == 1 and "Bool" in p[0], p)

p, _ = analyze("SELECT name FROM people WHERE age LIKE ?", SCHEMA, ["String"])
check("LIKE on an Int column is an error", len(p) == 1 and "LIKE needs text" in p[0], p)

p, shape = analyze("SELECT SUM(score) AS total, COUNT(*) AS n FROM people", SCHEMA, [])
check("SUM of REAL is Float and nullable", shape == [("total", "Float", True), ("n", "Int", False)], (p, shape))
p, _ = analyze("SELECT SUM(name) AS total FROM people", SCHEMA, [])
check("SUM of text is an error", len(p) == 1 and "SUM needs a number" in p[0], p)

p, shape = analyze("SELECT * FROM people", SCHEMA, [])
check("* lists every column in order, with its nullability",
      shape == [("id", "Int", False), ("name", "String", False), ("age", "Int", True),
                ("admin", "Bool", False), ("score", "Float", True)], shape)

p, shape = analyze("SELECT p.name, q.label FROM people AS p JOIN pets AS q ON q.owner = p.id", SCHEMA, [])
check("qualified columns through aliases", shape == [("name", "String", False), ("label", "String", True)], (p, shape))

p, shape = analyze("SELECT name, name FROM people", SCHEMA, [])
check("two columns with one name is an error", len(p) == 1 and "both named `name`" in p[0], p)

p, shape = analyze("SELECT name, COUNT(*) FROM people", SCHEMA, [])
check("unaliased COUNT is named count", shape == [("name", "String", False), ("count", "Int", False)], shape)

p, shape = analyze("SELECT name || 'x' FROM people", SCHEMA, [])
check("an expression the typed subset does not cover gives no shape and no error", shape is None and p == [], (p, shape))

p, shape = analyze("SELECT id FROM people WHERE id = ? AND name = ?", SCHEMA, ["Int", "String"])
check("several parameters are matched in order", p == [] and shape == [("id", "Int", False)], (p, shape))

# INSERT (SQL plan step 2, writes)
WRITE = parse_schema_text("""create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL,
  note TEXT NOT NULL DEFAULT 'x');""")

p, _ = analyze("INSERT INTO people (name, age, admin) VALUES (?, ?, ?)", WRITE, ["String", "Int", "Bool"])
check("an INSERT whose values fit their columns has no problem", p == [], p)

p, _ = analyze("INSERT INTO people (name, age, admin) VALUES (?, ?, ?)", WRITE, ["Int", "Int", "Bool"])
check("an INSERT value of the wrong type is named by column", len(p) == 1 and "`people.name` is String" in p[0], p)

p, _ = analyze("INSERT INTO people (name, age, admin) VALUES (NULL, ?, ?)", WRITE, ["Int", "Bool"])
check("NULL into a NOT NULL column is an error", len(p) == 1 and "NULL is given for `people.name`" in p[0], p)

p, _ = analyze("INSERT INTO people (name, age, admin) VALUES (?, NULL, ?)", WRITE, ["String", "Bool"])
check("NULL into a nullable column is fine", p == [], p)

p, _ = analyze("INSERT INTO people (age, admin) VALUES (?, ?)", WRITE, ["Int", "Bool"])
check("a NOT NULL column with no DEFAULT left out of an INSERT is an error",
      len(p) == 1 and "`people.name` is NOT NULL with no DEFAULT" in p[0], p)

p, _ = analyze("INSERT INTO people (name, admin) VALUES (?, ?)", WRITE, ["String", "Bool"])
check("a NOT NULL column with a DEFAULT may be left out", p == [], p)

p, _ = analyze("INSERT INTO people (id, name, age, admin) VALUES (NULL, ?, ?, ?)", WRITE, ["String", "Int", "Bool"])
check("a PRIMARY KEY may be given NULL, since SQLite assigns it", p == [], p)

p, _ = analyze("INSERT INTO people VALUES (?, ?, ?, ?, ?)", WRITE, ["Int", "String", "Int", "Bool", "String"])
check("an INSERT without a column list matches the table's columns in order", p == [], p)

p, _ = analyze("INSERT INTO people (name) VALUES (?, ?)", WRITE, ["String", "Int"])
check("a value count that differs from the column count is an error",
      len(p) == 1 and "gives 2 values for 1 column" in p[0], p)

p, _ = analyze("UPDATE people SET name = NULL WHERE id = ?", WRITE, ["Int"])
check("NULL assigned to a NOT NULL column in UPDATE is an error", len(p) == 1 and "NULL is given for `people.name`" in p[0], p)

p, _ = analyze("UPDATE people SET age = NULL, name = ? WHERE id = ?", WRITE, ["String", "Int"])
check("NULL assigned to a nullable column in UPDATE is fine", p == [], p)

p, _ = analyze("UPDATE people SET name = ? WHERE id = ?", WRITE, ["Int", "Int"])
check("a wrong-typed value assigned in UPDATE is an error", len(p) == 1 and "`people.name` is String" in p[0], p)

p, _ = analyze("DELETE FROM people WHERE name = ?", WRITE, ["Int"])
check("a wrong-typed value in a DELETE condition is an error", len(p) == 1 and "`people.name` is String" in p[0], p)

SCORES = parse_schema_text("""create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INT, admin BOOLEAN NOT NULL);
create table scores (id INTEGER PRIMARY KEY, points INTEGER NOT NULL, bonus INT, ratio REAL NOT NULL);""")

p, _ = analyze("UPDATE people SET age = age + ? WHERE id = ?", SCORES, ["Int", "Int"])
check("an arithmetic assignment of matching numbers has no problem", p == [], p)

p, _ = analyze("UPDATE people SET age = age + ? WHERE id = ?", SCORES, ["String", "Int"])
check("arithmetic on a String is an error", len(p) == 1 and "`+` needs numbers" in p[0], p)

p, _ = analyze("UPDATE people SET name = age + 1 WHERE id = ?", SCORES, ["Int"])
check("an Int expression assigned to a String column is named", any("the value `age + 1` is Int but `people.name` is String" in x for x in p), p)

p, _ = analyze("UPDATE scores SET points = bonus + 1 WHERE id = ?", SCORES, ["Int"])
check("a nullable operand makes the value nullable, which a NOT NULL column refuses",
      len(p) == 1 and "`scores.points` is NOT NULL, but the value `bonus + 1` may be NULL" in p[0], p)

p, _ = analyze("UPDATE scores SET ratio = points * 1.5 WHERE id = ?", SCORES, ["Int"])
check("an Int times a Float fits a Float column", p == [], p)

p, _ = analyze("UPDATE scores SET points = MYSTERY(id) WHERE id = ?", SCORES, ["Int"])
check("a function the typed subset does not list is not checked", p == [], p)

p, _ = analyze("UPDATE people SET name = LOWER(age) WHERE id = ?", SCORES, ["Int"])
check("LOWER needs text, and an Int argument is named", any("LOWER needs text, and its argument is Int" in x for x in p), p)

p, _ = analyze("UPDATE people SET name = COALESCE(name, 'none') WHERE id = ?", SCORES, ["Int"])
check("COALESCE of a NOT NULL column with a literal is not nullable", p == [], p)

p, _ = analyze("UPDATE people SET name = COALESCE(age, 'none') WHERE id = ?", SCORES, ["Int"])
check("COALESCE with values of two types is an error", any("COALESCE needs values of one type" in x for x in p), p)

p, _ = analyze("UPDATE people SET age = LENGTH(name) WHERE id = ?", SCORES, ["Int"])
check("LENGTH of text is an Int", p == [], p)

p, _ = analyze("UPDATE scores SET points = ABS(bonus - ?) WHERE id = ?", SCORES, ["Int", "Int"])
check("ABS of a nullable Int may be NULL, which a NOT NULL column refuses",
      any("`scores.points` is NOT NULL, but the value `ABS ( bonus - ? )` may be NULL" in x for x in p), p)

p, _ = analyze("UPDATE people SET name = name || ? WHERE id = ?", SCORES, ["Int", "Int"])
check("|| gives text, so it fits a String column whatever its operands", p == [], p)

p, _ = analyze("UPDATE people SET name = name || '!' WHERE id = ?", SCORES, ["Int"])
check("|| with a literal fits a String column", p == [], p)

p, _ = analyze("UPDATE people SET age = name || '!' WHERE id = ?", SCORES, ["Int"])
check("|| gives text, which does not fit an Int column", any("is String but `people.age` is Int" in x for x in p), p)

p, _ = analyze("UPDATE people SET name = pets.owner FROM pets WHERE pets.owner = people.id", SCHEMA, [])
check("UPDATE ... FROM: a FROM table's Int column does not fit a String column",
      len(p) == 1 and "`people.name` is String" in p[0], p)

p, _ = analyze("UPDATE people SET age = pets.owner FROM pets WHERE pets.owner = people.id", SCHEMA, [])
check("UPDATE ... FROM: a FROM table's Int column fits an Int column", p == [], p)

p, _ = analyze("UPDATE people SET name = 'x' FROM pets WHERE pets.owner = people.id AND pets.label = 1", SCHEMA, [])
check("UPDATE ... FROM: a WHERE on a FROM table is typed", len(p) == 1 and "`pets.label` is String" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE (id, age) = (1, 2)", SCHEMA, [])
check("a row comparison of matching types has no problem", p == [], p)

p, _ = analyze("SELECT id FROM people WHERE (id, name) = (1, 2)", SCHEMA, [])
check("a row comparison types each pair: a number against a String column is an error",
      len(p) == 1 and "`people.name` is String" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE (id, age) = (1)", SCHEMA, [])
check("a row of two values compared with a row of one is an error",
      len(p) == 1 and "a row of 2 values is compared with a row of 1 values" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE (id, age) IN ((1, 2), (3, 'x'))", SCHEMA, [])
check("a row IN list types each row's items", len(p) == 1 and "`people.age` is Int" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE (id, age) NOT IN ((1, 2), (3, 4))", SCHEMA, [])
check("NOT IN with matching rows has no problem", p == [], p)

p, _ = analyze("SELECT id FROM people WHERE (id, age) IN ((1, 2), (3))", SCHEMA, [])
check("a row IN list with a row of the wrong length is an error",
      len(p) == 1 and "a row of 2 values is in a list of rows of 1 values" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE (age + 1) > 2", SCHEMA, [])
check("a parenthesised value is not a row value", p == [], p)

p, _ = analyze("INSERT INTO scores (points, ratio) VALUES (? + 1, ?)", SCORES, ["Int", "Float"])
check("an INSERT expression of matching types has no problem", p == [], p)

p, _ = analyze("INSERT INTO scores (points, ratio) VALUES (? * 2, 2)", SCORES, ["String", "Float"])
check("an INSERT expression that does arithmetic on a String is an error", len(p) == 1 and "`*` needs numbers" in p[0], p)

p, _ = analyze("INSERT INTO scores (points, ratio) VALUES (bonus, 1.0)", SCORES, [])
check("an INSERT of a nullable column into a NOT NULL column is an error",
      len(p) == 1 and "the value `bonus` may be NULL" in p[0], p)

# the whole WHERE, ON, LIMIT, and select-list typing of the subset
p, _ = analyze("SELECT name FROM people WHERE name = age", SCHEMA, [])
check("a WHERE comparison of two columns of different types is an error", len(p) == 1 and "`people.name` is String but `people.age` is Int" in p[0], p)

p, _ = analyze("SELECT name FROM people WHERE age > 3 AND (admin = ? OR NOT name = 'x')", SCHEMA, ["Bool"])
check("AND, OR, NOT, and a parenthesised condition are typed with no problem", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE age IS NULL", SCHEMA, [])
check("IS NULL is typed", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE age IN (1, 2, ?)", SCHEMA, ["String"])
check("an IN list is compared with the column", len(p) == 1 and "`people.age` is Int but the `?` is String" in p[0], p)

p, _ = analyze("SELECT name FROM people WHERE age BETWEEN 1 AND 'x'", SCHEMA, [])
check("BETWEEN compares both bounds with the column", len(p) == 1 and "the value `'x'` is String" in p[0], p)

p, _ = analyze("SELECT name FROM people WHERE (age + 1) > 2", SCHEMA, [])
check("a parenthesised value on the left of a comparison is typed", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE name LIKE age", SCHEMA, [])
check("LIKE with a non-text operand is an error", any("LIKE needs text" in x for x in p), p)

p, _ = analyze("SELECT p.name FROM people p JOIN pets q ON q.owner = p.name", SCHEMA, [])
check("a JOIN condition is typed", len(p) == 1 and "`pets.owner` is Int but `people.name` is String" in p[0], p)

p, _ = analyze("SELECT name FROM people LIMIT ?", SCHEMA, ["String"])
check("LIMIT takes an Int", len(p) == 1 and "LIMIT needs an Int" in p[0], p)

p, _ = analyze("SELECT name FROM people LIMIT 2.5", SCHEMA, [])
check("LIMIT takes a whole number", len(p) == 1 and "LIMIT needs a whole number" in p[0], p)

p, shape = analyze("SELECT SUM(age * 2) AS total FROM people", SCHEMA, [])
check("SUM of an expression takes the expression's type", p == [] and shape == [("total", "Int", True)], (p, shape))

p, shape = analyze("SELECT name, age + 1 AS next FROM people", SCHEMA, [])
check("an aliased arithmetic expression is a row column", shape == [("name", "String", False), ("next", "Int", True)], (p, shape))

p, shape = analyze("SELECT name || '!' AS shout FROM people", SCHEMA, [])
check("an aliased || is a String column", p == [] and shape == [("shout", "String", False)], (p, shape))

p, shape = analyze("SELECT id, COUNT(*) AS n FROM people GROUP BY id ORDER BY id LIMIT ? OFFSET 1", SCHEMA, ["Int"])
check("GROUP BY, ORDER BY, LIMIT and OFFSET together are typed", p == [] and shape == [("id", "Int", False), ("n", "Int", False)], (p, shape))

from moxie.sqlcheck import check_sql_text  # noqa: E402

# the constructs added to the subset: AVG, HAVING, CASE, LEFT JOIN, DISTINCT; and what the checker rejects
p, shape = analyze("SELECT id, AVG(age) AS a FROM people GROUP BY id", SCHEMA, [])
check("AVG is a nullable Float", p == [] and shape == [("id", "Int", False), ("a", "Float", True)], (p, shape))

p, _ = analyze("SELECT id, AVG(name) AS a FROM people GROUP BY id", SCHEMA, [])
check("AVG of text is an error", len(p) == 1 and "AVG needs a number" in p[0], p)

p, _ = analyze("SELECT name, COUNT(*) AS n FROM people GROUP BY name HAVING COUNT(*) > ?", SCHEMA, ["Int"])
check("HAVING compares an aggregate with a matching value", p == [], p)

p, _ = analyze("SELECT name, COUNT(*) AS n FROM people GROUP BY name HAVING SUM(age) > ?", SCHEMA, ["String"])
check("HAVING compares an aggregate with a mismatched value", len(p) == 1 and "the `?` is String" in p[0], p)

p, _ = analyze("SELECT name FROM people WHERE COUNT(*) > 1", SCHEMA, [])
check("an aggregate in WHERE is an error", len(p) == 1 and "COUNT is not allowed in this condition" in p[0], p)

p, shape = analyze("SELECT name, CASE WHEN age > 3 THEN 'old' ELSE 'young' END AS band FROM people", SCHEMA, [])
check("CASE with text results is a String column", p == [] and shape == [("name", "String", False), ("band", "String", False)], (p, shape))

p, shape = analyze("SELECT name, CASE WHEN age > 3 THEN 1 ELSE 2.5 END AS score FROM people", SCHEMA, [])
check("CASE of Int and Float results is a Float", shape[1] == ("score", "Float", False), (p, shape))

p, shape = analyze("SELECT name, CASE WHEN age > 3 THEN 1 END AS maybe FROM people", SCHEMA, [])
check("CASE without ELSE may be NULL", shape[1] == ("maybe", "Int", True), (p, shape))

p, _ = analyze("SELECT name, CASE WHEN age > 3 THEN 'old' ELSE 2 END AS band FROM people", SCHEMA, [])
check("CASE results of two types are an error", any("CASE results must have one type" in x for x in p), p)

p, _ = analyze("SELECT name, CASE name WHEN age THEN 1 ELSE 0 END AS odd FROM people", SCHEMA, [])
check("a simple CASE subject is compared with its WHEN values", any("`people.name` is String" in x for x in p), p)

p, shape = analyze("SELECT p.name, q.label FROM people p LEFT JOIN pets q ON q.owner = p.id", SCHEMA, [])
check("a LEFT JOIN table's columns may be NULL", p == [] and shape == [("name", "String", False), ("label", "String", True)], (p, shape))

p, _ = analyze("SELECT p.name FROM people p LEFT JOIN pets q ON q.owner = p.name", SCHEMA, [])
check("a LEFT JOIN condition is typed", any("`pets.owner` is Int" in x for x in p), p)

p, shape = analyze("SELECT DISTINCT name FROM people", SCHEMA, [])
check("DISTINCT leaves the row type alone", p == [] and shape == [("name", "String", False)], (p, shape))

check("LEFT JOIN is accepted by the checker", check_sql_text("SELECT p.name FROM people p LEFT JOIN pets q ON q.owner = p.id", SCHEMA) == [])
check("HAVING is accepted by the checker", check_sql_text("SELECT name FROM people GROUP BY name HAVING COUNT(*) > 1", SCHEMA) == [])
check("an unknown function is rejected by the checker",
      any("function `MYSTERY` is not in the accepted SQL subset" in x for x in
          check_sql_text("UPDATE people SET name = MYSTERY(name) WHERE id = 1", SCHEMA)))
check("UNION is accepted by the checker", check_sql_text("SELECT name FROM people UNION SELECT name FROM people", SCHEMA) == [])
# UNION [ALL]: each SELECT is typed on its own; the columns must agree in count and type; nullable if either is
check("UNION ALL is accepted by the checker",
      check_sql_text("SELECT name FROM people UNION ALL SELECT name FROM people", SCHEMA) == [])
p, shape = analyze("SELECT name, age FROM people UNION SELECT name, id FROM people", SCHEMA, [])
check("a UNION takes its names from the first SELECT", p == [] and shape == [("name", "String", False), ("age", "Int", True)], (p, shape))
p, shape = analyze("SELECT id FROM people UNION SELECT age FROM people", SCHEMA, [])
p2, shape2 = analyze("SELECT id FROM people UNION SELECT id FROM people", SCHEMA, [])
check("a UNION of two Int columns is Int, not nullable", p2 == [] and shape2 == [("id", "Int", False)], (p2, shape2))
check("a UNION column is nullable when either side's column is", p == [] and shape == [("id", "Int", True)], (p, shape))
p, _ = analyze("SELECT name FROM people UNION SELECT age FROM people", SCHEMA, [])
check("a UNION of a String and an Int column is a compile error",
      any("column 1 of a UNION, INTERSECT, or EXCEPT is String in the first SELECT but Int" in x for x in p), p)
p, _ = analyze("SELECT name, id FROM people UNION SELECT name FROM people", SCHEMA, [])
check("a UNION with different column counts is a compile error",
      any("UNION, INTERSECT, and EXCEPT need the same number of columns" in x for x in p), p)
p, shape = analyze("SELECT name FROM people WHERE id = ? UNION SELECT name FROM people WHERE age > ?", SCHEMA, ["Int", "Int"])
check("each SELECT of a UNION takes its own parameters", p == [] and shape == [("name", "String", False)], (p, shape))
p, _ = analyze("SELECT name FROM people WHERE id = ? UNION SELECT name FROM people WHERE name = ?", SCHEMA, ["Int", "Int"])
check("a UNION's second SELECT's ? is checked against its own column",
      any("`people.name` is String but the `?` is Int" in x for x in p), p)
p, _ = analyze("SELECT p.name FROM people p UNION SELECT q.label FROM pets q", SCHEMA, [])
check("a UNION branch with its own table alias is accepted", p == [], p)

p, _ = analyze("SELECT name, age FROM people UNION SELECT name, age FROM people ORDER BY age DESC", SCHEMA, [])
check("ORDER BY after a UNION may name a result column", p == [], p)
p, _ = analyze("SELECT name, age FROM people UNION SELECT name, age FROM people ORDER BY 2", SCHEMA, [])
check("ORDER BY after a UNION may give a result position", p == [], p)
p, _ = analyze("SELECT name FROM people UNION SELECT name FROM people ORDER BY age", SCHEMA, [])
check("ORDER BY after a UNION of a column that is not in the result is an error",
      any("ORDER BY `age` must name a column of the set operation's result" in x for x in p), p)
p, _ = analyze("SELECT name, age FROM people UNION SELECT name, age FROM people ORDER BY 3", SCHEMA, [])
check("ORDER BY after a UNION with a position past the last column is an error",
      any("ORDER BY 3 is out of range" in x for x in p), p)

# WITH: each CTE is a table for the statements after it, typed from its SELECT
check("WITH is accepted by the checker",
      check_sql_text("WITH t AS (SELECT name, age FROM people) SELECT name FROM t", SCHEMA) == [])
check("a CTE's columns are the names its SELECT gives",
      any("unknown column `age`" in x for x in check_sql_text("WITH t AS (SELECT name FROM people) SELECT age FROM t", SCHEMA)))
check("a CTE's body is checked for tables",
      any("unknown table `nope`" in x for x in check_sql_text("WITH t AS (SELECT name FROM nope) SELECT name FROM t", SCHEMA)))
p, shape = analyze("WITH t AS (SELECT name, age FROM people WHERE age > ?) SELECT name FROM t WHERE age = ?", SCHEMA, ["Int", "Int"])
check("a CTE's ? and the main statement's ? take their own types in order",
      p == [] and shape == [("name", "String", False)], (p, shape))
p, _ = analyze("WITH t AS (SELECT name FROM people WHERE id = ?) SELECT name FROM t", SCHEMA, ["String"])
check("a CTE's ? of the wrong type is an error", any("`people.id` is Int but the `?` is String" in x for x in p), p)
p, _ = analyze("WITH t AS (SELECT name FROM people) SELECT name FROM t WHERE name = ?", SCHEMA, ["Int"])
check("a CTE's column is typed in the main statement", any("`t.name` is String but the `?` is Int" in x for x in p), p)
p, shape = analyze("WITH t(who) AS (SELECT name FROM people) SELECT who FROM t", SCHEMA, [])
check("a CTE's column list renames its columns", p == [] and shape == [("who", "String", False)], (p, shape))
p, _ = analyze("WITH t(a, b) AS (SELECT name FROM people) SELECT a FROM t", SCHEMA, [])
check("a CTE's column list must match its SELECT", any("names 2 columns, but its SELECT has 1" in x for x in p), p)
p, shape = analyze("WITH a AS (SELECT id FROM people), b AS (SELECT id FROM a) SELECT id FROM b", SCHEMA, [])
check("a later CTE can use an earlier one", p == [] and shape == [("id", "Int", False)], (p, shape))
check("WITH RECURSIVE is rejected by the checker",
      any("WITH RECURSIVE is not in the accepted SQL subset" in x
          for x in check_sql_text("WITH RECURSIVE t AS (SELECT id FROM people) SELECT id FROM t", SCHEMA)))
check("a WITH before DELETE is a count, and checks its CTE",
      check_sql_text("WITH t AS (SELECT id FROM people) DELETE FROM people WHERE id IN (SELECT id FROM t)", SCHEMA) == []
      and statement_kind("WITH t AS (SELECT id FROM people) DELETE FROM people WHERE id IN (SELECT id FROM t)") == "count")
check("a WITH before SELECT returns rows", statement_kind("WITH t AS (SELECT id FROM people) SELECT id FROM t") == "rows")

check("IS DISTINCT FROM is refused, since it needs SQLite 3.39",
      any("IS DISTINCT FROM is not in the accepted SQL subset" in x
          for x in check_sql_text("SELECT name FROM people WHERE age IS DISTINCT FROM 3", SCHEMA)))
check("IS NOT DISTINCT FROM is refused too",
      any("IS DISTINCT FROM is not in the accepted SQL subset" in x
          for x in check_sql_text("SELECT name FROM people WHERE age IS NOT DISTINCT FROM 3", SCHEMA)))
check("IS NULL and IS NOT NULL are still accepted",
      check_sql_text("SELECT name FROM people WHERE age IS NULL OR age IS NOT NULL", SCHEMA) == [])

check("HAVING without GROUP BY is refused, since it needs SQLite 3.39",
      any("HAVING without GROUP BY is not in the accepted SQL subset" in x
          for x in check_sql_text("SELECT COUNT(*) AS n FROM people HAVING COUNT(*) > 1", SCHEMA)))
check("HAVING with GROUP BY is still accepted",
      check_sql_text("SELECT name FROM people GROUP BY name HAVING COUNT(*) > 1", SCHEMA) == [])
check("HAVING in a subquery that has GROUP BY is accepted",
      check_sql_text("SELECT name FROM people WHERE id IN (SELECT owner FROM pets GROUP BY owner HAVING COUNT(*) > 1)", SCHEMA) == [])
check("HAVING without GROUP BY inside a subquery is refused",
      any("HAVING without GROUP BY" in x
          for x in check_sql_text("SELECT name FROM people WHERE id IN (SELECT owner FROM pets HAVING COUNT(*) > 1)", SCHEMA)))

check("a CTE may be AS MATERIALIZED", check_sql_text("WITH t AS MATERIALIZED (SELECT id FROM people) SELECT id FROM t", SCHEMA) == []
      and analyze("WITH t AS NOT MATERIALIZED (SELECT id FROM people) SELECT id FROM t", SCHEMA, [])[1] == [("id", "Int", False)])
# NATURAL JOIN and JOIN ... USING (SQLite 3.35 has both): a common column is one column, the left table's
check("NATURAL JOIN and JOIN ... USING are accepted by the checker",
      check_sql_text("SELECT p.name FROM people p NATURAL JOIN pets q", SCHEMA) == []
      and check_sql_text("SELECT p.name FROM people p JOIN pets q USING (id)", SCHEMA) == [])
p, shape = analyze("SELECT * FROM people NATURAL JOIN pets", SCHEMA, [])
check("SELECT * over a NATURAL JOIN shows the common column once",
      p == [] and [n for n, _, _ in shape] == list(SCHEMA["people"]) + [c for c in SCHEMA["pets"] if c not in SCHEMA["people"]], (p, shape))
p, shape = analyze("SELECT * FROM people JOIN pets USING (id)", SCHEMA, [])
check("SELECT * over a JOIN ... USING shows the common column once",
      p == [] and [n for n, _, _ in shape] == list(SCHEMA["people"]) + [c for c in SCHEMA["pets"] if c not in SCHEMA["people"]], (p, shape))
p, shape = analyze("SELECT id, label FROM people NATURAL JOIN pets", SCHEMA, [])
check("an unqualified common column is the left table's column", p == [] and shape == [("id", "Int", False), ("label", "String", True)], (p, shape))
p, shape = analyze("SELECT * FROM people LEFT NATURAL JOIN pets", SCHEMA, [])
nullable = {n: nul for n, _, nul in shape}
check("LEFT NATURAL JOIN makes the right table's columns nullable",
      p == [] and nullable["owner"] is True and nullable["label"] is True and nullable["id"] is False, (p, shape))
p, _ = analyze("SELECT id FROM people JOIN pets USING (nosuch)", SCHEMA, [])
check("a USING column missing from one table is an error", any("USING column `nosuch` is not in both tables" in x for x in p), p)
p, _ = analyze("SELECT name FROM people NATURAL JOIN pets WHERE id = ?", SCHEMA, ["String"])
check("a merged column in WHERE is typed as the left table's", any("`people.id` is Int but the `?` is String" in x for x in p), p)
p, _ = analyze("SELECT id FROM people JOIN pets ON people.id = pets.id", SCHEMA, [])
check("an unqualified name in two tables is ambiguous, unless a join merges it",
      any("ambiguous column `id`" in x for x in p), p)
p, _ = analyze("SELECT people.id FROM people JOIN pets ON people.id = pets.id", SCHEMA, [])
check("a qualified name in two tables is not ambiguous", p == [], p)
p, _ = analyze("SELECT name FROM people WHERE id IN (SELECT id FROM pets)", SCHEMA, [])
check("a subquery's names are its own: not ambiguous", p == [], p)

# RETURNING (SQLite 3.35): a write that returns rows, typed by its RETURNING list
p, shape = analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) RETURNING id, name", SCHEMA, ["Int", "String", "Bool"])
check("INSERT ... RETURNING has the typed columns it returns", p == [] and shape == [("id", "Int", False), ("name", "String", False)], (p, shape))
p, shape = analyze("UPDATE people SET age = ? WHERE id = ? RETURNING name, age", SCHEMA, ["Int", "Int"])
check("UPDATE ... RETURNING takes its nullable column as Option", p == [] and shape == [("name", "String", False), ("age", "Int", True)], (p, shape))
p, shape = analyze("DELETE FROM people WHERE id = ? RETURNING *", SCHEMA, ["Int"])
check("DELETE ... RETURNING * returns every column of the table", p == [] and [n for n, _, _ in shape] == list(SCHEMA["people"]), (p, shape))
p, shape = analyze("UPDATE people SET name = ? RETURNING id", SCHEMA, ["String"])
check("the RETURNING clause does not end up in the last SET value", p == [] and shape == [("id", "Int", False)], (p, shape))
p, _ = analyze("DELETE FROM people RETURNING COUNT(*)", SCHEMA, [])
check("an aggregate in RETURNING is refused", any("COUNT is not allowed in RETURNING" in x for x in p), p)
p, _ = analyze("SELECT name FROM people RETURNING name", SCHEMA, [])
check("RETURNING after a SELECT is refused", any("RETURNING needs INSERT, UPDATE, or DELETE" in x for x in p), p)
check("an unknown column in RETURNING is a compile error",
      any("unknown column `nosuch`" in x for x in check_sql_text("DELETE FROM people WHERE id = 1 RETURNING nosuch", SCHEMA)))
check("a write with RETURNING is rows, and a write without is a count",
      statement_kind("DELETE FROM people WHERE id = 1 RETURNING id") == "rows"
      and statement_kind("DELETE FROM people WHERE id = 1") == "count")
check("WITH before a write is judged by the write, with or without RETURNING",
      statement_kind("WITH t AS (SELECT id FROM people) DELETE FROM people WHERE id IN (SELECT id FROM t) RETURNING id") == "rows"
      and statement_kind("WITH t AS (SELECT id FROM people) DELETE FROM people WHERE id IN (SELECT id FROM t)") == "count")
check("writes() tells an INSERT, UPDATE, or DELETE from a SELECT", writes("DELETE FROM people") and not writes("SELECT 1 FROM people"))

# ON CONFLICT (SQLite 3.24, and several clauses from 3.35): the target must be a key, excluded.col has the column's type
UPS = parse_schema_text("""create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, age INT,
  admin BOOLEAN NOT NULL, code TEXT, pair INT, extra INT, CONSTRAINT k UNIQUE (code, extra), PRIMARY KEY (pair, extra));""")
check("a column UNIQUE and a table UNIQUE and a composite PRIMARY KEY are keys",
      UPS.unique["people"] == [("id",), ("name",), ("code", "extra"), ("pair", "extra")], UPS.unique["people"])
p, shape = analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name",
                   SCHEMA, ["Int", "String", "Bool"])
check("ON CONFLICT on the primary key with excluded.name is accepted", p == [], p)
p, _ = analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET age = excluded.name",
               SCHEMA, ["Int", "String", "Bool"])
check("excluded.name is checked against people.age", any("`people.age` is Int" in x for x in p), p)
check("ON CONFLICT on a column that is not a key is refused",
      any("ON CONFLICT (name) needs a PRIMARY KEY or UNIQUE constraint" in x for x in
          analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) ON CONFLICT (name) DO NOTHING", SCHEMA, ["Int", "String", "Bool"])[0]))
p, _ = analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET name = NULL",
               SCHEMA, ["Int", "String", "Bool"])
check("DO UPDATE may not set a NOT NULL column to NULL", any("NULL is given for `people.name`" in x for x in p), p)
p, _ = analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name WHERE age = 'x'",
               SCHEMA, ["Int", "String", "Bool"])
check("the WHERE of DO UPDATE is a checked condition", any("`people.age` is Int" in x for x in p), p)
check("the table after DO UPDATE is not read as the UPDATE's table",
      check_sql_text("INSERT INTO people (id, name, admin) VALUES (1, 'a', TRUE) ON CONFLICT (id) DO UPDATE SET name = excluded.name", SCHEMA) == [])
check("an unknown column in excluded is a compile error",
      any("unknown column `nosuch` in table `people`" in x for x in check_sql_text(
          "INSERT INTO people (id, name, admin) VALUES (1, 'a', TRUE) ON CONFLICT (id) DO UPDATE SET name = excluded.nosuch", SCHEMA)))
check("several ON CONFLICT clauses are accepted, the last one without a target",
      check_sql_text("INSERT INTO people (id, name, admin) VALUES (1, 'a', TRUE) ON CONFLICT (id) DO NOTHING ON CONFLICT DO NOTHING", SCHEMA) == []
      and analyze("INSERT INTO people (id, name, admin) VALUES (1, 'a', TRUE) ON CONFLICT (id) DO NOTHING ON CONFLICT DO NOTHING", SCHEMA, [])[0] == [])
check("a target-less ON CONFLICT that is not last is refused",
      any("must be the last ON CONFLICT clause" in x for x in analyze(
          "INSERT INTO people (id, name, admin) VALUES (1, 'a', TRUE) ON CONFLICT DO NOTHING ON CONFLICT (id) DO NOTHING", SCHEMA, [])[0]))
check("ON CONFLICT after INSERT ... SELECT without a WHERE is refused",
      any("needs a WHERE clause" in x for x in check_sql_text(
          "INSERT INTO people (id, name, admin) SELECT id, name, admin FROM people ON CONFLICT (id) DO NOTHING", SCHEMA)))
p, shape = analyze("INSERT INTO people (id, name, admin) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name RETURNING id, name",
                   SCHEMA, ["Int", "String", "Bool"])
check("an upsert with RETURNING has the typed columns it returns", p == [] and shape == [("id", "Int", False), ("name", "String", False)], (p, shape))

IDX = parse_schema_text("""create table people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, code TEXT, extra INT, flag BOOLEAN NOT NULL);
create unique index people_name on people (name);
create unique index if not exists people_pair on people (extra DESC, code);
create unique index people_flag on people (flag) where flag = 1;
create unique index people_expr on people (lower(code));""")
check("a UNIQUE index on plain columns is a key, in any column order, with ASC or DESC",
      ("name",) in IDX.unique["people"] and frozenset(("extra", "code")) in [frozenset(k) for k in IDX.unique["people"]],
      IDX.unique["people"])
check("a partial index and an expression index are not keys",
      ("flag",) not in IDX.unique["people"] and not any(len(k) == 1 and k[0] not in IDX["people"] for k in IDX.unique["people"]),
      IDX.unique["people"])
check("ON CONFLICT on a column with a UNIQUE index is accepted",
      analyze("INSERT INTO people (id, name, flag) VALUES (?, ?, ?) ON CONFLICT (name) DO UPDATE SET code = excluded.code",
              IDX, ["Int", "String", "Bool"])[0] == [])
check("ON CONFLICT on a partial index is still refused",
      any("ON CONFLICT (flag) needs a PRIMARY KEY or UNIQUE constraint" in x for x in
          analyze("INSERT INTO people (id, name, flag) VALUES (?, ?, ?) ON CONFLICT (flag) DO NOTHING", IDX, ["Int", "String", "Bool"])[0]))

check("a subquery is accepted by the checker", check_sql_text("SELECT name FROM people WHERE id IN (SELECT owner FROM pets)", SCHEMA) == [])
check("an INSERT's table name followed by its column list is not a function",
      check_sql_text("INSERT INTO people (name, age, admin) VALUES (?, ?, ?)", SCHEMA) == [])

# subqueries: IN (SELECT ...), EXISTS, and scalar subqueries, with correlated names and their own parameters
p, _ = analyze("SELECT name FROM people WHERE id IN (SELECT owner FROM pets WHERE label = ?)", SCHEMA, ["String"])
check("a subquery's ? takes its type from the statement's parameters", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE id IN (SELECT owner FROM pets WHERE label = ?)", SCHEMA, ["Int"])
check("a subquery's ? of the wrong type is an error", any("`pets.label` is String but the `?` is Int" in x for x in p), p)

p, _ = analyze("SELECT name FROM people WHERE name IN (SELECT owner FROM pets)", SCHEMA, [])
check("IN a subquery is compared with the subquery's column", any("the subquery's column is Int" in x for x in p), p)

p, _ = analyze("SELECT name FROM people WHERE id IN (SELECT owner, label FROM pets)", SCHEMA, [])
check("IN a subquery with two columns is an error", any("needs a subquery with one column" in x for x in p), p)

p, _ = analyze("SELECT name FROM people p WHERE EXISTS (SELECT id FROM pets q WHERE q.owner = p.id AND q.label = ?)", SCHEMA, ["String"])
check("EXISTS with a correlated name and a parameter has no problem", p == [], p)

p, _ = analyze("SELECT name FROM people p WHERE EXISTS (SELECT id FROM pets q WHERE q.owner = p.name)", SCHEMA, [])
check("a correlated name of the wrong type is an error", any("`pets.owner` is Int but `people.name` is String" in x for x in p), p)

p, shape = analyze("SELECT name, (SELECT COUNT(*) FROM pets q WHERE q.owner = p.id) AS n FROM people p", SCHEMA, [])
check("a scalar subquery in the select list is a column of its type", p == [] and shape[1] == ("n", "Int", True), (p, shape))

p, shape = analyze("SELECT name, (SELECT label FROM pets q WHERE q.owner = p.id) AS lbl FROM people p", SCHEMA, [])
check("a scalar subquery of text is a String column", p == [] and shape[1] == ("lbl", "String", True), (p, shape))

p, _ = analyze("SELECT name FROM people WHERE name = (SELECT owner FROM pets)", SCHEMA, [])
check("a scalar subquery is compared with its column type", any("the subquery is Int" in x for x in p), p)

p, _ = analyze("SELECT name FROM people WHERE id = (SELECT id, owner FROM pets)", SCHEMA, [])
check("a scalar subquery with two columns is an error", any("a scalar subquery must have one column" in x for x in p), p)

p, _ = analyze("SELECT name FROM people WHERE age = (SELECT age FROM people WHERE id = ?)", SCHEMA, ["String"])
check("a parameter inside a subquery is type-checked there", any("the `?` is String" in x for x in p), p)

check("a subquery is accepted by the checker", check_sql_text("SELECT name FROM people WHERE id IN (SELECT owner FROM pets)", SCHEMA) == [])
check("EXISTS is accepted by the checker",
      check_sql_text("SELECT name FROM people p WHERE EXISTS (SELECT id FROM pets q WHERE q.owner = p.id)", SCHEMA) == [])

# SQLite 3.35 functions and forms (CAST, GROUP_CONCAT, FILTER, GLOB, LIKE ESCAPE, IIF and the scalar functions)
from moxie.sqlcheck import FUNCTION_NAMES  # noqa: E402
from moxie.sqltypes import AGGREGATES, FUNCTIONS  # noqa: E402

check("the checker's name list covers every function the analyzer types",
      (FUNCTIONS | AGGREGATES | {"cast"}) <= FUNCTION_NAMES, sorted((FUNCTIONS | AGGREGATES | {"cast"}) - FUNCTION_NAMES))

p, _ = analyze("SELECT CAST(name AS BLOB) AS s FROM people", SCHEMA, [])
check("a CAST to an unknown type reports its message", any("CAST to BLOB is not in the accepted SQL subset" in x for x in p), p)

p, shape = analyze("SELECT CAST(score AS INTEGER) AS s FROM people", SCHEMA, [])
check("CAST to INTEGER is an Int column, nullable as its column is", p == [] and shape == [("s", "Int", True)], (p, shape))

p, shape = analyze("SELECT CAST(age AS TEXT) AS s FROM people", SCHEMA, [])
check("CAST to TEXT is a String column", p == [] and shape[0][1] == "String", (p, shape))

check("CAST is accepted by the checker", check_sql_text("SELECT CAST(score AS INTEGER) AS s FROM people", SCHEMA) == [])

p, shape = analyze("SELECT group_concat(name, ', ') AS names FROM people", SCHEMA, [])
check("GROUP_CONCAT with a separator is a nullable String", p == [] and shape == [("names", "String", True)], (p, shape))

p, shape = analyze("SELECT count(*) FILTER (WHERE score > 1) AS n FROM people", SCHEMA, [])
check("FILTER on an aggregate is an Int column", p == [] and shape == [("n", "Int", False)], (p, shape))

p, _ = analyze("SELECT count(*) FILTER (WHERE count(*) > 1) AS n FROM people", SCHEMA, [])
check("an aggregate inside FILTER is an error", any("is not allowed in this condition" in x for x in p), p)

p, _ = analyze("SELECT name FROM people WHERE name GLOB 'A*'", SCHEMA, [])
check("GLOB on text is fine", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE age GLOB 'A*'", SCHEMA, [])
check("GLOB on an Int column is an error", any("GLOB needs text" in x for x in p), p)

p, _ = analyze("SELECT name FROM people WHERE name LIKE 'a!%' ESCAPE '!'", SCHEMA, [])
check("LIKE with ESCAPE is fine", p == [], p)

p, _ = analyze("SELECT name FROM people WHERE name LIKE 'a%' ESCAPE age", SCHEMA, [])
check("an ESCAPE that is not text is an error", any("ESCAPE needs one character of text" in x for x in p), p)

p, shape = analyze("SELECT iif(age > 1, 'y', 'n') AS t FROM people", SCHEMA, [])
check("IIF takes a condition and gives its values' type", p == [] and shape == [("t", "String", False)], (p, shape))

p, _ = analyze("SELECT iif(age > 1, 'y', 1) AS t FROM people", SCHEMA, [])
check("IIF values of two types are an error", any("IIF needs values of one type" in x for x in p), p)

p, _ = analyze("SELECT abs(score, 1) AS n FROM people", SCHEMA, [])
check("ABS with two arguments says argument in the singular", any(x == "ABS takes 1 argument, and it has 2" for x in p), p)

p, shape = analyze("SELECT ifnull(name, 'x') AS n FROM people", SCHEMA, [])
check("IFNULL with a non-null fallback is not null", p == [] and shape == [("n", "String", False)], (p, shape))

p, shape = analyze("SELECT typeof(score) AS t, substr(name, 1, 2) AS s, replace(name, 'a', 'b') AS r FROM people", SCHEMA, [])
check("typeof, substr and replace are typed", p == [] and [c[1] for c in shape] == ["String", "String", "String"], (p, shape))

p, _ = analyze("SELECT nullif(name, 3) AS n FROM people", SCHEMA, [])
check("NULLIF of two types is an error", any("NULLIF needs values of one type" in x for x in p), p)

check("NULLS LAST after an ORDER BY item is accepted",
      check_sql_text("SELECT name FROM people ORDER BY age DESC NULLS LAST", SCHEMA) == [])
check("NULLS FIRST after a UNION's ORDER BY name is accepted",
      check_sql_text("SELECT name AS who FROM people UNION ALL SELECT name FROM people ORDER BY who NULLS FIRST", SCHEMA) == [])
check("NULLS before any ORDER BY is still a column name",
      any("`nulls`" in x for x in check_sql_text("SELECT nulls FROM people", SCHEMA)))
check("NULLS with a word other than FIRST or LAST is an error",
      check_sql_text("SELECT name FROM people ORDER BY age NULLS SOMETIMES", SCHEMA) != [])

p, shape = analyze("SELECT json_valid(name) AS ok, json_array_length(name) AS n FROM people", SCHEMA, [])
check("json_valid and json_array_length are Int columns", p == [] and [c[1] for c in shape] == ["Int", "Int"], (p, shape))

p, shape = analyze("SELECT json_object('a', age) AS j FROM people", SCHEMA, [])
check("json_object is a String column", p == [] and shape == [("j", "String", False)], (p, shape))

p, shape = analyze("SELECT json_extract(name, '$.a') AS v FROM people", SCHEMA, [])
check("json_extract is unchecked: its column has no checked type", p == [] and shape is None, (p, shape))

p, _ = analyze("SELECT json_set(name, '$.a') AS j FROM people", SCHEMA, [])
check("json_set with a path and no value is an arity error", any("JSON_SET takes 3 or more arguments" in x for x in p), p)

check("json_extract is accepted by the checker",
      check_sql_text("SELECT name FROM people WHERE json_valid(name) = 1 AND json_extract(name, '$.a') = 'x'", SCHEMA) == [])

check("json_each is refused by the checker", any("json_each" in x for x in check_sql_text("SELECT key FROM json_each(name)", SCHEMA)))
check("json_group_array is refused by the checker",
      any("json_group_array" in x for x in check_sql_text("SELECT json_group_array(name) AS j FROM people", SCHEMA)))

p, shape = analyze("SELECT sqrt(score) AS r FROM people", SCHEMA, [])
check("sqrt is a nullable Float column", p == [] and shape == [("r", "Float", True)], (p, shape))

p, shape = analyze("SELECT floor(age) AS f, floor(score) AS g FROM people", SCHEMA, [])
check("floor keeps its argument's type: Int for an Int, Float for a Float",
      p == [] and [c[1] for c in shape] == ["Int", "Float"], (p, shape))

p, shape = analyze("SELECT pi() AS p FROM people", SCHEMA, [])
check("pi is a Float that is never NULL", p == [] and shape == [("p", "Float", False)], (p, shape))

p, _ = analyze("SELECT sqrt(name) AS r FROM people", SCHEMA, [])
check("a math function on text is an error", any("SQRT needs numbers" in x for x in p), p)

p, _ = analyze("SELECT atan2(score) AS r FROM people", SCHEMA, [])
check("atan2 takes two arguments", any("ATAN2 takes 2 arguments" in x for x in p), p)

check("math functions are accepted by the checker",
      check_sql_text("SELECT log(2, age) AS l, mod(age, 3) AS m FROM people WHERE sqrt(score) > 1", SCHEMA) == [])

for stmt in ["CREATE TABLE logs (id INTEGER PRIMARY KEY, msg TEXT)", "DROP TABLE pets", "ALTER TABLE people ADD COLUMN email TEXT",
             "PRAGMA foreign_keys = ON", "ATTACH 'other.db' AS other", "DETACH other", "ANALYZE", "VACUUM", "REINDEX people",
             "EXPLAIN SELECT name FROM people"]:
    check(f"a statement outside queries is accepted: {stmt}", check_sql_text(stmt, SCHEMA) == [], check_sql_text(stmt, SCHEMA))

check("CREATE TABLE of a table that exists is refused by SQLite",
      any("already exists" in x for x in check_sql_text("CREATE TABLE people (id INTEGER)", SCHEMA)))
check("DROP TABLE of a table that does not exist is refused by SQLite",
      any("no such table" in x for x in check_sql_text("DROP TABLE nothere", SCHEMA)))
check("a syntax error in an ALTER is refused by SQLite",
      any("ends before it is complete" in x for x in check_sql_text("CREATE TABLE logs (id INTEGER PRIMARY KEY, msg TEXT", SCHEMA)))
for stmt in ["BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT s1", "RELEASE s1"]:
    check(f"a transaction statement is refused: {stmt}",
          any("moxie manages transactions" in x for x in check_sql_text(stmt, SCHEMA)), check_sql_text(stmt, SCHEMA))

p, shape = analyze("ALTER TABLE people ADD COLUMN email TEXT", SCHEMA, [])
check("a statement outside queries has no row shape", p == [] and shape is None, (p, shape))

p, shape = analyze("SELECT id FROM people INTERSECT SELECT owner FROM pets", SCHEMA, [])
check("INTERSECT of two Int columns is an Int column", p == [] and shape == [("id", "Int", False)], (p, shape))

p, shape = analyze("SELECT id AS k FROM people EXCEPT SELECT owner FROM pets ORDER BY k", SCHEMA, [])
check("EXCEPT takes its ORDER BY from the result's names", p == [] and shape == [("k", "Int", False)], (p, shape))

p, _ = analyze("SELECT name FROM people INTERSECT SELECT owner FROM pets", SCHEMA, [])
check("INTERSECT of a String and an Int column is an error",
      any("column 1 of a UNION, INTERSECT, or EXCEPT is String" in x for x in p), p)

p, _ = analyze("SELECT id, name FROM people INTERSECT SELECT owner FROM pets", SCHEMA, [])
check("INTERSECT with different column counts is an error",
      any("UNION, INTERSECT, and EXCEPT need the same number of columns" in x for x in p), p)

check("INTERSECT and EXCEPT are accepted by the checker",
      check_sql_text("SELECT id FROM people INTERSECT SELECT owner FROM pets EXCEPT SELECT id FROM people WHERE age > 1", SCHEMA) == [])

check("COLLATE, ISNULL, NOTNULL, and the CURRENT_ dates are accepted by the checker",
      check_sql_text("SELECT name COLLATE NOCASE AS n, CURRENT_TIMESTAMP AS t FROM people WHERE age ISNULL OR age NOTNULL "
                     "ORDER BY name COLLATE NOCASE", SCHEMA) == [])

p, shape = analyze("SELECT CURRENT_TIMESTAMP AS t, CURRENT_DATE AS d FROM people", SCHEMA, [])
check("CURRENT_TIMESTAMP and CURRENT_DATE are String columns that are never NULL",
      p == [] and shape == [("t", "String", False), ("d", "String", False)], (p, shape))

check("a BLOB literal is refused: moxie has no blob type",
      any("BLOB literal" in x for x in check_sql_text("SELECT x'00' AS b FROM people", SCHEMA)))

p, _ = analyze("INSERT INTO people (id, name, admin) SELECT id + 10, name, admin FROM people", SCHEMA, [])
check("an INSERT ... SELECT that shares column names with its target is not ambiguous", p == [], p)

p, _ = analyze("INSERT INTO pets (owner, label) SELECT id, name FROM people WHERE admin = TRUE", SCHEMA, [])
check("a correct INSERT ... SELECT has no problems", p == [], p)

p, _ = analyze("INSERT INTO people (id, name, admin) SELECT owner, label, owner FROM pets", SCHEMA, [])
check("an INSERT ... SELECT with a text column into a Bool column is an error",
      any("`people.admin` is Bool but the SELECT gives Int" in x for x in p), p)

p, _ = analyze("INSERT INTO people (id, name, admin) SELECT owner, label, owner FROM pets", SCHEMA, [])
check("an INSERT ... SELECT that may give NULL to a NOT NULL column is an error",
      any("the SELECT may give NULL to `people.name`" in x for x in p), p)

p, _ = analyze("INSERT INTO people (id, name, admin) SELECT owner FROM pets", SCHEMA, [])
check("an INSERT ... SELECT with too few columns is an error", any("the INSERT gives 1 value for 3 columns" in x for x in p), p)

p, shape = analyze("SELECT s.n FROM (SELECT name AS n FROM people) AS s", SCHEMA, [])
check("a derived table's columns are typed from its SELECT", p == [] and shape == [("n", "String", False)], (p, shape))

p, shape = analyze("SELECT s.n FROM (SELECT name AS n FROM people) s", SCHEMA, [])
check("a derived table's alias may leave out AS", p == [] and shape == [("n", "String", False)], (p, shape))

p, shape = analyze("SELECT s.id, p.label FROM (SELECT id FROM people WHERE age > ?) AS s JOIN pets AS p ON p.owner = s.id", SCHEMA, ["Int"])
check("a derived table with a parameter, joined to another table, is typed",
      p == [] and shape == [("id", "Int", False), ("label", "String", True)], (p, shape))

p, _ = analyze("SELECT s.id FROM (SELECT id FROM people WHERE age > ?) AS s", SCHEMA, ["String"])
check("a parameter inside a derived table is type-checked there", any("the `?` is String" in x for x in p), p)

p, _ = analyze("SELECT s.n FROM (SELECT name AS n FROM people) AS s WHERE s.n = 3", SCHEMA, [])
check("a derived column is compared with its own type", any("`s.n` is String" in x for x in p), p)

check("a column that a derived table does not have is an error",
      any("unknown column `zz` in table `s`" in x for x in check_sql_text("SELECT s.zz FROM (SELECT name AS n FROM people) AS s", SCHEMA)))

check("an unknown column inside a derived table is an error",
      any("nothere" in x for x in check_sql_text("SELECT x.n FROM (SELECT nothere AS n FROM people) AS x", SCHEMA)))

check("a derived table without a name is accepted, as SQLite accepts it, and its columns are checked",
      check_sql_text("SELECT name FROM (SELECT name FROM people)", SCHEMA) == [])

p, _ = analyze("SELECT x FROM (SELECT age AS x FROM people) WHERE x = 'a'", SCHEMA, [])
check("an unnamed derived table's columns are typed", len(p) == 1 and "is Int but the value `'a'` is String" in p[0], p)

check("an unknown column of an unnamed derived table is an error",
      any("unknown column `y`" in x for x in check_sql_text("SELECT y FROM (SELECT age AS x FROM people)", SCHEMA)))

p, _ = analyze("SELECT id FROM (SELECT id FROM people) JOIN (SELECT id FROM pets) ON 1 = 1", SCHEMA, [])
check("a name two tables share, where one is an unnamed derived table, is ambiguous, as in SQLite",
      len(p) == 1 and "ambiguous column `id`" in p[0] and "the unnamed subquery" in p[0], p)

check("a column list after a derived table's name is refused, as SQLite refuses it",
      any("does not accept a column list" in x for x in check_sql_text("SELECT t.k FROM (SELECT id AS k FROM people) AS t(k)", SCHEMA)))

check("REPLACE INTO is accepted, and checked as an INSERT",
      check_sql_text("REPLACE INTO people (id, name, admin) VALUES (1, 'a', TRUE)", SCHEMA) == []
      and any("`people.admin` is Bool" in x or "is Bool" in x for x in analyze("REPLACE INTO people (id, name, admin) VALUES (1, 'a', 1)", SCHEMA)[0]))
check("INSERT OR IGNORE, OR ABORT, and OR REPLACE are accepted",
      all(check_sql_text(q, SCHEMA) == [] for q in ["INSERT OR IGNORE INTO people (id, name, admin) VALUES (1, 'a', TRUE)",
                                                  "INSERT OR ABORT INTO pets (owner) VALUES (1)",
                                                  "INSERT OR REPLACE INTO people (id, name, admin) VALUES (1, 'a', TRUE)"]))
check("INSERT OR IGNORE accepts a NULL into a NOT NULL column, as SQLite skips that row",
      analyze("INSERT OR IGNORE INTO people (id, name, admin) VALUES (1, NULL, TRUE)", SCHEMA)[0] == [])
check("INSERT OR REPLACE still reports a NULL into a NOT NULL column, as SQLite aborts there",
      any("NULL is given for `people.name`" in x for x in analyze("INSERT OR REPLACE INTO people (id, name, admin) VALUES (1, NULL, TRUE)", SCHEMA)[0]))
check("INSERT OR IGNORE of a SELECT that gives NULL to a NOT NULL column is accepted",
      not any("may give NULL" in x for x in analyze("INSERT OR IGNORE INTO people (id, name, admin) SELECT owner, label, TRUE FROM pets", SCHEMA)[0]))

check("ON CONFLICT after INSERT ... SELECT with a WHERE is accepted",
      check_sql_text("INSERT INTO people (id, name, admin) SELECT id, name, admin FROM people WHERE true ON CONFLICT (id) DO NOTHING", SCHEMA) == []
      and analyze("INSERT INTO people (id, name, admin) SELECT id, name, admin FROM people WHERE true ON CONFLICT (id) DO UPDATE SET name = excluded.name", SCHEMA)[0] == [])
check("ON CONFLICT after INSERT ... SELECT without a WHERE is refused, as SQLite requires a WHERE",
      any("needs a WHERE clause" in x for x in check_sql_text("INSERT INTO people (id, name, admin) SELECT id + 10, name, admin FROM people ON CONFLICT (id) DO NOTHING", SCHEMA)))
check("ON CONFLICT after INSERT ... SELECT checks its DO UPDATE types",
      any("excluded" in x and "is String but `people.age` is Int" in x
          for x in analyze("INSERT INTO people (id, name, admin) SELECT id, name, admin FROM people WHERE true ON CONFLICT (id) DO UPDATE SET age = excluded.name", SCHEMA)[0]))

check("the 3.35 functions are accepted by the checker",
      check_sql_text("SELECT name FROM people WHERE name GLOB 'A*' AND iif(age > 1, 1, 0) = 1 AND typeof(score) = 'real'", SCHEMA) == [])

# a WITH clause inside a subquery, or in front of a data change's SELECT
p, _ = analyze("SELECT id FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c)", SCHEMA, [])
check("a WITH clause inside an IN subquery names its CTE", p == [] and check_sql_text(
    "SELECT id FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c)", SCHEMA) == [], p)

p, _ = analyze("SELECT id FROM people WHERE name IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c)", SCHEMA, [])
check("a CTE inside a subquery is typed: a String column against its Int column is an error",
      len(p) == 1 and "is Int" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets WHERE label = 1) SELECT owner FROM c)", SCHEMA, [])
check("the body of a CTE inside a subquery is typed too", len(p) == 1 and "`pets.label` is String" in p[0], p)

p, _ = analyze("WITH base AS (SELECT id FROM people) SELECT id FROM base WHERE id IN (WITH c AS (SELECT id FROM base) SELECT id FROM c)", SCHEMA, [])
check("a CTE inside a subquery can use a CTE of the statement's WITH", p == [], p)

p, _ = analyze("DELETE FROM pets WHERE owner IN (WITH c AS (SELECT id FROM people) SELECT id FROM c WHERE id = 'x')", SCHEMA, [])
check("a CTE inside a DELETE's WHERE is typed", len(p) == 1 and "`c.id` is Int" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets WHERE label = ?) SELECT owner FROM c)", SCHEMA, ["Int"])
check("a ? inside a CTE in a subquery is typed like any other ?",
      len(p) == 1 and "`pets.label` is String" in p[0], p)

p, _ = analyze("SELECT id FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets WHERE label = ?) SELECT owner FROM c)", SCHEMA, ["String"])
check("a ? of the right type inside a CTE in a subquery has no problem", p == [], p)

p, _ = analyze("SELECT id FROM (WITH c AS (SELECT id FROM people) SELECT id FROM c) JOIN c ON 1 = 1", SCHEMA, [])
check("a CTE used outside the subquery that defines it is an unknown table, as SQLite reports it",
      any("unknown table `c`" in x for x in check_sql_text(
          "SELECT id FROM (WITH c AS (SELECT id FROM people) SELECT id FROM c) JOIN c ON 1 = 1", SCHEMA)))

p, _ = analyze("SELECT id FROM people WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c) AND id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c)", SCHEMA, [])
check("two sibling subqueries may each name a CTE c, as SQLite allows", p == [], p)

p, _ = analyze("WITH c AS (SELECT id FROM people) SELECT id FROM c WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c)", SCHEMA, [])
check("a CTE in a subquery shadows the statement's CTE of the same name, as SQLite does", p == [], p)

p, _ = analyze("WITH c AS (SELECT id FROM people) SELECT id FROM c WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT owner FROM c) AND id = 'x'", SCHEMA, [])
check("after a shadowing subquery, the outer c is still the statement's CTE and is typed",
      len(p) == 1 and "`c.id` is Int" in p[0], p)

p, _ = analyze("WITH c AS (SELECT id FROM people) SELECT id FROM c WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT name FROM c)", SCHEMA, [])
check("inside a shadowing subquery, the inner c is the subquery's own CTE",
      any("name" in x for x in check_sql_text(
          "WITH c AS (SELECT id FROM people) SELECT id FROM c WHERE id IN (WITH c AS (SELECT owner FROM pets) SELECT name FROM c)", SCHEMA)))

# window functions: OVER, PARTITION BY, ORDER BY, frames, the WINDOW clause, and FILTER with an aggregate
def _types(sql):
    p, shape = analyze(sql, SCHEMA, [])
    return p, shape

p, shape = _types("SELECT id, row_number() OVER (ORDER BY id) AS n FROM people")
check("row_number is an Int that is never NULL", p == [] and shape[1] == ("n", "Int", False), (p, shape))

p, shape = _types("SELECT name, lag(name) OVER (ORDER BY id) AS prev FROM people")
check("lag gives its argument's type and may be NULL", p == [] and shape[1] == ("prev", "String", True), (p, shape))

p, shape = _types("SELECT id, percent_rank() OVER (ORDER BY id) AS p FROM people")
check("percent_rank is a Float that is never NULL", p == [] and shape[1] == ("p", "Float", False), (p, shape))

p, shape = _types("SELECT id, count(*) OVER () AS c FROM people")
check("count(*) over a window is an Int that is never NULL", p == [] and shape[1] == ("c", "Int", False), (p, shape))

p, shape = _types("SELECT id, sum(age) OVER w AS total FROM people WINDOW w AS (ORDER BY id)")
check("a named window of a WINDOW clause is accepted, and sum over it may be NULL",
      p == [] and shape[1] == ("total", "Int", True), (p, shape))

p, _ = _types("SELECT id, ntile('x') OVER (ORDER BY id) AS q FROM people")
check("ntile takes a whole number", len(p) == 1 and "NTILE needs a whole number" in p[0], p)

p, _ = _types("SELECT id, lag(name, 1, 3) OVER (ORDER BY id) AS q FROM people")
check("lag's default must fit its value", len(p) == 1 and "LAG's default" in p[0], p)

p, _ = _types("SELECT id, sum(age) OVER (ORDER BY id ROWS 'x' PRECEDING) AS s FROM people")
check("a frame offset must be a whole number", len(p) == 1 and "whole number" in p[0], p)

p, _ = _types("SELECT id, sum(age) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED FOLLOWING AND CURRENT ROW) AS s FROM people")
check("a frame cannot start at UNBOUNDED FOLLOWING", len(p) == 1 and "UNBOUNDED FOLLOWING" in p[0], p)

for sql, why in [
    ("SELECT id, row_number() FROM people", "a window function needs OVER"),
    ("SELECT id FROM people WHERE row_number() OVER () = 1", "a window function may not be in WHERE"),
    ("SELECT name FROM people GROUP BY name HAVING row_number() OVER () = 1", "a window function may not be in HAVING"),
    ("SELECT id, sum(age) OVER (RANGE 1 PRECEDING) AS s FROM people", "a RANGE offset needs an ORDER BY expression"),
    ("SELECT id, sum(age) OVER nope AS s FROM people", "a named window must be defined"),
    ("SELECT id, sum(age) OVER (ORDER BY zzz) AS s FROM people WINDOW w AS (ORDER BY id)", "an unknown column in a window is refused"),
]:
    problems = check_sql_text(sql, SCHEMA)
    check(why, len(problems) >= 1, (sql, problems))

for sql in [
    "SELECT id, row_number() OVER (ORDER BY id DESC NULLS LAST) AS n FROM people ORDER BY row_number() OVER ()",
    "SELECT id, sum(age) OVER (PARTITION BY admin ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW EXCLUDE NO OTHERS) AS s FROM people",
    "SELECT id, sum(age) OVER w2 FROM people WINDOW base AS (PARTITION BY admin), w2 AS (base ORDER BY name)",
    "SELECT id, count(*) FILTER (WHERE age > 1) OVER () AS c FROM people",
    "SELECT id, sum(age) OVER (ORDER BY id GROUPS BETWEEN 1 PRECEDING AND CURRENT ROW) AS s FROM people",
    "SELECT id FROM people WHERE id IN (SELECT owner FROM pets) ORDER BY id",
]:
    check("a valid window statement has no problem: " + sql[:50], check_sql_text(sql, SCHEMA) == [], check_sql_text(sql, SCHEMA))

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
