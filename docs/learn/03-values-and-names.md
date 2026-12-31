---
layout: default
learn: true
title: "Values and names · Moxie Mixer’s Guide"
---
# 5. Values and names

In the Spec: [Principles](../spec.html#s0), [Source, blocks, bindings](../spec.html#s1), [Names and keywords](../spec.html#s2), [Memory model: the `strings` and `temps` stacks, resets, and the heap](../spec.html#s3)
{: .specref}

A moxie program is mostly *values* and the *names* you give them. This lesson covers the building blocks: how to bind a name, what kinds of value there are, and the one rule about names that surprises people coming from other languages.

## Binding a name

`name = value` binds a name to a value. After that, the name stands for the value:

```moxie
width = 4
height = 5
area = width * height

println("area is $area")
```
**Output:**

```
area is 20
```

There is no keyword like `let` or `var`: a line that starts with a new name and `=` is a binding. Names start with a lowercase letter or an underscore, and continue with letters, digits, and underscores: `width`, `total_2`, `_scratch`. Type names, such as `Int` and `String`, start with a capital letter. The convention is `snake_case` for values and functions and `CamelCase` for types.

## Every value has a type

Each value has a *type*, and the compiler works out the type from the value. You rarely write it:

```moxie
count = 3
price = 9.5
label = "apples"
ready = true
initial = 'A'

println("$count $price $label $ready $initial")
```
**Output:**

```
3 9.5 apples true A
```

Here `count` is an `Int` (a whole number), `price` is a `Double` (a number with a fraction), `label` is a `String` (text), `ready` is a `Bool` (`true` or `false`), and `initial` is a `Char` (one character, in single quotes). A double-quoted `"A"` is a `String` of one character and a single-quoted `'A'` is a `Char`; they are different types and don't mix.

You can write the type if you want to, after the name:

```moxie
count Int = 3
price Double = 9.5

println("$count $price")
```
**Output:**

```
3 9.5
```

The type comes before the `=` and has no colon: moxie declarations never use colons. Writing the type is how you ask for a particular one (a small integer type, say) and how you document a binding whose type isn't obvious. When the type is written, the compiler checks the value against it:

```moxie
count Int = "three"
```
**The compiler says:**

```
error: mismatched types: expected `Int`, found `String`
```

## Reading a shadowed name with a label

A nested block may declare a name that an enclosing scope already has. The new name hides the outer one for the rest of the block, and that's allowed. To read the hidden name, put a label before the scope that owns it, and write `name@label`:

```moxie
f: fn pick(flag Bool) Int
  x = 1
  r = if flag
    x = 2
    x + x@f
  else
    x
  r

println(pick(true))
println(pick(false))
```
**Output:**

```
3
1
```

`x@f` reads the `x` that belongs to `pick`'s own scope, so `2 + 1` gives 3. The lookup goes down into the labelled scope and never walks upward, and `x@` on its own reads a module-level `x`, past any shadow.

Labels are read-only. `x@f = 50` is a compile error, because it would change a binding that belongs to another scope. A loop that needs to accumulate into an outer value starts its own copy with `in`, and hands the result back with `else`, as the [loops lesson](07-loops.html) shows.

## Immutability: names are fixed to their values

Values never change in moxie. There is no way to reach into `count` and alter it. What you can do is bind the name again, to a new value:

```moxie
x = 5
x = x + 1

println(x)
```
**Output:**

```
6
```

`x = x + 1` doesn't mutate anything: it makes a new binding of `x` whose value is computed from the old one. Because this is so common, there are short forms: `x += 1` means `x = x + 1`, and likewise `-=`, `*=`, `/=`, and `%=`. `x++` and `x--` add and subtract one:

```moxie
count = 10
count += 5
count -= 3
count *= 2
count += 1

println(count)
```
**Output:**

```
25
```

At the top level of a program, and inside any block, a name can be bound again like this. A binding in a *deeper* block, such as the inside of an `if`, hides the name only within that block. This is the rule that surprises people:

```moxie
n = 1
if true
  n = 2

  println("inside: $n")

println("outside: $n")
```
**Output:**

```
inside: 2
outside: 1
```

The inner `n = 2` made a new `n` that exists only inside the `if`. The outer `n` is untouched. To start the inner name from the outer value, write `in n` on the block's first line. The [lesson on loops](07-loops.html) shows how a loop hands a value back with `else`, and the [lesson on functions](08-functions.html) explains why a function sees only the names bound above it.

## Immutability: sharing and in-place updates

Immutability is what makes sharing safe. Values can have more than one name, because no name can change them. `b = a` gives `b` the same value as `a`. Nothing is copied, and neither name can change the value:

```moxie
a = Array(1, 2, 3)
b = a
a(1) = 20

println(a)
println(b)
```
**Output:**

```
Array(1, 20, 3)
Array(1, 2, 3)
```

The assignment `a(1) = 20` built a new array for `a`, and `b` still holds the old one. Underneath, the compiler may reuse the storage of the old array instead of copying it, but only when nothing else can still see the old value: no other name, slice, Atom, channel, or closure that is read later, and no later use of the old value on any path. You can't tell the difference between a copy and a reuse, so the choice is the compiler's. With GC off the reuse is a guarantee; with GC on the compiler may do it. A [`mutable` block](56-mutable-blocks.html) writes in place in both modes.

## Several names at once

A binding can take several names on the left, matching several values on the right. This is a *tuple* binding. It is also how you swap two values, with no temporary:

```moxie
a, b = 1, 2

println("$a $b")

a, b = b, a

println("$a $b")
```
**Output:**

```
1 2
2 1
```

The right-hand side is worked out completely before either name is rebound, which is why the swap works. Tuples have [their own lesson](12-tuples.html).

## Ignoring a value

A lone underscore `_` is a name that is never bound. Use it where a value must be accepted but isn't wanted:

```moxie
first, _ = 10, 20

println(first)
```
**Output:**

```
10
```

## Everything is an expression

Most things in moxie produce a value, including `if`, `when`, `for`, and a block marked `do`. That is why you will see `label = if ...` and `area = do ...` throughout this course. The next lessons show each one.

---

[← Strict and free style](60-strict-and-free-style.html) · [Contents](./) · [Numbers →](04-numbers.html)
