---
layout: default
toc: true
terms: true
dialect: gc
title: "millis · moxie/gc function"
---

# `millis`

<p class="specref"><a href="../reference.html#fn-millis">The alphabetical list</a> · <a href="../../spec.html#s21e">The system: clock, random numbers, exit, signals, and the host</a></p>

## Signature {#signature}

```
fn millis(d Duration) Int
```

## Description {#description}

A `Duration` in whole milliseconds.

**Parameters**

- `d`: a `Duration`.

**Returns** an `Int`.

## Effects {#effects}

None: this function is pure.

## Examples {#examples}

```
> millis(1500ms)
1500
```

```
> millis(2s)
2000
```

