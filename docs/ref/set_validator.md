---
layout: default
toc: true
terms: true
title: "set_validator · moxie function"
---

# `set_validator`

<p class="specref"><a href="../reference.html#fn-set_validator">The alphabetical list</a> · <a href="../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn set_validator[T](a Atom[T], valid (T) -> Bool) Unit
```

## Description {#description}

Installs a validator on an `Atom`. From then on every new value must pass it. The current value must already pass, or the call aborts.

**Parameters**

- `a`: the `Atom`.
- `valid`: a function from a value to `Bool`.

**Returns** `()`.

## Effects {#effects}

**Effect:** uses a resource

## Examples {#examples}

```
> c = Atom(5)
set_validator(c, (n) -> n >= 0)
println(try_reset(c, -1))
Err(Error(code: 6, message: "rejected by the Atom's valid check"))
```

