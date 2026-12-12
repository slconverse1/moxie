---
layout: default
toc: true
terms: true
dialect: gc
title: "compose · moxie/gc function"
---

# `compose`

<p class="specref"><a href="../reference.html#fn-compose">The alphabetical list</a> · <a href="../../spec.html#s25">Functional programming support</a></p>

## Signature {#signature}

```
fn compose[A](fs ...(A) -> A) (A) -> A
```

## Description {#description}

Joins functions into one. `compose(f, g)(x)` is `f(g(x))`: the last function is applied first. Every function in the chain must take and return the same type.

**Parameters**

- `fs`: any number of functions of one type, each taking and returning that type.

**Returns** a function that applies them in reverse order.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> compose((x) -> x + 1, (x) -> x * 2)(5)
11
```

```
> compose((x) -> x * 2, (x) -> x + 1)(5)
12
```

