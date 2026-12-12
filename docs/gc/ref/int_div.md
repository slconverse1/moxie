---
layout: default
toc: true
terms: true
dialect: gc
title: "int_div · moxie/gc function"
---

# `int_div`

<p class="specref"><a href="../reference.html#fn-int_div">The alphabetical list</a> · <a href="../../spec.html#s6">Scalars, numbers, text, ranges, and units of measure</a></p>

## Signature {#signature}

```
fn int_div[T, R](a T, b T, overflow Overflow[T, R]) R
```

## Description {#description}

Division with an explicit overflow mode: `int_div(a, b, overflow: m)`. There is no wrapping overflow for a zero divisor, so `Wrap` and `Saturate` abort on zero, as `/` does.

**Returns** `Ok(quotient)` or `Err` (code `ErrorCode.OUT_OF_RANGE`) for `Checked` when the divisor is zero or the result is `MIN / -1`; for `Wrap` the result of `MIN / -1` is `MIN`, and for `Saturate` it is the largest value.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> int_div(7, 2, overflow: Overflow.Checked)
Ok(3)
```

```
> int_div(7, 0, overflow: Overflow.Checked)
Err(Error(code: 6, message: "division by zero"))
```

