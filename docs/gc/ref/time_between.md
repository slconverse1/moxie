---
layout: default
toc: true
terms: true
dialect: gc
title: "time_between · moxie/gc function"
---

# `time_between`

<p class="specref"><a href="../reference.html#fn-time_between">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn time_between(a Time, b Time) Duration
```

## Description {#description}

Gives the `Duration` from one `Time` to another. The `-` operator on two `Time`s gives the same thing: `b - a`.

**Parameters**

- `a`: the first `Time`.
- `b`: the second `Time`.

**Returns** the `Duration` from `a` to `b`. It is negative when `b` is before `a`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> time_between(Time(hour: 8), Time(hour: 17, minute: 30))
570m
```

