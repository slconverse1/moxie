---
layout: default
learn: true
title: "Lists · Moxie Mixer’s Guide"
---
# 23. Lists

In the Spec: [Collections](../spec.html#s8), [Memory model: the `strings` and `temps` stacks, resets, and the heap](../spec.html#s3)
{: .specref}

A `List` holds a sequence of values of one type. It is the collection you will use most. Moxie has two ways to build one, `List(...)` and `DLList(...)`, and the second gives the list a focus.
## Two constructors

`List(...)` builds one. The elements must all have the same type, and the compiler works out the list's type from them:

```moxie
primes =
  List
    2
    3
    5
    7
    11

names =
  List
    "Ann"
    "Bo"
    "Cy"

println(primes)
println(names)
println(len(primes))
println(is_empty(primes))
```
**Output:**

```
List(2, 3, 5, 7, 11)
List("Ann", "Bo", "Cy")
5
false
```

`primes` is a `List[Int]` and `names` is a `List[String]`. A list that mixes types is a compile error; the [lesson on unions](18-types-of-types.html) shows how to say "an `Int` or a `String`" on purpose.

`DLList(...)` builds the other kind of list. It takes the same arguments in the same forms, and it is a `List`:

```moxie
xs = DLList(1, 2, 3, 4)

println(xs)
println(xs(2))
```
**Output:**

```
List(1, 2, 3, 4)
3
```

A `DLList` is a `List`. A function that takes a `List` takes a `DLList`, and every List operation in this lesson works on it. What sets it apart is the *focus*: the element the list is standing on. A `List` has no focus, and a `DLList` has one, which is the first element when it is built. The focus gets its own section below.

A list in most languages is one thing. Moxie has two constructors that build the same kind of value, and the `DLList` is what sets Moxie's lists apart from the lists of most other languages: a position that is always there, to step from and edit at.

## Reading elements

An element is read by its position in parentheses, counting from 0. A range in parentheses gives a slice:

```moxie
xs = List(10, 20, 30, 40, 50)

println(xs(0))
println(xs(4))
println(xs(1..3))
println(xs(3..))
println(xs(..<2))
```
**Output:**

```
10
50
List(20, 30, 40)
List(40, 50)
List(10, 20)
```

A position past the end *aborts* the program, because that is a bug, not a condition to handle. When the position might be wrong, `get` gives a `Result` instead, and `first` and `last` do too, since an empty list has neither:

```moxie
xs = List(10, 20, 30)

println(get(xs, 1))
println(get(xs, 7))
println(first(xs))
println(last(xs))
println(first(List[Int]()))
```
**Output:**

```
Ok(20)
Err(Error(code: 4, message: "no such element"))
Ok(10)
Ok(30)
Err(Error(code: 4, message: "empty"))
```

## The focus of a DLList

A doubly-linked list is a chain of nodes where each node points to the one before it and the one after it. From any node you can step either way, and you can insert or remove at the place you are standing without searching from the start. A Moxie value is never changed in place, so a node can't be re-linked the usual way. Moxie's `DLList` keeps the elements to the left of a *focus* (the element you're on) and the elements to the right, and every operation gives back a new `DLList`. The old one is still there to go back to.

### Reading the focus

The first element is the focus when a `DLList` is built. `focus` reads it, and it returns a `Result` because an empty `DLList` has no focus:

```moxie
fn show_focus(r Result[Int, Error]) String
  when r
    Ok(a) -> "focus ${a}"
    Err(e) -> "failed: ${e.message}"

println(show_focus(focus(DLList(1, 2, 3, 4))))
println(show_focus(focus(DLList[Int][2]())))
```
**Output:**

```
focus 1
failed: the DLList is empty, so it has no focus
```

### Moving

A move can fail at an end of the list, so each one returns a `Result`. `move_right` makes the element on the right the focus, and `move_left` makes the element on the left the focus:

```moxie
fn show_focus(r Result[Int, Error]) String
  when r
    Ok(a) -> "focus ${a}"
    Err(e) -> "failed: ${e.message}"

fn show_moved(r Result[DLList[Int], Error]) String
  when r
    Ok(a) -> show_focus(focus(a))
    Err(e) -> "failed: ${e.message}"

fn three_right(xs DLList[Int]) Result[DLList[Int], Error]
  when move_right(xs)
    Ok(a) -> when move_right(a)
      Ok(b) -> move_right(b)
      Err(e) -> Err(e)

    Err(e) -> Err(e)

xs = DLList[Int][4](1, 2, 3)

println(show_moved(move_right(xs)))
println(show_moved(move_left(xs)))
println(show_moved(three_right(xs)))
```
**Output:**

```
focus 2
failed: already at the left end
failed: already at the right end
```

The third line moves right three times from the first element. There are only two elements to the right of it, so the third move fails, as the end should. Moves change only the focus. The elements stay in the same order, so `move_right(xs)` still prints as `List(1, 2, 3)`.

### Editing at the focus

`replace_focus` puts a new value in the focus's place. `insert_before` and `insert_after` add an element on either side of the focus, and the focus stays on the same element. `remove_focus` takes the focused element out and gives it back with the rest. The focus moves to the element on its right if there is one, and otherwise to the one on its left:

```moxie
xs = DLList[Int][5](1, 2, 3)

when replace_focus(xs, 10)
  Ok(a) -> println(a)
  Err(e) -> println(e.message)

when insert_before(xs, 0)
  Ok(a) -> println(a)
  Err(e) -> println(e.message)

when insert_after(xs, 7)
  Ok(a) -> println(a)
  Err(e) -> println(e.message)

when remove_focus(xs)
  Ok(t) -> println(t)
  Err(e) -> println(e.message)
```
**Output:**

```
List(10, 2, 3)
List(0, 1, 2, 3)
List(1, 7, 2, 3)
(1, List(2, 3))
```

The old `xs` is still `List(1, 2, 3)` after each edit, because each operation gives back a new `DLList`.

Each of these needs room for one more element. A `DLList` built from a literal is full at its own length, so `insert_before` and `insert_after` fail on `DLList(1, 2, 3)`. That is the same as a `List` literal, and it is why these examples write the capacity with `[5]`.

### Operations keep the DLList

Every operation on a `DLList` that makes a new list gives a `DLList` back, not a plain `List`: `+`, `*`, `set`, `remove` and `remove_at`. The focus stays on the same element. If that element is removed, the focus moves to its right neighbour, or to its left neighbour at the right end, as `remove_focus` does:

```moxie
fn focus_text(xs DLList[Int]) String
  when focus(xs)
    Ok(a) -> "focus ${a}"
    Err(e) -> "no focus"

xs = DLList(1, 2, 3)

println(focus_text(remove_at(xs, 0)))
println(focus_text(set(xs, 1, 9)))
println(focus_text(xs + 4))
```
**Output:**

```
focus 2
focus 1
focus 1
```

Streams are the exception. `reverse`, `sort`, `take` and `drop` give a stream, and `collect()` gives a `List`.

### Walking to the end

Because a move reports failure at the end, a recursive function can keep moving until it stops:

```moxie
fn to_end(xs DLList[Int]) DLList[Int]
  when move_right(xs)
    Ok(next) -> to_end(next)
    Err(_) -> xs

end = to_end(DLList(1, 2, 3, 4))

println(end)

when focus(end)
  Ok(a) -> println(a)
  Err(e) -> println(e.message)
```
**Output:**

```
List(1, 2, 3, 4)
4
```

### The cost

Moxie's lists are never changed in place, so a move or an edit builds a new list of the side it touches, and costs as much as that side is long. Reading the whole sequence, for example by indexing, joins the two sides into one list first. A `DLList` suits a list whose old positions must stay valid, such as an undo history or an editor's selection, and a list of modest size. For a long sequence read by position, a `List` is the better fit.


## Lists never change

Like every moxie value, a list is never changed in place. `+` makes a new list with an element or another list added, and `*` repeats. `remove` and `remove_at` make a new list without something:

```moxie
base = List(10, 20, 30)
longer = base + 40
combined = longer + List(50, 60)

println(base)
println(combined)
println(remove(combined, 30))
println(remove_at(combined, 1))
println(List(1, 2) * 2)
```
**Output:**

```
List(10, 20, 30)
List(10, 20, 30, 40, 50, 60)
List(10, 20, 40, 50, 60)
List(10, 30, 40, 50, 60)
List(1, 2, 1, 2)
```

`base` is still `List(10, 20, 30)` after all that. Because nothing is shared and mutable, you never wonder who else is holding the list.

To "change" an element, make a new list with the change, with `name(position) = value`. This rebinds the name to a modified copy:

```moxie
xs = List(10, 20, 30)
ys = xs
ys(0) = 99

println(ys)
println(xs)
```
**Output:**

```
List(99, 20, 30)
List(10, 20, 30)
```

There is no `push` or `append`. To add to a list in a loop, start the loop's copy with `in`, rebind it with `+`, and give it back with `else`:

```moxie
fn squaresUpTo(n Int) List[Int]
  squares = List[Int]()
  result = for k in 1..n
    in squares
    squares += List(k * k)
  else
    squares
  result

println(squaresUpTo(5))
```
**Output:**

```
List(1, 4, 9, 16, 25)
```

`List[Int]()` is an empty list of integers. (Often a [comprehension](../fp.html#comprehension) or `map` is a better way to build a list, below.)

Each `+` copies the list, so a loop that adds one element at a time does work that grows with the square of its length. For a long list, build it in one pass instead: a comprehension, or a `map` followed by `collect()`, makes the list from the source in a single step.

**With GC off.**

With GC off, a list has a *capacity*, the room reserved for its elements. A list made from a literal grows to fit what `+` and `*` produce. A list whose capacity you wrote keeps it, and aborts when `+` or `*` would go past it, even if it is full at its own length; `List[Int][2](1, 2) + 3` is an error. That is how moxie keeps memory use predictable. Write the capacity in brackets after the type, as in `List[Int][100]()`.

**With GC on.**

With GC on, a list grows as needed and has no size in its type. A capacity is only an optional hint, as in `List[Int][100]()`, which reserves room and changes nothing else. `+`, `set`, and `remove` build a new version that shares most of its storage with the old one, so each costs O(log n) rather than a copy of the whole list.


## Looping and testing membership

```moxie
xs = List("a", "b", "c")
for x in xs
  println(x)

println("b" in xs)
println("z" in xs)
println("z" not in xs)
```
**Output:**

```
a
b
c
true
false
true
```

## Transforming a list

`map` applies a function to each element, `filter` keeps the elements that pass a test, and `sum`, `max`, `count` and `reduce` boil a list down to one value. These are *stream* operations, joined with the pipe `|>` and ended with `collect()` when you want a list back. The [lesson on streams](21-streams-and-pipelines.html) explains them fully; here is the shape:

```moxie
xs = List(1, 2, 3, 4, 5, 6)

println(xs |> map(_ * 10) |> collect())
println(xs |> filter(_ % 2 == 0) |> collect())
println(xs |> sum())
println(max(xs))
println(xs |> reduce(1, _1 * _2))
println(xs |> sort() |> reverse() |> collect())
```
**Output:**

```
List(10, 20, 30, 40, 50, 60)
List(2, 4, 6)
21
Ok(6)
720
List(6, 5, 4, 3, 2, 1)
```

`max` and `first` give a `Result` (an empty list has no maximum), which the output shows as `Ok(6)`. Using the dot form, `xs.map(...).filter(...).collect()` reads the same way and means the same thing.

## Building a list with a comprehension

A *comprehension* builds a list from a loop-shaped description:

```moxie
println(List(i * i for i in 1..6))
println(List(n for n in 1..20 if n % 3 == 0))
```
**Output:**

```
List(1, 4, 9, 16, 25, 36)
List(3, 6, 9, 12, 15, 18)
```

Nested loops use the block form, `for` with `yield`, which gives a stream, so `collect()` turns it into a list. Each line before `yield` draws from a source, and `yield` says what each combination produces (the [lesson on `for` comprehensions](38-for-comprehensions.html) returns to this):

```moxie
sums = for
  a in List(1, 2)
  b in List(10, 20)
  yield a + b

println(sums |> collect())
```
**Output:**

```
List(11, 21, 12, 22)
```

## Lists of lists

Elements can be lists, which gives rows and columns. The element type is written `List[List[Int]]`:

```moxie
grid = List(List(1, 2, 3), List(4, 5, 6))

println(grid(1)(2))

for row in grid
  println(row |> sum())
```
**Output:**

```
6
6
15
```

When the grid is a real rectangle, the [lesson on arrays](16-arrays.html) shows a type that knows its shape.

## Taking a list apart with a pattern

A list pattern names the first element and the rest, and is the foundation of [recursion](../fp.html#recursion) over lists:

```moxie
fn describe(xs List[Int]) String
  when xs
    List() -> "empty"
    List(x) -> "just $x"
    List(first, rest*) -> "$first and ${len(rest)} more"

println(describe(List()))
println(describe(List(7)))
println(describe(List(7, 8, 9)))
```
**Output:**

```
empty
just 7
7 and 2 more
```

---

[← Missing values and failures: Option and Result](14-missing-and-failed.html) · [Contents](./) · [Arrays and grids →](16-arrays.html)
