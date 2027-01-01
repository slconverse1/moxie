---
layout: default
learn: true
title: "Overview · Moxie Mixer’s Guide"
---
# 54. Overview

In the Spec: [Standard libraries](../spec.html#s26)
{: .specref}

A library is a set of packages in one folder that someone else wrote and you use without changing it. Moxie's standard libraries come with the language, so there is nothing to install. Each one is a set of functions, types, and patterns you reach through an `import`. The lessons in this section cover the libraries you are most likely to use first.

## Getting a library into your program

You access a library with `import`. Three forms cover most cases:

```moxie
import stats

println(stats.mean(Array(1.0, 2.0, 3.0)))
```
**Output:**

```
2.0
```

`import stats` brings the package in under its own name, so you call its functions with a dot. You can rename it when the name is long or clashes with another:

```moxie
import stats as s

println(s.mean(Array(1.0, 2.0, 3.0)))
```
**Output:**

```
2.0
```

Or you can name just the things you need, and call them without a prefix:

```moxie
import names (mean) from stats

println(mean(Array(1.0, 2.0, 3.0)))
```
**Output:**

```
2.0
```

The second and third forms keep your code short. The first keeps it clear about where each name comes from. The package lesson, [Packages](27-packages.html), describes how you write your own packages in the same way.

## The standard packages

These are the packages that come with moxie, each imported by name, and the lessons that cover them:

**With GC off.**

- **Algorithms** ([Algorithms](../libraries/algo.html)) sorting, searching, and other common routines over collections.
- **Combinatorics** ([Combinatorics](../libraries/combin.html)) choosing and arranging items: subsets, permutations, and counts.

**With GC on.**

- **Algorithms** ([Algorithms](../../libraries/algo.html)) sorting, searching, and other common routines over collections.
- **Combinatorics** ([Combinatorics](../../libraries/combin.html)) choosing and arranging items: subsets, permutations, and counts.

- **Byte streams** ([Byte streams](65-byte-streams.html)) the `Reader` and `Writer` interfaces, and in-memory buffers.
- **JSON** ([JSON](30-json.html)) reads and writes structured data.
**With GC off.**

- **CBOR** ([CBOR](../libraries/cbor.html)) the binary form of the same data (RFC 8949), with `encode` and `decode`.

**With GC on.**

- **CBOR** ([CBOR](../../libraries/cbor.html)) the binary form of the same data (RFC 8949), with `encode` and `decode`.

- **Regular expressions** ([Regular expressions](31-regex.html)) match and replace patterns in text.
- **Data science** ([Data science](32-statistics.html)) computes means, spreads, and correlations of numbers.
- **Networking** ([Networking](33-networking.html)) talks to other programs over a socket or HTTP.
- **Machine learning** ([Machine learning, lite](76-machine-learning-lite.html)) fits simple models to data.
**With GC off.**

- **Session types** ([Session types](../libraries/session.html)) typed protocols between the parts of a program.

**With GC on.**

- **Session types** ([Session types](../../libraries/session.html)) typed protocols between the parts of a program.


SQLite, files, the standard streams, and dates and times are built into the language and need no import; see [SQLite](35-sql.html), [Input and output](28-input-output-files.html), and [Calendar arithmetic](44-the-system-around-your-program.html#calendar-arithmetic).
**With GC off.**

- **Functional programming** ([fp.cont](../libraries/fp-cont.html), [fp.freer](../libraries/fp-freer.html), [fp.reader](../libraries/fp-reader.html), [fp.state](../libraries/fp-state.html), [fp.writer](../libraries/fp-writer.html), and [fp.trans](../libraries/fp-trans.html)) continuations, the freer, reader, state, and writer monads, and monad transformers.

**With GC on.**

- **Functional programming** ([fp.cont](../../libraries/fp-cont.html), [fp.freer](../../libraries/fp-freer.html), [fp.reader](../../libraries/fp-reader.html), [fp.state](../../libraries/fp-state.html), [fp.writer](../../libraries/fp-writer.html), and [fp.trans](../../libraries/fp-trans.html)) continuations, the freer, reader, state, and writer monads, and monad transformers.


Here is a regular expression, imported like any other package:

```moxie
import regex

println(regex.is_match(regex.must("a+"), "caaat"))
```
**Output:**

```
true
```

## Functional programming

The functional programming modules are a library too, but they reach further into the language. They give you types such as monads and state, and they explain how a program can be built from pure functions. The functional programming lessons begin with [Purity and composition](36-purity-and-composition.html), and [Functors and monads](37-functors-and-monads.html) introduces the types that the `fp` modules provide.

Some of these modules exist only in GC-on mode, which you select with `--gc`. [The two modes](60-gc-on-and-off.html) explains which features each mode has.

## Where to go next

Start with whichever library your program needs. Each library lesson links to a full reference page with every function and its description. The reference for the whole language is the [Spec](../spec.html#s5), and its packages section is the place to read about imports in full.

---

[← Typed rows and the schema](35a-typed-rows.html) · [Contents](./) · [Regular expressions →](31-regex.html)
