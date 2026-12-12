---
layout: default
toc: true
terms: true
dialect: gc
title: "date_of · moxie/gc function"
---

# `date_of`

<p class="specref"><a href="../reference.html#fn-date_of">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn date_of(t DateTime) Date
```

## Description {#description}

Takes the date part of a `DateTime`.

**Parameters**

- `t`: the `DateTime`.

**Returns** its `Date`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> date_of(DateTime(year: 2026, month: 12, day: 6, hour: 19, minute: 45))
Date(year: 2026, month: 12, day: 6)
```

