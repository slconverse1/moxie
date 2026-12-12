---
layout: default
toc: true
terms: true
dialect: gc
title: "add_time · moxie/gc function"
---

# `add_time`

<p class="specref"><a href="../reference.html#fn-add_time">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn add_time(t Time, d Duration) Result[Time, Error]
```

## Description {#description}

Moves a `Time` by a `Duration`. A time of day does not wrap around midnight, so a result past midnight, or before it, is an `Err`. The `+` and `-` operators do the same arithmetic but abort instead of returning an `Err`.

**Parameters**

- `t`: the `Time`.
- `d`: the `Duration`, such as `90m`.

**Returns** `Ok` of the new `Time`, or an `Err` when it would pass midnight.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> add_time(Time(hour: 10, minute: 15), 90m)
Ok(Time(hour: 11, minute: 45, second: 0, nano: 0))
```

```
> add_time(Time(hour: 23), 90m)
Err(Error(code: 6, message: "add_time: the time would pass midnight, so the result is not a time of day"))
```

