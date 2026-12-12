---
layout: default
toc: true
terms: true
dialect: gc
title: "period_between · moxie/gc function"
---

# `period_between`

<p class="specref"><a href="../reference.html#fn-period_between">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn period_between(a Date, b Date) Period
```

## Description {#description}

Gives the `Period` from one `Date` to another, in whole years and months first and then days. The `-` operator on two `Date`s gives the same thing: `b - a`. The parts have the same sign, and the result is negative when `b` is before `a`.

**Parameters**

- `a`: the first `Date`.
- `b`: the second `Date`.

**Returns** the `Period` from `a` to `b`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> period_between(Date(year: 2020, month: 3, day: 15), Date(year: 2026, month: 5, day: 10))
Period(years: 6, months: 1, days: 25)
```

