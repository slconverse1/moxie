---
layout: default
learn: true
title: "Why moxie is a practical functional language · Moxie Mixer’s Guide"
---
# 97. Why moxie is a practical functional language

In the Spec: [Functional programming support](../spec.html#s25)
{: .specref}

Pure functional languages make a promise: a function's result depends only on its arguments, and nothing else happens. Moxie keeps the parts of that promise that pay off, and it doesn't keep the parts that cost too much to use. Values never change, so reasoning about them is easy. Effects such as printing, reading a channel or swapping an `Atom` are allowed almost everywhere, but the compiler tracks them, so you can still ask it to hold a function to purity.

This lesson pulls together what the earlier lessons showed, and names the trade-offs.

## Effects are allowed, and tracked

Most functions in a moxie program may print, wait on a channel, or write a file. You don't mark them, and the compiler works out which functions have effects, so a caller of a function that prints is inferred to print too. When you do want a promise, you write `pure` and the compiler checks it:

```moxie
pure fn double(x Int) Int
  println("doubling $x")

  x * 2

println(double(4))
```
**The compiler says:**

```
error: pure fn 'double' prints (calls 'println')
```

Purity is a choice you make per function, not a rule for the whole program. Code that needs it, such as a function you want to call from many places or reason about in a proof, can have it. Code that only needs to work doesn't pay for it.

## Atoms for shared, changing state

Shared state that changes is held in an `Atom`. It holds an immutable value, and `swap` replaces it with the result of a pure function applied to the old value. Each update is one step, and every reader gets a snapshot that can't change under them:

```moxie
counter = Atom(0)
for i in 1..4
  \swap(counter, _ + i)

println(@counter)
```
**Output:**

```
10
```

The update is lock-free, so the loop needs no locks. A value held in a plain name never changes, and the `Atom` is the only mutable state that is shared.

## Mutable blocks for in-place work

Some algorithms are clearer when you write into an array as you go. A `mutable` block lets you do that inside a function, and nothing outside the block can see the writes. The block gives back an ordinary value, so the function stays pure from outside:

```moxie
pure fn sum_squares(xs Array[Int][4]) Int

  mutable
    total = 0
    for i in 0..<4
      total += xs(i) * xs(i)
    total

println(sum_squares(Array(1, 2, 3, 4)))
```
**Output:**

```
30
```

Inside the block, `total += ...` writes in place. Outside it, `sum_squares` is a pure function, and a `pure` declaration on it is accepted.

The standard package `algo` is written this way: quicksort, heapsort, sieve and others each take an array, write into a copy in place, and give back an immutable result. See [In-place algorithms: `mutable` blocks](56-mutable-blocks.html).

## `ref` parameters for threaded state

A function can change a variable in the caller without the caller ever holding two names for one changing thing. A `ref` parameter gets a copy, rebinds it, and the final value is written back to the caller's variable:

```moxie
fn tick(ref n Int) Unit
  n += 1

count = 0
tick(ref count)
tick(ref count)

println(count)
```
**Output:**

```
2
```

This is how state moves through a program in moxie. Returning the new state as part of a tuple does the same thing with no special syntax.

## Where the promise stops

Some things are not pure in moxie, and the language says so instead of hiding them:

- **There is no IO monad.** Effects are inferred from what a function does, so printing needs no wrapper type. A `pure` declaration is the way to ask for a check.
- **A State monad is restricted with GC off.** It can be defined only as a local value with one closure type. `ref` threading is the recommended way to carry state.
- **Closures in tuples need GC on.** With GC off, a closure can't be stored in a tuple field, so the record-of-functions style uses an interface instead. See [Moxie with GC on and off, side by side](60-gc-on-and-off.html).

## What to remember

- Values never change. Names are fixed to their values, and updates build new values.
- Effects are allowed and tracked, and `pure` asks the compiler to check that a function has none.
- An `Atom` is the only shared state that changes after it is created, and `swap` updates it in one step.
- A `mutable` block writes in place, and nothing outside it can see the writes.
- A `ref` parameter carries state through a call without giving the caller two names for one changing value.
- Some functional patterns don't fit exactly. Where they don't, the language states the limit.

---

[← Unit parameters](91-unit-parameters.html) · [Contents](./)
