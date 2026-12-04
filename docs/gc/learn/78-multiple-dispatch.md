---
layout: default
dialect: gc
learn: true
title: "Multiple dispatch · Moxie/gc Mixer’s Guide"
---
# 83. Multiple dispatch

In the Spec: [Multiple dispatch](../spec.html#s10e)
{: .specref}

Many operations depend on the types of more than one value. A collision between a ball and a wall is not the same operation as a collision between two balls. Without help, you would write one function that looks at both values and branches, or a wrapper for each pair. Multiple dispatch lets you write one function for each combination of types, and the language picks the right one from the types of all the arguments.

## One name, several functions

Give each combination its own function, and give them all the same name:

```moxie
tuple Ball(x Int)
tuple Wall(x Int)

fn collide(a Ball, b Ball) Bool = a.x == b.x
fn collide(a Ball, w Wall) Bool = a.x == w.x

println(collide(Ball(1), Ball(1)))
println(collide(Ball(1), Wall(2)))
```
**Output:**

```
true
false
```

The call `collide(Ball(1), Wall(2))` has a `Ball` and a `Wall`, so the second function runs. You didn't write a branch on the types, and you didn't name the function differently for each pair.

## The choice looks at every argument

The first argument does not decide alone. Here the first argument is an `Int` in both functions, and the second argument picks the method:

```moxie
fn scale(x Int, k Int) Int = x * k
fn scale(x Float, k Float) Float = x * k

println(scale(3, 2))
println(scale(1.5, 2.0))
```
**Output:**

```
6
3.0
```

A whole number written in the source is an `Int`, so `scale(3, 2)` runs the first function. A decimal is a `Float`, so `scale(1.5, 2.0)` runs the second.

## Several functions are not several clauses

Moxie also lets one function have several clauses, which are tried in order on the same arguments, by value patterns:

```moxie
fn fact(0) Int = 1
fn fact(n Int) Int = n * fact(n - 1)

println(fact(5))
```
**Output:**

```
120
```

The two forms look alike, but they work differently:

- A multi-definition function tries its clauses in order, and the first whose pattern matches runs. Its clauses must sit next to each other.
- Dispatch chooses one function by the types of all the arguments. Those functions may sit anywhere at the top level, as long as each is declared before the first call that can reach it.

## Unions and interfaces

A union argument holds one of several types, and the compiler checks every combination of its members. Here `touch` has a function for each pair of a `Ball` and a `Wall`, and `hits` takes any `Shape`:

```moxie
tuple Ball(x Int)
tuple Wall(x Int)

fn touch(a Ball, b Ball) Bool = a.x == b.x
fn touch(a Ball, w Wall) Bool = a.x == w.x
fn touch(w Wall, b Ball) Bool = w.x == b.x
fn touch(w Wall, v Wall) Bool = w.x == v.x

union type Shape = Ball | Wall

fn hits(s Shape, t Shape) Bool = touch(s, t)

println(hits(Ball(1), Wall(1)))
println(hits(Wall(2), Wall(1)))
```
**Output:**

```
true
false
```

If one combination had no function, the program would not compile, and the error would name that combination at the call. The same check applies to a parameter of type `any Interface`, which takes any type that implements the interface.

## What the compiler checks

- A call with no matching function is an error. The error lists the functions of that name, so you can see what is missing.
- A call that two functions fit equally well is an error. Add a function for the exact types to settle it.
- No function can be added at run time, so the whole set is known when the program compiles.

## What to remember

- Give functions one name when they do the same job on different types.
- The choice uses the types of all the arguments, not only the first.
- A literal takes its default type, so `1` is an `Int`.
- Use multi-definition functions for matching values, and dispatch for matching types.

---

[← Unifying tuples and parameter lists](75-unifying-tuples-and-parameters.html) · [Contents](./) · [Moxie for imperative programmers →](58-for-imperative-programmers.html)
