---
layout: default
dialect: gc
learn: true
title: "Algebraic data types · Moxie/gc Mixer’s Guide"
---
# 79. Algebraic data types

In the Spec: [6. Tuples, enums, aliases, unions](../spec.html#s6)
{: .specref}

"Algebraic data type" and "abstract data type" sound alike, and they mean different things. An **algebraic data type** is a type built from other types by two operations: combining them, and choosing one of them. An **abstract data type** is a type that you know only by the operations on it, and whose representation is hidden. This lesson is about the first kind, and then the second.

## Product types: combining

A tuple combines values. A `Pair` holds an `Int` and a `String`, so it has a field for each, side by side:

```moxie
tuple Pair(first Int, second String)

p = Pair(1, "x")
println(p.second)
```
**Output:**

```
x
```

A tuple is a *product* type. If `Bool` has two values, then a pair of two `Bool`s has 2 × 2 = 4 values, one for each combination of its fields.

## Sum types: choosing

An enum chooses one of several cases. A `Shape` is a circle or a rectangle, and each case carries its own fields:

```moxie
enum Shape
  Circle(radius Double)
  Rect(w Double, h Double)

fn area(s Shape) Double
  when s
    Circle(r) -> 3.0 * r * r
    Rect(w, h) -> w * h

println(area(Circle(radius: 2.0)))
println(area(Rect(w: 2.0, h: 3.0)))
```
**Output:**

```
12.0
6.0
```

An enum is a *sum* type. Its values are the cases added together: a `Shape` has every circle and every rectangle. If `Bool` is the sum of two cases with no fields, then `Bool` has 1 + 1 = 2 values.

A union, `Int | String`, is also a sum type. An enum names its cases and can hold a fixed set of payloads; a union lists existing types. Use an enum when the cases belong to one idea, and a union when several existing types are just being grouped.

Product and sum types are the **algebraic data types**. Every type you need can be built from these two operations, together with recursion.

## Recursive types

A type can refer to itself. A tree is a leaf, or a node with two subtrees. In an enum, a case may carry its own type:

```moxie
enum Tree
  Leaf
  Node(left Tree, value Int, right Tree)

fn total(t Tree) Int
  when t
    Leaf -> 0
    Node(l, v, r) -> total(l) + v + total(r)

t = Node(Node(Leaf, 1, Leaf), 2, Node(Leaf, 3, Leaf))
println(total(t))
```
**Output:**

```
6
```

Every recursive type needs a case that stops the recursion, here `Leaf`. A tuple can refer to itself too, as long as it has an alternative that ends the chain. Here the end of the list is `()`:

```moxie
tuple Cell(value Int, next Cell | ())

fn total(c Cell) Int
  when c
    Cell(v, ()) -> v
    Cell(v, n) -> v + total(n)

println(total(Cell(1, Cell(2, Cell(3, ())))))
```
**Output:**

```
6
```

Without a case that ends the recursion, no value of the type could ever be built.

## Covering every case

A `when` over a sum type must cover every case, so a new case can't be forgotten silently. If `area` above left out `Rect`, the program would not compile:

```moxie
enum Shape
  Circle(radius Double)
  Rect(w Double, h Double)

fn name(s Shape) String
  when s
    Circle(r) -> "circle"

println(name(Rect(w: 1.0, h: 2.0)))
```
**The compiler says:**

```
error: `when` does not cover `Rect`
```

## Abstract data types: hiding the representation

An abstract data type is the other meaning. You know a type by what you can do with it, and the representation is hidden, so nobody can depend on it. Moxie has two ways to hide a representation.

- An **opaque type** is a new type with a hidden representation, as lesson 18 shows. Outside the file that declares it, you can use only its constructor and the functions the file exports. Inside the file, the representation is still visible.
- An **interface** is an abstract type in the other sense: it says what a type can do, and the code that uses it never sees the concrete type behind it.

Abstraction and algebra work together. The fields of a tuple and the cases of an enum are the algebra; the functions you export around a type are the abstraction. A well-designed type usually has both: a precise representation in its own file, and a small set of operations for everyone else.

## What to remember

- A tuple multiplies: its fields combine into one value.
- An enum adds: each case is one of the values.
- A recursive type needs a case that ends the recursion.
- A `when` over an enum must name every case.
- "Abstract" hides the representation; "algebraic" describes how the type is built.

---

[← Converting between number types](77-converting-number-types.html) · [Contents](./)
