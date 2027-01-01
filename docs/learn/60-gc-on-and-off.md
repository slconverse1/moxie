---
layout: default
learn: true
title: "Moxie with GC on and off, side by side · Moxie Mixer’s Guide"
---
# 81. Moxie with GC on and off, side by side

In the Spec: [Memory model: the `strings` and `temps` stacks, resets, and the heap](../spec.html#s3), [Departures from compile-time type safety](../spec.html#s28)
{: .specref}

Moxie is one language with two modes. The same language runs with GC off, where sizes are worked out ahead of time, or with GC on, where one shared heap and a generational collector manage memory. This lesson lists what changes between the modes, with a short example of each, so you can read code written for either one. Every example below runs in both modes.

Patterns, pipes, generics, interfaces, results, fibers, and channels are the same in both modes. Only the memory model changes, and with it a good deal of what the language has to forbid. A program written for GC off that leans on `String[n]`, `readonly` strings, `copy`, fixed capacities, or pools needs edits to run with GC on.

## Collections grow

**With GC off.**

A `List`, `Dict`, or `Set` has a capacity, written in brackets when you create it, and adding a key to a full `Dict` aborts the program. `set(d, k, v)` updates the Dict in place when nothing else holds it. To keep the old Dict, spread it into a new literal, which is sized to fit:

```moxie
d = Dict[String, Int][1]("a" -> 1)

println(Dict(d*, "b" -> 2))
```
**Output:**

```
Dict("a" -> 1, "b" -> 2)
```


**With GC on.**

A `List`, `Dict`, or `Set` grows as needed. A size in brackets is only a hint for how much room to start with:

```moxie
xs = List(1, 2)
xs += 3
xs += 4

println(xs)
println(xs.len())
```
**Output:**

```
List(1, 2, 3, 4)
4
```


**With GC on.**

`Array` carries its sizes in their types, and its elements are persistent: an update shares most of its storage with the old array.

**With GC off.**

`Array` carries its sizes in their types, since it is a flat block.


## Updates share structure

**With GC on.**

With GC on, `List`, `Array`, `Dict`, `Set`, and `Ring` are persistent: an update builds a new version that shares most of its storage with the old one, so holding on to old versions costs very little. A `Dict` keeps its insertion order, and updating a key keeps its place. A `Ring` drops its oldest item when it is full:

```moxie
a = List(1, 2, 3)
b = a + 4

println(a)
println(b)

d = Dict("x" -> 1, "y" -> 2)
e = Dict(d*, "z" -> 3)

println(e)

r = Ring[Int](2)
r = r + 1
r = r + 2
r = r + 3

println(r)
```
**Output:**

```
List(1, 2, 3)
List(1, 2, 3, 4)
Dict("x" -> 1, "y" -> 2, "z" -> 3)
Ring[2](2, 3)
```


**With GC off.**

With GC off, a daemon's cycle ends with a reset that empties the `strings` and `temps` stacks, so a value built in a cycle is used within that cycle. [The daemon section of lesson 23](23-select-timers-cancel.html) shows the reset and the rules it implies.

With GC off, a `List` is a block of storage with a fixed capacity, the room for its elements. An update that fits in that room does not need new memory, so there is no new object each time. It depends on whether another name still holds the old value:

- If the old value is no longer needed, `xs = xs + 4` writes into the same block.
- If another name still holds it, the update copies the list into a new block, so each name keeps its own value. Here `a` is still used after the update, so it keeps its three elements:

```moxie
a = List[Int][4](1, 2, 3)
b = a + 4

println(a)
println(b)
```
**Output:**

```
List(1, 2, 3)
List(1, 2, 3, 4)
```

An update that would go past the capacity aborts the program, as the `Dict` example above shows for a full `Dict`. Here the old value is not used again, so the same block is updated in place:

```moxie
xs = List[Int][4](1, 2, 3)
xs = xs + 4

println(xs)
```
**Output:**

```
List(1, 2, 3, 4)
```


## One kind of string

**With GC off.**

Text with GC off comes in more than one form. A `String[n]` holds at most `n` bytes and lives wherever the value that holds it lives, and a `readonly` string lasts for the whole program:

```moxie
name String[8] = "Ada"

println(name)
println(len(name))
```
**Output:**

```
Ada
3
```


**With GC on.**

With GC on, there is a single `String` type. There is no `String[n]`, no `readonly`, and no "lasts until the next reset":

```moxie
name = "Ada"

println(name)
println(len(name))
```
**Output:**

```
Ada
3
```


## Closures can go anywhere

**With GC on.**

A function type with GC on is just its signature, so a [closure](../fp.html#closure) can be stored in a `Dict`, a tuple field, or a channel, and a function can return a different closure from each branch:

```moxie
fn pick(flag Bool, k Int) (Int) -> Int
  when flag
    true -> (n) -> n + k
    false -> (n) -> n * k

fns = List(pick(true, 3), pick(false, 3))

println("${fns(0)(10)} ${fns(1)(10)}")
```
**Output:**

```
13 30
```


**With GC off.**

A closure with GC off has a size that depends on what it captures, so the compiler keeps closures where it can measure them. A function can be passed down to another function and called there, but it can't be stored in a `Dict` or returned from different branches. The next best thing is data that names the behavior:

```moxie
enum Op deriving show
  Add
  Mul

fn apply(op Op, k Int, n Int) Int
  when op
    Add -> n + k
    Mul -> n * k

println
  apply
    Add
    3
    10

println
  apply
    Mul
    3
    10
```
**Output:**

```
13
30
```


## Streams

**With GC on.**

A stream can be returned from a function, unless it borrows a resource such as an open file.


**With GC off.**

A stream works in place over what it reads from, so it can be passed down but not returned, and the pipeline is finished inside the function that built it.


## Resources and fibers

**With GC on.**

Atoms, channels, timers, and futures can be created anywhere, loops included. Ownership and moves work as before. Fibers are created on demand, with no slots reserved in advance, and a cap is optional.


**With GC off.**

Atoms, channels, timers, and futures are [counted resources](53-limits-pools-memory.html): the compiler adds them up before the program starts, so they can't be created in a loop whose count it can't bound. Fibers have slots, one pool per fiber function.


## Pauses and failure

**With GC on.**

The collector works in short slices, so pauses are short, not zero. A full heap ends the program, and a structure that keeps growing can use up memory even though the collector is running.


**With GC off.**

With no collector there are no collector pauses at all. What replaces them is a startup tally: a program that does not fit its memory budget doesn't start.


## Choosing

Reach for GC off when you need a program whose worst case is known before it runs: firmware, a service with a fixed budget, anything where a pause is a bug. Reach for GC on when you want the language without the bookkeeping. Both read the same, and a program that avoids the features above runs in both.

---

[← Byte streams: Reader and Writer](65-byte-streams.html) · [Contents](./) · […moxie: the rest of the moxie toolbox →](66-the-rest-of-moxie.html)
