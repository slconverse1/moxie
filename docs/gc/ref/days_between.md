---
layout: default
toc: true
terms: true
dialect: gc
title: "days_between · moxie/gc function"
---

# `days_between`

<p class="specref"><a href="../reference.html#fn-days_between">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn days_between(a Date, b Date) Int
```

## Description {#description}

Counts the days from one `Date` to another. The result is negative when `b` is before `a`.

**Parameters**

- `a`: the first `Date`.
- `b`: the second `Date`.

**Returns** the number of days from `a` to `b`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> days_between(Date(year: 2026, month: 1, day: 1), Date(year: 2026, month: 12, day: 25))
358
```

