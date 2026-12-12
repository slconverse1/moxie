---
layout: default
toc: true
terms: true
dialect: gc
title: "time_of · moxie/gc function"
---

# `time_of`

<p class="specref"><a href="../reference.html#fn-time_of">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn time_of(t DateTime) Time
```

## Description {#description}

Takes the time-of-day part of a `DateTime`.

**Parameters**

- `t`: the `DateTime`.

**Returns** its `Time`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> time_of(DateTime(year: 2026, month: 12, day: 6, hour: 19, minute: 45))
Time(hour: 19, minute: 45, second: 0, nano: 0)
```

