---
layout: default
toc: true
terms: true
dialect: gc
title: "add_days · moxie/gc function"
---

# `add_days`

<p class="specref"><a href="../reference.html#fn-add_days">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn add_days(d Date, n Int) Date
```

## Description {#description}

Moves a `Date` by a number of days. A negative count moves it back. The result is a `Date`.

You can also write `date + n` for a `Period` of days; see `add_period`.

**Parameters**

- `d`: the `Date`.
- `n`: the number of days.

**Returns** the `Date` `n` days after `d`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> add_days(Date(year: 2026, month: 1, day: 31), 30)
Date(year: 2026, month: 3, day: 2)
```

```
> add_days(Date(year: 2026, month: 3, day: 1), -1)
Date(year: 2026, month: 2, day: 28)
```

