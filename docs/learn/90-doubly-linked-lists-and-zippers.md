---
layout: default
learn: true
title: "Doubly-linked lists and zippers · Moxie Mixer’s Guide"
---
# 25. Doubly-linked lists and zippers

In the Spec: [Collections](../spec.html#s8)
{: .specref}

A doubly-linked list is a chain of nodes where each node points to the one before it and the one after it. From any node you can step either way, and you can insert or remove at the place you are standing without searching from the start. A Moxie value is never changed in place, so a node can't be re-linked the usual way. A *zipper* gets the same moves another way: it splits the list at the place you're standing into three parts, the elements to the left, the focus (the element you're on), and the elements to the right. Every move builds a new zipper, and the old one is still there to go back to.

## The shape of a zipper

```moxie
tuple Zipper(left List[Int], focus Int, right List[Int]) deriving show

z = Zipper(List[Int](), 1, List(2, 3, 4))
println(z)
```
**Output:**

```
Zipper(left: List(), focus: 1, right: List(2, 3, 4))
```

`left` holds the elements before the focus with the nearest one first, so the list `1, 2, 3, 4` with the focus on `1` has nothing on its left and `2, 3, 4` on its right. Put the focus on `3` and `left` becomes `2, 1`.

## Moving

A move can fail at an end of the list, so each one returns a `Result`. Moving right makes the first element of `right` the focus, and puts the old focus at the front of `left`. Moving left does the reverse:

```moxie
tuple Zipper(left List[Int], focus Int, right List[Int]) deriving show

fn move_right(z Zipper) Result[Zipper, Error]
  if is_empty(z.right)
    fail(1, "already at the right end")
  else
    Ok(Zipper(List(z.focus) + z.left, z.right(0), z.right(1..)))

fn move_left(z Zipper) Result[Zipper, Error]
  if is_empty(z.left)
    fail(2, "already at the left end")
  else
    Ok(Zipper(z.left(1..), z.left(0), List(z.focus) + z.right))

fn describe(r Result[Zipper, Error]) String
  when r
    Ok(a) -> "focus ${a.focus}, left ${a.left}, right ${a.right}"
    Err(e) -> "failed: ${e.message}"

z = Zipper(List[Int](), 1, List(2, 3))
println(describe(move_right(z)))
println(describe(move_left(z)))
```
**Output:**

```
focus 2, left List(1), right List(3)
failed: already at the left end
```

The `right` list shrinks from the front, so `z.right(1..)` is the list without its first element. When that is empty, the next move right fails, as the end should.

## Editing at the focus

Changing the focus, or adding an element after it, needs no walk, since the focus is a field of its own:

```moxie
tuple Zipper(left List[Int], focus Int, right List[Int]) deriving show

fn replace(z Zipper, v Int) Zipper
  Zipper(z.left, v, z.right)

fn insert_after(z Zipper, v Int) Zipper
  Zipper(z.left, z.focus, List(v) + z.right)

z = Zipper(List(1), 2, List(3))
println(replace(z, 20))
println(insert_after(z, 25))
```
**Output:**

```
Zipper(left: List(1), focus: 20, right: List(3))
Zipper(left: List(1), focus: 2, right: List(25, 3))
```

The old zipper `z` is still the same after each edit, because each function gives back a new one.

## Reading the whole list

`to_list` puts the three parts back in order. `reverse` gives the left side nearest-first in reverse, so `collect` turns it into a list before the parts are joined:

```moxie
tuple Zipper(left List[Int], focus Int, right List[Int]) deriving show

fn to_list(z Zipper) List[Int]
  collect(reverse(z.left)) + List(z.focus) + z.right

println(to_list(Zipper(List(2, 1), 3, List(4, 5))))
```
**Output:**

```
List(1, 2, 3, 4, 5)
```

## Walking to the end

Because a move reports failure at the end, a recursive function can keep moving until it stops:

```moxie
tuple Zipper(left List[Int], focus Int, right List[Int]) deriving show

fn move_right(z Zipper) Result[Zipper, Error]
  if is_empty(z.right)
    fail(1, "already at the right end")
  else
    Ok(Zipper(List(z.focus) + z.left, z.right(0), z.right(1..)))

fn to_end(z Zipper) Zipper
  when move_right(z)
    Ok(next) -> to_end(next)
    Err(_) -> z

end = to_end(Zipper(List[Int](), 1, List(2, 3, 4)))
println(end.focus)
println(end.left)
```
**Output:**

```
4
List(3, 2, 1)
```

## The cost

Moxie's lists are never changed in place, and `+` makes a new list. So a move copies the side it adds to, and costs as much as that side is long. A zipper suits a list whose old positions must stay valid, such as an undo history or an editor's selection, and a list of modest size. For a long sequence you change at both ends, a `List` read by position, or a `Dict` keyed by position, is usually the better fit.

---

[← Arrays and grids](16-arrays.html) · [Contents](./) · [In-place algorithms: `mutable` blocks →](56-mutable-blocks.html)
