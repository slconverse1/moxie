---
layout: default
toc: true
terms: true
dialect: gc
title: "is_nan · moxie/gc function"
---

# `is_nan`

<p class="specref"><a href="../reference.html#fn-is_nan">The alphabetical list</a> · <a href="../../spec.html#s6">Scalars, numbers, text, ranges, and units of measure</a></p>

## Signature {#signature}

```
fn is_nan(x Double) Bool
```

## Description {#description}

True if the number is `NAN`, "not a number", such as the result of `0.0 / 0.0`. `NAN` is not equal to anything, itself included, so `==` can't find it.

**Parameters**

- `x`: a `Double`.

**Returns** a `Bool`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> is_nan(0.0 / 0.0)
true
```

```
> is_nan(1.0)
false
```

