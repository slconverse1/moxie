---
layout: default
toc: true
terms: true
dialect: gc
title: "int_mul · moxie/gc function"
---

# `int_mul`

<p class="specref"><a href="../reference.html#fn-int_mul">The alphabetical list</a> · <a href="../../spec.html#s6">Scalars, numbers, text, ranges, and units of measure</a></p>

## Signature {#signature}

```
fn int_mul[T, R](a T, b T, overflow Overflow[T, R]) R
```

## Description {#description}

Multiplication with an explicit overflow mode: `int_mul(a, b, overflow: m)`, the same as `int_add` with multiplication.

**Returns** an `Int` for `Wrap` and `Saturate`, and `Ok(product)` or `Err` (code `ErrorCode.OUT_OF_RANGE`) for `Checked`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> int_mul(9223372036854775807, 2, overflow: Overflow.Wrap)
-2
```

