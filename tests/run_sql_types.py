"""Column types for sql blocks (SQL plan step 2): parameter comparisons, LIKE, SUM, result shape."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from moxie.sqlcheck import parse_schema_text  # noqa: E402
from moxie.sqltypes import analyze  # noqa: E402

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
check("UNION is rejected by the checker",
      any("UNION is not in the accepted SQL subset" in x for x in check_sql_text("SELECT name FROM people UNION SELECT name FROM people", SCHEMA)))
check("a subquery is rejected by the checker",
      any("a subquery is not in the accepted SQL subset" in x for x in check_sql_text("SELECT name FROM people WHERE id IN (SELECT id FROM pets)", SCHEMA)))
check("an INSERT's table name followed by its column list is not a function",
      check_sql_text("INSERT INTO people (name, age, admin) VALUES (?, ?, ?)", SCHEMA) == [])

if failures:
    print(f"{failures} failed")
    sys.exit(1)
print("all passed")
