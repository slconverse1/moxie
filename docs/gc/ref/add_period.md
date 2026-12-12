---
layout: default
toc: true
terms: true
dialect: gc
title: "add_period · moxie/gc function"
---

# `add_period`

<p class="specref"><a href="../reference.html#fn-add_period">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn add_period(d Date, p Period) Date
```

## Description {#description}

Moves a `Date` by a `Period`. The years and months are added first, with the day clamped as in `add_months`, and then the days are added.

**Parameters**

- `d`: the `Date`.
- `p`: the `Period`, such as `Period(years: 1, months: 1, days: 5)`.

**Returns** the `Date` that `p` gives after `d`. The `+` and `-` operators do the same: `d + p` and `d - p`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> add_period(Date(year: 2026, month: 1, day: 31), Period(years: 1, months: 1, days: 5))
Date(year: 2027, month: 3, day: 5)
```

