---
layout: default
dialect: gc
learn: true
title: "Overview · Moxie/gc Mixer’s Guide"
---
# 50. Overview

In the Spec: [Packages, modules, imports, exports, linking](../spec.html#s4)
{: .specref}

A library is a package that someone else wrote and you use without changing it. Moxie's standard libraries come with the language, so there is nothing to install. Each one is a set of functions, types, and patterns you reach through an `import`. The lessons in this section cover the libraries you are most likely to use first.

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
import stats (mean)
println(mean(Array(1.0, 2.0, 3.0)))
```
**Output:**

```
2.0
```

The second and third forms keep your code short. The first keeps it clear about where each name comes from. The package lesson, [Packages](27-packages.html), describes how you write your own packages in the same way.

## The standard libraries

These are the libraries in this section and the lessons that cover them:

- **Regular expressions** ([Regular expressions](31-regex.html)) match and replace patterns in text.
- **Data science** ([Data science](32-statistics.html)) computes means, spreads, and correlations of numbers.
- **Machine learning** ([Machine learning, lite](76-machine-learning-lite.html)) fits simple models to data.
- **JSON** ([JSON](30-json.html)) reads and writes structured data.
- **Networking** ([Networking](33-networking.html)) talks to other programs over a socket or HTTP.
- **SQL** ([SQL](35-sql.html)) queries databases. SQL is written into the language itself rather than imported.

Here is a regular expression, imported like any other library:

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

Some of these modules exist only in the garbage-collected dialect, which you select with `--gc`. [The two dialects](60-the-two-dialects.html) explains which features each dialect has.

## Where to go next

Start with whichever library your program needs. Each library lesson links to a full reference page with every function and its description. The reference for the whole language is the [Spec](../spec.html#s4), and its packages section is the place to read about imports in full.

---

[← Databases with SQL](35-sql.html) · [Contents](./) · [Regular expressions →](31-regex.html)
