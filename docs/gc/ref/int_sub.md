---
layout: default
toc: true
terms: true
dialect: gc
title: "int_sub · moxie/gc function"
---

# `int_sub`

<p class="specref"><a href="../reference.html#fn-int_sub">The alphabetical list</a> · <a href="../../spec.html#s6">Scalars, numbers, text, ranges, and units of measure</a></p>

## Signature {#signature}

```
fn int_sub[T, R](a T, b T, overflow Overflow[T, R]) R
```

## Description {#description}

Subtraction with an explicit overflow mode: `int_sub(a, b, overflow: m)`, the same as `int_add` with `b` taken from `a`.

**Returns** an `Int` for `Wrap` and `Saturate`, and `Ok(difference)` or `Err` (code `ErrorCode.OUT_OF_RANGE`) for `Checked`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> int_sub(-9223372036854775808, 1, overflow: Overflow.Saturate)
-9223372036854775808
```

