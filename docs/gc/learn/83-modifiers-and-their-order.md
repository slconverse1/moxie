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

The same check catches a function declared both `pure` and `impure`. `prints` and `parks` count as effects too, so `pure` cannot be combined with them either. The checker reports these on the same line:

**The compiler says:**

```
error: 'f' is declared both pure and impure
```

Some other repeated or odd combinations are not yet rejected. The checker accepts a modifier written twice, `export` with `internal`, and `static` on a function that is not a member. Until the checker rejects them, avoid writing them.

## Where clauses

A `where` after a parameter is a precondition. It states what the argument must satisfy:

```moxie
fn f(n Int where n > 0) Int
  n * 2
println(f(3))
```
**Output:**

```
6
```

A call that can never satisfy the condition is a compile error, not a run-time failure. Here `f(-1)` is rejected before the program runs:

**The compiler says:**

```
error: `f` needs `n > 0` for `n`, but here it can never be true
```

A `where` after the result type is a postcondition. It states what the function promises to return, and it is checked on each call:

```moxie
fn f(n Int) Int where result >= 0
  n * 2
println(f(3))
```
**Output:**

```
6
```

If the body returned a negative number, the program would abort with a "postcondition failed" message, because the bug is in the function, not the caller. [Contracts](55-contracts.html) covers the full rules for `where`, including the invariants of a type, and [Refined parameters](49-refined-parameters.html) shows how a `where` in a signature can prove facts to the caller.

## The recommended order

Modifiers go in a fixed order, from the outermost scope to the innermost behavior, so that every file reads the same way:

1. **Visibility:** `export` or `internal`. It comes first, so a reader scanning a file sees the public names at the front.
2. **Binding:** `static` or `override`. These attach a member to its type or interface.
3. **Dispatch and effects:** `inline`, then `tailrec`, then `impure`, `prints`, or `parks`, then `pure`. `pure` comes last, just before `fn`, so the guarantee sits next to the function keyword.
4. **Safety:** `unsafe`, right before `fn`, so a safety boundary sits next to the item it governs.

Here is a declaration that uses slots 1, 3, and 4 in that order:

```moxie
export inline pure fn sq(x Int) Int
  x * x
println(sq(4))
```
**Output:**

```
16
```

Writing `pure inline fn sq` instead is out of order, and the recommended order puts `inline` first.

## Enforcing the order

The recommendation is that the parser enforces the order, rather than accepting any sequence. A developer who writes `pure inline fn` gets an error that says which modifier must come first, and an automatic fix can rewrite the line. Enforcing one order means every codebase looks the same, so the code reviews don't turn on layout.

At the moment the parser accepts modifiers in any order, so this is the rule to follow in your own code, and the checker does not yet reject the other orders.

---

[← Functions](08-functions.html) · [Contents](./) · [Anonymous functions and closures →](09-lambdas-and-closures.html)
