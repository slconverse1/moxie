---
layout: default
dialect: gc
learn: true
title: "Comprehensions · Moxie/gc Mixer’s Guide"
---
# 57. Comprehensions

In the Spec: [Pipelines and streams](../spec.html#s14)
{: .specref}

A comprehension builds a new collection or stream from a source, and it reads as the description of the result: take each `x` from `xs`, keep the ones that pass the filter, and produce `x * x`. Moxie has two forms. The one-line form builds a collection right away, and the `for ... yield` block builds a lazy stream.

## One line: a collection right away

A one-line `for` inside `List(...)`, `Set(...)`, or `Dict(...)` takes one generator and, optionally, one filter. The result is a collection, built when the line runs:

```moxie
xs = List(1, 2, 3, 4)
println(List(x * x for x in xs if x > 1))
```
**Output:**

```
List(4, 9, 16)
```

The filter is the `if` at the end, and it keeps only the values that pass. The `Set` form removes duplicates:

```moxie
xs = List(1, 2, 3, 4)
println(Set(x % 3 for x in xs))
```
**Output:**

```
Set(1, 2, 0)
```

A `Dict` comprehension uses `key -> value`, and the collection's declared size sets its capacity, as with any collection ([Dicts and sets](17-dicts-and-sets.html)):

```moxie
words = List("ab", "cde")
lens Dict[String, Int][8] = Dict(w -> len(w) for w in words)
println(lens |> items() |> collect())
```
**Output:**

```
List(("ab", 2), ("cde", 3))
```

## The block form: a stream, pulled on demand

A `for` block with `yield` does not build a collection. It builds a stream, and nothing is computed until something pulls from it. Use it when the result will be consumed once, or when it is long enough that you want to take only part of it:

```moxie
xs = List(1, 2, 3, 4)
sq = for
  x in xs
  yield x * x
println(sq |> take(2) |> collect())
```
**Output:**

```
List(1, 4)
```

`take(2)` asks for two items, so only two are produced. The [pipelines and streams lesson](21-streams-and-pipelines.html) explains streams in full.

## Which form to use

Use the one-line form when you want a collection you can index, count, or store. Use the block form when you want a stream: it is lazy, so you pay only for the items you take. The two forms share the same source and filter rules, so switching from one to the other is usually a matter of adding or removing `List(...)`.

The block form also works with monads, so one `for` block can chain `Result` or `Option` steps; that form is covered in [`for` blocks: chaining `Result` and `Option`](38-for-comprehensions.html).

---

[← Mapping, sequencing, and combining: functors, applicatives, and monads](37-functors-and-monads.html) · [Contents](./) · [`for` blocks: chaining `Result` and `Option` →](38-for-comprehensions.html)
