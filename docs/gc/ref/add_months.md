---
layout: default
toc: true
terms: true
dialect: gc
title: "add_months · moxie/gc function"
---

# `add_months`

<p class="specref"><a href="../reference.html#fn-add_months">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn add_months(d Date, n Int) Date
```

## Description {#description}

Moves a `Date` by a number of months. If the day does not exist in the new month, it is clamped to that month's last day: January 31 plus one month is February 28, or 29 in a leap year.

**Parameters**

- `d`: the `Date`.
- `n`: the number of months, which may be negative.

**Returns** the `Date` `n` months after `d`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> add_months(Date(year: 2026, month: 1, day: 31), 1)
Date(year: 2026, month: 2, day: 28)
```

