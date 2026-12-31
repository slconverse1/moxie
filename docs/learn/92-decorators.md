---
layout: default
learn: true
title: "Decorators · Moxie Mixer’s Guide"
---
# 19. Decorators

In the Spec: [Functions](../spec.html#s10)
{: .specref}

A decorator wraps a function. It takes the function, and returns a function of the same type, so every caller keeps the same call. You put `decorate` on the line above a `fn`, and name the decorators after it.

Here is a decorator that prints the argument and the result of the function it wraps. It takes a function of type `(Int) -> Int` and returns one:

```moxie
fn log_calls(f (Int) -> Int) (Int) -> Int
  inner =
  fn(x Int) Int
    println("calling with ${x}")

    result = f(x)

    println("returned ${result}")

    result

  inner

decorate log_calls

fn double(x Int) Int
  x * 2

println(double(4))
```
**Output:**

```
calling with 4
returned 8
8
```

`double` is still an ordinary function. Its callers don't change. The body of the decorator is an anonymous `fn` bound to the name `inner`, because a decorator has to return a function, and `inner` is that function.

## Several decorators

List more than one decorator on the `decorate` line, separated by commas. The first one listed is the outermost, so it runs first on entry and last on exit:

```moxie
fn tag_outer(f (Int) -> Int) (Int) -> Int
  inner =
  fn(x Int) Int
    println("outer in")

    r = f(x)

    println("outer out")

    r

  inner

fn tag_inner(f (Int) -> Int) (Int) -> Int
  inner =
  fn(x Int) Int
    println("inner in")

    r = f(x)

    println("inner out")

    r

  inner

decorate tag_outer, tag_inner

fn double(x Int) Int
  x * 2

println(double(4))
```
**Output:**

```
outer in
inner in
inner out
outer out
8
```

## Decorator factories

A decorator can take settings. A call that takes settings and returns a decorator is a *decorator factory*. Write the factory call in the `decorate` line, as `retry(2)`:

```moxie
fn retry_with(n Int, f (Int) -> Int) (Int) -> Int
  inner =
  fn(x Int) Int
    println("attempts: ${n}")

    f(x)

  inner

fn retry(n Int) ((Int) -> Int) -> (Int) -> Int
  (f (Int) -> Int) -> retry_with(n, f)

decorate retry(3)

fn double(x Int) Int
  x * 2

println(double(4))
```
**Output:**

```
attempts: 3
8
```

A factory runs once, when the file loads, so the decorator is ready before the first call. A call that `double` makes to itself goes through the decorator too.

## Decorating methods

A method in an `impl` block takes the same decorators. The receiver, `self`, passes through the wrapper unchanged:

```moxie
tuple Counter
  n Int

fn log_calls(f (Counter, Int) -> Int) (Counter, Int) -> Int
  inner =
  fn(c Counter, k Int) Int
    println("adding ${k} to ${c.n}")

    f(c, k)

  inner

impl Counter
  decorate log_calls
  fn add(self, k Int) Int
    self.n + k

println(Counter(n: 10).add(5))
```
**Output:**

```
adding 5 to 10
15
```

## Generic functions

A generic function can be decorated as well. Its decorators are applied on each call, so a factory in a generic decorator runs on each call. (How type parameters work is covered in the [lesson on generic functions](11-generics.html).) The decorator itself can be generic:

```moxie
fn log_any[T](f (T) -> T) (T) -> T
  inner =
  fn(x T) T
    println("in")

    f(x)

  inner

decorate log_any

fn id[T](x T) T
  x

println(id(3))
println(id("s"))
```
**Output:**

```
in
3
in
s
```

## Decorators and purity

A decorator changes what a function does, so it changes what the function's effects are. A `pure fn` may not print, so a decorator that prints makes it an error:

```moxie
fn log_calls(f (Int) -> Int) (Int) -> Int
  inner =
  fn(x Int) Int
    println("calling")

    f(x)

  inner

decorate log_calls

pure fn double(x Int) Int
  x * 2
```
**The compiler says:**

```
pure fn 'double' prints
```

A decorator that calls only `trace` or `dbg` keeps a `pure fn` pure, because those two are for debugging and leave the function's result alone. The trace lines go to the error stream, so the output below shows only the result:

```moxie
fn traced(f (Int) -> Int) (Int) -> Int
  inner =
  fn(x Int) Int
    trace("double")
    f(x)

  inner

decorate traced

pure fn double(x Int) Int
  x * 2

pure fn twice(x Int) Int
  double(x) + double(x)

println(twice(3))
```
**Output:**

```
12
```

A decorator's effects are fixed when it is written, so a decorator sometimes needs two versions. One `log_calls` covers every function declared `prints`. To log a `pure fn`, you need a different decorator that does no printing. The exception is `dbg` and `trace`, which a `pure fn` may use.

## The rules

- A decorator applies to a named function: a top-level `fn`, a function that is generic, or a method of an `impl` block.
- Put all the decorators of a function on one `decorate` line. A second `decorate` line on the same function is an error.
- A decorated function is still called by its own name. Callers do not write the decorators.

---

[← Call by value, reference, name, and need](70-call-by-value-reference-name-and-need.html) · [Contents](./) · [Tuples →](12-tuples.html)
