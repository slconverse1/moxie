---
layout: default
toc: true
terms: true
dialect: gc
title: "to_utc · moxie/gc function"
---

# `to_utc`

<p class="specref"><a href="../reference.html#fn-to_utc">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn to_utc(d Duration) DateTime
```

## Description {#description}

The date and time, as the calendar and clock show it in UTC, for a point on the time line.

**Parameters**

- `d`: a `Duration` since 1970 UTC, such as from `now()`.

**Returns** a `DateTime`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> iso(to_utc(86400s))
"1970-01-02T00:00:00"
```

