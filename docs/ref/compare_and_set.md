---
layout: default
toc: true
terms: true
title: "compare_and_set · moxie function"
---

# `compare_and_set`

<p class="specref"><a href="../reference.html#fn-compare_and_set">The alphabetical list</a> · <a href="../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn compare_and_set[T](a Atom[T], old T, new T) Bool
```

## Description {#description}

Stores a new value only if the atom's current value equals the expected one. Atoms are changed with one call that reads and writes together, so two fibers can't lose each other's updates.

**Parameters**

- `a`: the `Atom`.
- `expected`: the value the atom must hold now.
- `new`: the value to store.

**Returns** `true` if it stored `new`, otherwise `false`.

## Effects {#effects}

**Effect:** uses a resource

## Examples {#examples}

```
> c = Atom(1)
println(compare_and_set(c, 1, 2))
println(compare_and_set(c, 1, 3))
println(@c)
true
false
2
```

