---
layout: default
toc: true
terms: true
title: "swap · moxie function"
---

# `swap`

<p class="specref"><a href="../reference.html#fn-swap">The alphabetical list</a> · <a href="../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn swap(…)
```

## Description {#description}

Changes an `Atom` by applying a function to its value, and stores the result. Atoms are changed with one call that reads and writes together, so two fibers can't lose each other's updates. The function is pure and cannot park, and moxie never retries it, so it runs exactly once per call.

**Parameters**

- `a`: the `Atom`.
- `f`: a function from the old value to the new one.

**Returns** the new value.

## Effects {#effects}

**Effect:** uses a resource

## Examples {#examples}

```
> a = Atom(1)
println(swap(a, (x) -> x + 1))
println(@a)
2
2
```

