---
layout: default
toc: true
terms: true
dialect: gc
title: "try_reset · moxie/gc function"
---

# `try_reset`

<p class="specref"><a href="../reference.html#fn-try_reset">The alphabetical list</a> · <a href="../../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn try_reset[T](a Atom[T], v T) Result[T, Error]
```

## Description {#description}

Like `reset`, but if the atom's validator rejects the new value you get an `Err` instead of an abort, and the atom is unchanged.

**Parameters**

- `a`: the `Atom`.
- `v`: the new value.

**Returns** `Ok(new value)`, or `Err` with code `ErrorCode.OUT_OF_RANGE`.

## Effects {#effects}

**Effect:** uses a resource

## Examples {#examples}

```
> a = Atom(1)
println(try_reset(a, 9))
Ok(9)
```

