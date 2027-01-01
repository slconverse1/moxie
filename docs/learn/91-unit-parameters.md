---
layout: default
learn: true
title: "Unit parameters · Moxie Mixer’s Guide"
---
# 96. Unit parameters

In the Spec: [Scalars, numbers, text, ranges, and units of measure](../spec.html#s6)
{: .specref}

A function over a unit should give back the same unit it was given. Without that, a function such as `twice` would have to be written once for each unit, or it would lose the unit. A *unit parameter* solves this: a type parameter written as a unit, such as `U` in `fn twice[U](x Double[U]) Double[U]`.

```moxie
unit m
unit s

fn twice[U](x Double[U]) Double[U]
  x + x

fn area_of[U](w Double[U], h Double[U]) Double[U^2]
  w * h

println(twice(2.5 m) + 1.0 m)
println(area_of(2.0 m, 4.0 m))
```

**Output:**

```
6.0
8.0
```

`U` stands for a dimension. A call binds it from the arguments: `twice(2.5 m)` binds `U` to `m`, so the result is `Double[m]`. `area_of` gives `Double[U^2]`, which is `Double[m^2]` here, so the return type is built from the binding. A parameter used twice must get one unit: adding metres to seconds is a compile error.

```text
cannot add `Double[m]` and `Double[s]`: the units differ (m and s)
```

Inside the body `U` is an unknown unit, so `x + x` is `Double[U]` and `x * x` is `Double[U^2]`. The function is correct for every unit, and the checker proves it once.

---

[← Combinators and combinatorics](88-combinatorics-and-combinators.html) · [Contents](./) · [Why moxie is a practical functional language →](94-practical-functional.html)
