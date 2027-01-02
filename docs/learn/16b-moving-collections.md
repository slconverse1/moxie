---
layout: default
learn: true
title: "Moving collections · Moxie Mixer’s Guide"
---
# 26. Moving collections

In the Spec: [Collections](../spec.html#s8), [Memory model: the `strings` and `temps` stacks, resets, and the heap](../spec.html#s3), [Functions](../spec.html#s10)
{: .specref}

A collection can be handed to a function with `move`. The function then owns it, and the caller's name is dead after the call. Because nothing else uses the value, the function can change it in place instead of working on a copy.

## Passing with move

A parameter that takes ownership is written `move` in its signature, and the caller writes `move` on the name it passes:

```moxie
fn add_item(move s Set[Int][8], x Int) Set[Int][8]
  s = s + x
  s

fn main() Unit
  s = Set[Int][8]()
  s = add_item(move s, 3)
  s = add_item(move s, 5)
  println(s)

main()
```
**Output:**

```
Set(3, 5)
```

The caller rebinds `s` to the result, so the name is usable again. The same collection goes through `add_item` each time, and with GC off each addition writes into it rather than into a new copy.

## The name must say move

Passing a name to a `move` parameter without `move` is a compile error, because the caller would otherwise keep a name that the function now owns. A fresh value needs no `move`, since nothing else holds it. A call result bound to a name is already owned by that name, so `move` on it is refused.

## The result can go to any name

The returned collection may be bound to a different name from the one that was moved:

```moxie
fn bump(move a Array[Int][3]) Array[Int][3]
  a(0) = 9
  a

fn main() Unit
  b = Array[Int][3](1, 2, 3)
  c = bump(move b)
  println(c)

main()
```
**Output:**

```
Array(9, 2, 3)
```

After `bump(move b)`, `b` is dead and `c` holds the array.

## A shared collection is copied

When another name still uses the same list, the function works on its own copy, so the other name does not change:

```moxie
fn set_first(move l List[Int]) List[Int]
  l(0) = 7
  l

fn main() Unit
  base = List[Int][8]() + 1 + 2 + 3
  more = base + 4
  changed = set_first(move more)
  println(base)
  println(changed)

main()
```
**Output:**

```
List(1, 2, 3)
List(7, 2, 3, 4)
```

`base` and `more` share one buffer. Writing to it would change `base`, so the update copies, and `base` prints as it was.

## Without move, the caller keeps its value

A parameter without `move` gets a copy, and the caller's array is unchanged:

```moxie
fn bump(a Array[Int][3]) Array[Int][3]
  a(0) = 9
  a

fn main() Unit
  b = Array[Int][3](1, 2, 3)
  c = bump(b)
  println(b)
  println(c)

main()
```
**Output:**

```
Array(1, 2, 3)
Array(9, 2, 3)
```

## What the function does with it

A function that takes a `move` parameter has three ways to finish with it. It can return it, as `keep` does here:

```moxie
fn keep(move a Array[Int][3]) Array[Int][3]
  a(0) = 1
  a

fn main() Unit
  b = Array[Int][3](1, 2, 3)
  println(keep(move b))

main()
```
**Output:**

```
Array(1, 2, 3)
```

It can pass the value on with `move`. Or it can drop it: use the value, and let it go when the function ends. `drop_it` only reads the length:

```moxie
fn drop_it(move a Array[Int][3]) Unit
  println(len(a))

fn main() Unit
  b = Array[Int][3](1, 2, 3)
  drop_it(move b)

main()
```
**Output:**

```
3
```

Two things are refused. Passing the parameter to another function without `move` is a compile error, and so is using it after it has been moved. The compiler says "parameter `a` takes ownership; write `move a`" and "use of moved value `a`".

## Which collections

`Dict`, `Set`, `Array` and `List` all work this way. A `move` parameter updates in place when its body only writes it by index, or adds to it, and returns it. A body that reads the parameter elsewhere copies, and the outcome is the same. With GC on, collections share structure, so the choice makes no difference to the result.

---

[← Sizes in types](16a-sizes-in-types.html) · [Contents](./) · [In-place algorithms: `mutable` blocks →](56-mutable-blocks.html)
