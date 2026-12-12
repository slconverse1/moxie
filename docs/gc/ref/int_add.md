---
layout: default
toc: true
terms: true
dialect: gc
title: "int_add · moxie/gc function"
---

# `int_add`

<p class="specref"><a href="../reference.html#fn-int_add">The alphabetical list</a> · <a href="../../spec.html#s6">Scalars, numbers, text, ranges, and units of measure</a></p>

## Signature {#signature}

```
fn int_add[T, R](a T, b T, overflow Overflow[T, R]) R
```

## Description {#description}

Addition with an explicit overflow mode: `int_add(a, b, overflow: m)`. The mode is a value of the prelude type `Overflow[T, R]`, and its type sets the result type, so the same call can be an `Int` or a `Result`.

**Parameters**

- `a`, `b`: two integers of one type.
- `overflow`: `Overflow.Wrap` (wraps around, as `wrapping_add` does), `Overflow.Saturate` (sticks at the limit, as `saturating_add` does), or `Overflow.Checked` (reports overflow, as `checked_add` does).

**Returns** an `Int` for `Wrap` and `Saturate`, and `Ok(sum)` or `Err` (code `ErrorCode.OUT_OF_RANGE`) for `Checked`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> int_add(9223372036854775807, 1, overflow: Overflow.Wrap)
-9223372036854775808
```

```
> int_add(9223372036854775807, 1, overflow: Overflow.Saturate)
9223372036854775807
```

```
> int_add(2, 3, overflow: Overflow.Checked)
Ok(5)
```

