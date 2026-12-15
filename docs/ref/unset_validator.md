---
layout: default
toc: true
terms: true
title: "unset_validator · moxie function"
---

# `unset_validator`

<p class="specref"><a href="../reference.html#fn-unset_validator">The alphabetical list</a> · <a href="../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn unset_validator[T](a Atom[T]) Unit
```

## Description {#description}

Removes an `Atom`'s validator, so every value is accepted again. It does nothing else.

**Parameters**

- `a`: the `Atom`.

**Returns** `()`.

## Effects {#effects}

**Effect:** uses a resource

## Examples {#examples}

```
> c = Atom(5)
set_validator(c, (n) -> n >= 0)
unset_validator(c)
println(try_reset(c, -1))
Ok(-1)
```

