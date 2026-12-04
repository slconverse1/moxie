---
layout: default
dialect: gc
learn: true
title: "Indentation · Moxie/gc Mixer’s Guide"
---
# 3. Indentation

In the Spec: [Source, blocks, bindings](../spec.html#s1)
{: .specref}

Moxie uses indentation to show which statements belong together. A line that ends with a block header (such as `if`, `for`, `fn`, or `impl`) has no colon: the lines that follow it and are indented further form its block. Indentation is part of the syntax, so the program's shape is visible on the page.

## Blocks

The block of an `if` is every statement indented under it. Indent by two spaces at each level:

```moxie
n = 7
if n > 5
  println("big")
  println("really big")
println("done")
```
**Output:**

```
big
really big
done
```

The `println("done")` line is not indented under the `if`, so it always runs.

Functions and loops use the same rule:

```moxie
fn area(w Int, h Int) Int
  w * h

for i in List(1, 2)
  println(area(i, 3))
```
**Output:**

```
3
6
```

## One-line form

A short block can stay on the header's line by putting `then` after the condition. This is for a single statement only:

```moxie
n = 7
if n > 5 then println("big again")
```
**Output:**

```
big again
```

## Nested blocks

Each level of nesting adds two spaces. The outer `if` contains the inner `if`:

```moxie
score = 85
if score >= 50
  if score >= 80
    println("excellent")
  else
    println("pass")
else
  println("fail")
```
**Output:**

```
excellent
```

## Continuation lines

A long expression can continue on the next line when the line is clearly unfinished, as with a pipeline that starts each stage with `|>`. The continuation lines are indented under the first line:

```moxie
xs = List(1, 2, 3)
total = xs
  |> map((n) -> n * 2)
  |> collect()
println(total)
```
**Output:**

```
List(2, 4, 6)
```

A binding can also put its value on the lines below the `=`. The value is indented under the name, as `List` is here:

```moxie
primes =
  List
    2
    3
    5
println(len(primes))
```
**Output:**

```
3
```

## Indentation and the rest of the language

Indentation alone decides where a block ends, so there are no braces and no end keywords. The next lesson, [Strict and free style](60-strict-and-free-style.html), covers how moxie checks the layout of your code and where it lets you relax it.

---

[← Your first program](02-first-program.html) · [Contents](./) · [Strict and free style →](60-strict-and-free-style.html)
