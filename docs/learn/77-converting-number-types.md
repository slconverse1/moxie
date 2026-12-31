---
layout: default
learn: true
title: "Converting between number types · Moxie Mixer’s Guide"
---
# 92. Converting between number types

In the Spec: [Scalars, numbers, text, ranges, and units of measure](../spec.html#s6)
{: .specref}

Moxie converts a number for you only when no value can change. Two numbers combine without a `cast` when every value of one type fits in the other, and the result is the wider type. When a value might not fit, moxie stops and asks you to say what you mean. This lesson lists each rule with an example, and it ends with the same rules for lists, arrays, and sets.

## Wider types absorb narrower ones

Sized integers of different widths combine when every value of the narrower one fits the wider one. The result is the wider type:

```moxie
a Int8 = 6
b Int16 = 6
c UInt8 = 6

println(a + b)
println(c + b)
```
**Output:**

```
12
12
```

An integer of 32 bits or fewer fits in a `Double`, because a `Double` holds every value of it exactly. So an `Int32` mixes with a `Double` directly:

```moxie
n Int32 = 7
x = 2.5

println(n * x)
```
**Output:**

```
17.5
```

`Int` and `Int64` are 64-bit integers, and a `Double` can't hold every 64-bit value exactly. So an `Int` mixes with a `Double` only through a `cast`:

```moxie
count = 3
price = 2.5

println(price * cast[Double](count))
```
**Output:**

```
7.5
```

## When neither type fits, use `cast`

`Int8` and `UInt8` each hold values the other can't, so their sum is an error. You choose the type to convert to:

```moxie
a Int8 = 6
c UInt8 = 6

println(a + c)
```
**The compiler says:**

```
error: cannot apply `+` to `Int8` and `UInt8`
```

`cast` converts on purpose, and it fails at run time if the value doesn't fit. `try_cast` gives a `Result` instead:

```moxie
d Int16 = 6
e Int8 = cast[Int8](d)

println(e)
println(try_cast[Int8](300))
println(try_cast[Int8](100))
```
**Output:**

```
6
Err(Error(code: 6, message: "does not fit"))
Ok(100)
```

## Literals

A bare number takes the type of the other side, so `price * 2` needs no cast. An integer literal also mixes with a `Double` when its value fits a `Double` exactly. That means its absolute value is at most 2^53:

```moxie
price = 2.5

println(price * 2)
println(1 + 2.0)
```
**Output:**

```
5.0
3.0
```

Past 2^53, a `Double` can no longer hold every integer exactly, so the literal needs a `cast`:

```moxie
println(9007199254740993 + 2.0)
```
**The compiler says:**

```
error: cannot apply `+` to the literal 9007199254740993 and `Double`
```

A named variable is not a literal, even when it holds a fixed value. Its type decides, so an `Int` variable needs a `cast` next to a `Double`.

## Assignments and arguments

A value converts when it's bound to a written type or passed to a parameter, under the same rule. An `Int8` fits an `Int16` parameter, and an `Int16` doesn't fit an `Int8` one:

```moxie
fn f(x Int16) Int16
  x * 2

m Int8 = 6

println(f(m))
```
**Output:**

```
12
```

```moxie
d Int16 = 6
e Int8 = d

println(e)
```
**The compiler says:**

```
error: `Int16` does not convert to `Int8`
```

## Lists, arrays, and sets

A list, array, or set holds one type. When its elements are numbers of different types, they widen to a `Double` only if every element holds its value exactly. A whole number written in the literal widens, and so does a small sized integer. A variable of type `Int` doesn't:

```moxie
xs = List(1, 2.5)

println(xs)
println(xs(0) / 2)
```
**Output:**

```
List(1.0, 2.5)
0.5
```

```moxie
n Int8 = 3

println(List(n, 2.5))
```
**Output:**

```
List(3.0, 2.5)
```

```moxie
n = 3

println(List(n, 2.5))
```
**The compiler says:**

```
error: the elements of `List(...)` mix `Int` and a decimal
```

`Array` and `Set` follow the same rule, so the whole number in `Set(1, 2.5)` is stored as `1.0`:

```moxie
ys = Array(1, 2.5)

println(ys)
println(Set(1, 2.5))
```
**Output:**

```
Array(1.0, 2.5)
Set(1.0, 2.5)
```

Elements of different types that aren't numbers never widen. `List(1, "a")` is an error. To mix them on purpose, name a union in the annotation, and each element converts into it:

```moxie
xs List[Int | String] = List(1, "a")

println(xs)
```
**Output:**

```
List(1, "a")
```

## Quick reference

- **Widens without a cast:** a narrower sized integer into a wider one (`Int8` into `Int16`), an integer of 32 bits or fewer into a `Double`, `Float` into `Double`, and a literal (within 2^53 for a `Double`).
- **Needs a `cast`:** `Int` or `Int64` with a `Double` (unless the value is a literal within 2^53), `Int8` with `UInt8`, and any narrowing such as `Int16` into `Int8`.
- **Checked at run time:** `cast` and `try_cast` narrow a value; `try_cast` gives a `Result` so you can handle the failure.
- **Collections:** elements widen to `Double` only when each one fits exactly. Different non-number types need a union annotation.

The [Spec](../spec.html#s6) has the complete rules, including `Decimal`. The [Numbers](04-numbers.html) lesson introduces the basics.

---

[← Where to go next](64-where-to-go-next.html) · [Contents](./) · [Algebraic data types →](79-algebraic-data-types.html)
