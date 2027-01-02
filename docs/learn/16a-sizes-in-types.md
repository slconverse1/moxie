---
layout: default
learn: true
title: "Sizes in types · Moxie Mixer’s Guide"
---
# 25. Sizes in types

In the Spec: [Collections](../spec.html#s8), [Memory model: the `strings` and `temps` stacks, resets, and the heap](../spec.html#s3)
{: .specref}

An array's size is part of its type, so a function can say how the sizes of its inputs relate to the size of its result. The compiler checks those relations where it can, and the rest is checked when the program runs.

This is called *size-dependent types*: a type holds an integer size, as `Array[T][n]` does. It is not the same idea as Scala's *path-dependent types*, where a type depends on the value it is reached through, as in `outer.Inner`. Moxie has only the first.

## A size name in a function

A name in the second pair of brackets stands for the size of the array. Inside the function it is an ordinary `Int`, so it can be returned, printed or used in arithmetic:

```moxie
fn size_of[n](xs Array[Int][n]) Int
  n

println(size_of(Array[Int][3](10, 20, 30)))
```
**Output:**

```
3
```

Each call fixes `n` from the array it is given, so the function needs no separate length argument.

## A result can name a size made of others

A result type can be built from the sizes of the inputs. Joining two arrays gives an array whose size is the sum:

```moxie
fn concat2[n, m](xs Array[Int][n], ys Array[Int][m]) Array[Int][n + m]
  xs + ys

a = Array[Int][2](1, 2)
b = Array[Int][3](3, 4, 5)
println(concat2(a, b))
```
**Output:**

```
Array(1, 2, 3, 4, 5)
```

If the body can't produce that size, the compiler says so before the program runs:

```moxie
fn same[n](xs Array[Int][n]) Array[Int][n + 1]
  xs

println(same(Array[Int][2](1, 2)))
```
**The compiler says:**

```
`same` returns an Array whose size can never be the size its result type declares
```

## Two inputs with one size

Two parameters that share a size name must get arrays of that size. A call that gives them different sizes is refused at compile time:

```moxie
fn pair[n](xs Array[Int][n], ys Array[Int][n]) Int
  n

fn main() Unit
  a = Array[Int][2](1, 2)
  b = Array[Int][3](1, 2, 3)
  println(pair(a, b))

main()
```
**The compiler says:**

```
needs `xs` and `ys` to have the same size `n`, but here they can never be the same size
```

## A size the function doesn't know

A result can have a size that only the function knows, written `?k`. The result's `where` says what is true of it. Here the result has no more elements than its input:

```moxie
fn is_even(x Int) Bool
  x % 2 == 0

fn keep_even[n](xs Array[Int][n]) Array[Int][?k] where k <= n
  filter(is_even, xs).collect()

nums = Array[Int][4](1, 2, 3, 4)
small = keep_even(nums)
println(small)
println(len(small) <= len(nums))
```
**Output:**

```
Array(2, 4)
true
```

The caller learns that fact from the `where`. So when the result is passed to a function that needs a length of at most 4, the compiler can prove that without a run-time check.

## What is checked when

The compiler proves a size relation when the facts in scope settle it. When they don't, it warns, and the check moves to run time, where a wrong size stops the program with a message. A warning means the check is left to run time: a correct program still runs, and a wrong size stops it. A declared shape such as `small Array[Int][3] = ...` gives the compiler the size to check against.

## A wrong size in a call

A parameter declared `Array[Int][2]` takes an array of exactly two elements. When the compiler knows the length of the argument, a mismatch is an error before the program runs:

```moxie
fn need2(xs Array[Int][2]) Int
  len(xs)

xs = Array[Int][3](1, 2, 3)
println(need2(xs))
```
**The compiler says:**

```
error: `need2` needs `xs` to have 2 elements, but here it can never have that many
```

When the length is known only at run time, the compiler can't decide, so the check waits for the run. The program stops with a message when the array meets the declared size:

```moxie
fn mk(k Int) Array[Int]
  Array[Int](1, 2, 3)

fn need2(xs Array[Int][2]) Int
  len(xs)

println(need2(mk(1)))
```
**The compiler says:**

```
abort in fiber main (line 2): an Array of 3 elements does not fit `Array[Int][2]`
```

---

[← Arrays and grids](16-arrays.html) · [Contents](./) · [Moving collections →](16b-moving-collections.html)
