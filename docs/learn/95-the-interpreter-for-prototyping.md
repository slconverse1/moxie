---
layout: default
learn: true
title: "The interpreter for prototyping · Moxie Mixer’s Guide"
---
# 89. The interpreter for prototyping

In the Spec: [Tooling, tests, and checks](../spec.html#s24), [The Moxie Runtime](../spec.html#s4)
{: .specref}

Moxie has two ways to run a program. The reference interpreter runs a source file directly, with no compile step, and this guide runs every example on it. The compiler, when it exists, will produce programs for production use. The interpreter is for finding out quickly what a program should do: you change a line, run the file again, and see the result.

## Edit, run, repeat

A program is a file, and `run` executes it:

```moxie
name = "moxie"

println("hello, " + name)
```
**Output:**

```
hello, moxie
```

To try an idea, change the string or add a line and run the file again. There is nothing to build in between.

## Errors come before the run

The checker reads the whole file before it runs anything. A type error is reported at its line, and the program does not start:

```moxie
fn area(w Int, h Int) Int
  w * h

println(area(2, "3"))
```
**The compiler says:**

```
mismatched types: expected `Int`, found `String`
```

`check` does the same reading without running the program, which is the fastest way to see whether an edit is consistent. [Testing](25-testing.html) shows how to keep checks you want to rerun as the program changes.

## What the interpreter is for

Use it to explore: write a function, call it from a few inputs, change the design, and throw away what does not work. The guide's examples are short programs for the same reason. The interpreter follows the language as the spec defines it, so a program that runs here is the program the compiler will accept once it exists, and nothing has to be rewritten to move it.

It is not yet fast. Speed is work still to do, and a program that needs to run quickly in production is the job of the compiler.

---

[← Multiple dispatch](78-multiple-dispatch.html) · [Contents](./) · [Moxie for imperative programmers →](58-for-imperative-programmers.html)
