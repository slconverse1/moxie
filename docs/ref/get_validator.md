---
layout: default
toc: true
terms: true
title: "get_validator · moxie function"
---

# `get_validator`

<p class="specref"><a href="../reference.html#fn-get_validator">The alphabetical list</a> · <a href="../spec.html#s18">Atoms, futures, channels, timers</a></p>

## Signature {#signature}

```
fn get_validator[T](a Atom[T]) Option[(T) -> Bool]
```

## Description {#description}

Gives an `Atom`'s validator, or `None` if it has none.

**Parameters**

- `a`: the `Atom`.

**Returns** `Some(valid)` with the validator, or `None`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> c = Atom(5)
println(is_some(get_validator(c)))
set_validator(c, (n) -> n >= 0)
println(is_some(get_validator(c)))
false
true
```

