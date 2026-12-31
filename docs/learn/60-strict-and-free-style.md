---
layout: default
learn: true
title: "Strict and free style · Moxie Mixer’s Guide"
---
# 4. Strict and free style

In the Spec: [Functions](../spec.html#s10)
{: .specref}

[Running moxie](01-run.html) writes calls in strict style. This lesson covers the two styles for calls, collections, and declarations, and when each one reads best.

Long declarations, calls, and collections can be written in one of two styles. **Strict style** puts a list on one line, inside parentheses, with commas between the items: `println(scale(area(2, 3), 10))`. **Free style** has no brackets and no commas. Each item goes on its own line, indented under the name it belongs to.

Free style gets rid of all those darn parentheses. Every nested call normally needs a pair of them, and the pairs have to match, but in free style the indentation does that job instead. Here is a nested call with no parentheses at all:

```moxie
fn area(w Int, h Int) Int
  w * h

fn scale(n Int, k Int) Int
  n * k

println
  scale
    area
      2
      3
    10
```
**Output:**

```
60
```

In strict style the same line needs three pairs of parentheses to match. Free style needs none.

You can mix the two styles, even in a single expression:

```moxie
fn add3(x Int, y Int, z Int) Int
  x + y + z

fn f(a Int, b Int) Int
  a * 10 + b

println
  add3
    f(1, 2)
    4
    5
```
**Output:**

```
21
```

Free style can be used in four places:

- **Calls.** The name stands alone, and each argument is indented under it. Named arguments work the same way.
- **Collections.** `List`, `Array`, `Set`, `Dict`, and tuples all have a free style. Here is a list of three lists:

```moxie
groups =
  List
    List
      1
      2

    List
      3
      4

    List
      5

println(groups)
```
**Output:**

```
List(List(1, 2), List(3, 4), List(5))
```

  Tuples are collections too, so a tuple's constructor takes free style. With named fields, each line is `name: value`:

```moxie
tuple Point deriving show
  x Int
  y Int

p =
  Point
    x: 1
    y: 2

println(p)
```

**Output:**

**Output:**

```
Point(x: 1, y: 2)
```

A spread works in free style too. `p*` brings in the old fields, and the lines after it replace them:

```moxie
tuple Point deriving show
  x Int
  y Int

p = Point(1, 2)
q =
  Point
    p*
    y: 9

println(q)
```

**Output:**

**Output:**

```
Point(x: 1, y: 9)
```

- **Declarations.** A declaration keeps one pair of parentheses around its parameters, with one parameter to a line, and its return type after the closing `)`:

```moxie
fn box_volume(
  w Int
  h Int
  d Int
) Int
  w * h * d

println(box_volume(2, 3, 4))
```
**Output:**

```
24
```

- **Enum cases.** An enum is not a collection, so it gets its own place: the case name stands alone, and each named field goes on its own line as `name: value`:

```moxie
enum Shape deriving show
  Circle
    r Int
  Rect
    w Int
    h Int

shape =
  Rect
    w: 3
    h: 4

println(shape)
```

**Output:**

**Output:**

```
Rect(w: 3, h: 4)
```

Declarations work the same way: a case's fields go on indented lines under its name, one field to a line:

```moxie
enum Shape deriving show
  Circle
    r Int
  Rect
    w Int
    h Int

println(Rect(3, 4))
```

**Output:**

**Output:**

```
Rect(w: 3, h: 4)
```

Free style does not apply everywhere. A call with no arguments keeps its parentheses (`pair()`), because a bare name is a value. A `Bin(...)` pattern keeps its brackets. A call with a placeholder argument, such as `_ + 1`, stays strict, because the placeholder has to sit inside the call's parentheses. A trailing function is always strict, with its arguments in parentheses. A call with one or two arguments, such as `add(4, 1)`, is usually written in strict style.

## The left-margin style

Strict and free style are two ways to write the same program. Free style follows one rule, which we call the left-margin style, and it is our recommended version of free style. A keyword block starts at the left margin of the code it belongs to, and the code under it goes one level down. The left margin of an `fn` begins two spaces to the right of the column the `fn` begins in. So a reader sees the shape of the program along its left margin.

Here the `fn` begins in column 0, so its keyword block, the `if`, starts at column 2:

```moxie
fn sign(n Int) String
  if n < 0
    "negative"
  elif n == 0
    "zero"
  else
    "positive"

println(sign(-3))
println(sign(0))
println(sign(5))
```
**Output:**

```
negative
zero
positive
```

This is why `r =` has its block on the next line, with the keyword at the margin:

```moxie
n = 2

r =
  when n
    1 -> 2
  else 3

println(r)
```
**Output:**

```
3
```

A pipeline into a `seq` follows the same rule. The `seq` keyword starts its own line, and its arms sit under it:

```moxie
fn is_big(n Int) Bool
  n > 100

fn halve(n Int) Int
  n / 2

fn neg(n Int) Int
  0 - n

a = 500 |>
seq
  is_big -> halve()
else neg()

println(a)
```
**Output:**

```
250
```

Aligning a block with wherever it happens to sit would start blocks at different columns and push the code toward the right margin. The left-margin style keeps every block's keyword in one column.

---

[← Indentation](81-indentation.html) · [Contents](./) · [Values and names →](03-values-and-names.html)
