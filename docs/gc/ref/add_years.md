---
layout: default
toc: true
terms: true
dialect: gc
title: "add_years · moxie/gc function"
---

# `add_years`

<p class="specref"><a href="../reference.html#fn-add_years">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn add_years(d Date, n Int) Date
```

## Description {#description}

Moves a `Date` by a number of years. February 29 moves to February 28 in a year that is not a leap year.

**Parameters**

- `d`: the `Date`.
- `n`: the number of years, which may be negative.

**Returns** the `Date` `n` years after `d`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> add_years(Date(year: 2024, month: 2, day: 29), 1)
Date(year: 2025, month: 2, day: 28)
```

