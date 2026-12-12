---
layout: default
toc: true
terms: true
dialect: gc
title: "race · moxie/gc function"
---

# `race`

<p class="specref"><a href="../reference.html#fn-race">The alphabetical list</a> · <a href="../../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn race[T](f (Cancel) -> T, g (Cancel) -> T) T
```

## Description {#description}

Runs two functions at the same time and returns the answer of whichever finishes first. The loser is canceled through its `Cancel`, so it should check it, and its result is thrown away.

**Parameters**

- `f`, `g`: functions that take a `Cancel` and return a value of one type.

**Returns** the value of the winner.

## Effects {#effects}

**Effect:** parks

## Examples {#examples}

```
> fn slow(c Cancel) Int
  sleep(500ms)
  2
println(race((c) -> 1, slow))
1
```

