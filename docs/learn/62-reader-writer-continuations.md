---
layout: default
learn: true
title: "Reader, writer, and continuations · Moxie Mixer’s Guide"
---
# 55. Reader, writer, and continuations

In the Spec: [Functional programming support](../spec.html#s23)
{: .specref}

The [monads](../fp.html#monad) in this lesson and the next are packages that need [closures](../fp.html#closure) of one type per signature, which GC-free moxie does not have, so they ship only with moxie/gc. The idea of each, and what to use instead, is below.

The reference page for this library, with every function and its description, is [fp.reader](../libraries/fp-reader.html).

- **Reader** passes a read-only setting to every step. In GC-free moxie, pass the setting as a parameter, or use a receiver block (see [Receiver blocks, interface composition, and mocks](45-receiver-blocks-and-mocks.html)).
- **Writer** collects a log alongside a result. Return a tuple `(value, log)`, or build the log with a `reduce`.
- **[Continuations](../fp.html#continuation)** let a computation jump out early. Use `break(value)` in a loop, a `?` that returns an `Err`, or a `when` that returns early.

[Mapping, sequencing, and combining: functors, applicatives, and monads](37-functors-and-monads.html) and [Tagless final: the expression problem](40-tagless-final.html) cover the monads that do exist in GC-free moxie.

---

[← GADTs and typestate](43-gadts-and-typestate.html) · [Contents](./) · [Transformers and the mtl classes →](63-transformers.html)
