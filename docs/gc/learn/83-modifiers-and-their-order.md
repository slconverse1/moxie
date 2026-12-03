---
layout: default
dialect: gc
learn: true
title: "Modifiers and their order · Moxie/gc Mixer’s Guide"
---
# 14. Modifiers and their order

In the Spec: [Source, blocks, bindings](../spec.html#s1)
{: .specref}

A modifier is a word placed before `fn` (or another declaration) that changes what the declaration means. `pure` says a function has no effects, `inline` asks for its body to be copied into each call, and `tailrec` says a recursive call in tail position should reuse the current frame. You write modifiers in front of the declaration, separated by spaces:

```moxie
pure inline fn sq(x Int) Int
  x * x
println(sq(4))
```
**Output:**

```
16
```

## The modifiers

These are the modifiers the language accepts on a function. Each one is described in the [Spec](../spec.html):

- `export` makes a name visible to the packages that import this one. See [Packages](27-packages.html).
- `internal` keeps a name to the package that declares it.
- `pure` asks the checker to confirm that the function has no effects. `impure` says it does have effects, and the two cannot be combined.
- `prints` and `parks` mark functions that print or wait, so the checker can tell which functions have those effects.
- `inline` asks for the body to be copied into each call, and `tailrec` marks a function whose recursive call should reuse its frame.
- `static` attaches a member to its type, and `override` marks an impl member that overrides an interface member. Both are covered in [Interfaces](20-interfaces.html).

Two things a reader might expect are not in moxie. There is no `pub` or `priv` keyword: visibility is written with `export` or `internal`. There is no `async` or `dyn`: concurrency uses fibers and channels, and dispatch is the job of interfaces.

## The checker holds you to `pure`

A modifier that makes a promise is checked. Here `pure` is violated by a call to `println`, and the checker says so before the program runs:

```moxie
pure fn f(x Int) Int
  println(x)
  x
```
**The compiler says:**

```
error: pure fn 'f' prints (calls 'println')
```

The same check catches a function declared both `pure` and `impure`.

## Does the order matter?

Moxie accepts modifiers in any order. Each of these means the same thing:

```moxie
pure inline fn sq(x Int) Int
  x * x
println(sq(4))
```
**Output:**

```
16
```

```moxie
inline pure fn sq(x Int) Int
  x * x
println(sq(4))
```
**Output:**

```
16
```

Today the parser does not enforce an order, so there is no error to find when you put them in a different sequence. Whether moxie should enforce one is an open design question. One proposal is to fix the order, with visibility first, then `static`, then the behavior modifiers such as `pure`, and `fn` last. The argument for a fixed order is that every program reads the same way, so code reviews spend less time on layout. The argument against is that a fixed order is one more rule to learn, and the checker can already report the conflicts that matter, such as `pure` with `impure`, without a rule about position. Until that is decided, write the modifiers in whatever order reads best to you, and keep the same order within one file.

---

[← Functions](08-functions.html) · [Contents](./) · [Anonymous functions and closures →](09-lambdas-and-closures.html)
