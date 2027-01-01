---
layout: default
learn: true
title: "Atoms and futures · Moxie Mixer’s Guide"
---
# 40. Atoms and futures

In the Spec: [Atoms, futures, channels, timers](../spec.html#s18)
{: .specref}

Channels send messages. Two other tools cover the rest of what concurrent programs need: an *atom* is a single shared value that fibers can read and update safely, and a *future* is a value that will be available later.

## Atoms: a shared value

An `Atom` holds one value. `@` reads it, `swap` updates it by applying a function to the old value, and `reset` replaces it:

```moxie
counter = Atom[Int](0)
\swap(counter, _ + 1)
\swap(counter, _ + 1)

println(@counter)
```
**Output:**

```
2
```

An atom is the one kind of shared, changeable thing in moxie. It is safe because the update is a single step: `swap` takes the old value and a *pure* function, stores the new value, and returns it. The function must not wait or have effects, so nothing else can slip in between reading the old value and writing the new one. That safety depends on fibers taking turns on one thread: with two threads running at once, two swaps could read the same old value and one update would be lost. Moxie has one thread, so the step is never interrupted (see Fibers and channels, One thread).

`swap` returns the new value. Extra arguments come after the function, and the function receives the old value first, followed by them in order:

```moxie
fn mul3(x Int, a Int, b Int) Int
  x * a + b

hits = Atom[Int](0)

println(swap(hits, mul3, 2, 1))
println(swap_vals(hits, mul3, 3, 0))
println(compare_and_set(hits, 1, 9))
println(@hits)
```
**Output:**

```
1
(1, 3)
false
3
```

`swap_vals` returns `(old, new)`. `compare_and_set(atom, expected, new)` stores `new` only if the current value equals `expected`, and returns `true` or `false`. The extra arguments may have different types, one for each parameter, and `reset` still takes a single value.

A [placeholder](../fp.html#placeholder) call does the same job when the old value belongs somewhere other than first:

```moxie
fn add(x Int, y Int) Int = x + y
hits = Atom[Int](0)
a = swap(hits, _ + 1)
b = swap(hits, add(_, 5))

println("$a $b ${@hits}")
```
**Output:**

```
1 6 6
```

An atom can be shared between fibers, which is what makes it useful for a counter that several workers bump:

```moxie
fiber fn worker(n Int, total Atom[Int], done ChanW[Int]) Unit
  \swap(total, _ + n)
  \write(done, n)
total = Atom[Int](0)
rx, tx = Chan[Int][4]()
for n in 1..3
  go worker(n, total, clone(tx))
go worker(4, total, move tx)
for v in rx
  println("worker $v finished")

println(@total)
```
**Output:**

```
worker 1 finished
worker 2 finished
worker 3 finished
worker 4 finished
10
```

The order of the "finished" lines can vary from one run to the next. The final total never does: 1 + 2 + 3 + 4 is 10, however the fibers interleave.

## Guarding an atom

Give an atom a `valid:` function and every new value is checked before it is stored. A value that fails the check ends the fiber with a message and leaves the atom as it was, since breaking the rule is a bug. When rejection is an expected outcome, `try_swap`, `try_swap_vals`, and `try_reset` give back a `Result`, and `set_validator(atom, f)` adds a validator to an atom that already exists. The current value must pass it. `get_validator(atom)` returns `Some(f)` or `None`, and `unset_validator(atom)` removes the validator:

```moxie
level = Atom[Int](0, valid: (n) -> n in 0..100)

println(swap(level, _ + 30))
println(try_swap(level, _ + 90))
println(try_reset(level, 50))
println(@level)
```
**Output:**

```
30
Err(Error(code: 6, message: "rejected by the Atom's valid check"))
Ok(50)
50
```

## Watching an atom

`on_change(atom, handler)` calls `handler(old, new)` after any write that changes the value:

```moxie
fn note(old Int, new Int) Unit
  println("$old -> $new")

level = Atom[Int](0)
tok = on_change(level, note)
\swap(level, _ + 30)
\reset(level, 30)
\swap(level, _ + 5)
off_change(level, tok)
\reset(level, 0)

println(@level)
```
**Output:**

```
0 -> 30
30 -> 35
0
```

Writing the same value again is silent: `reset(level, 30)` above changed nothing, so it printed nothing. `off_change` stops the watching.

## Futures: a value that arrives later

A `Future` is a pair of ends, like a channel, but it carries *one* value, once. The writing end `resolves` it (or `rejects` it with an error), and the reading end can look at its state:

```moxie
r, w = Future[Int]()
resolve(w, 42)
when @r
  Pending -> println("waiting")
  Resolved(v) -> println("answer $v")
  Rejected(e) -> println(e.message)
```
**Output:**

```
answer 42
```

The reading end's type is `FutureR[Int]` and the writing end's is `FutureW[Int]`. `@r` reads the state without waiting: it is `Pending` until something resolves or rejects it, and then it stays that way for ever.

A future is the natural way to hand a fiber the job of computing one answer:

```moxie
fiber fn compute(n Int, out FutureW[Int]) Unit
  resolve(out, n * n)
r, w = Future[Int]()
go compute(12, move w)
sleep(20ms)
when @r
  Pending -> println("still working")
  Resolved(v) -> println("result $v")
  Rejected(e) -> println(e.message)
```
**Output:**

```
result 144
```

## Which to use

| You want | Use |
|---|---|
| a stream of messages between fibers | `Chan` |
| one answer, computed elsewhere | `Future` |
| a counter or setting several fibers share | `Atom` |
| to wait for the first of several events | `select` |

---

[← Waiting on several things: select, timers, and cancelling](23-select-timers-cancel.html) · [Contents](./) · [Session types: a channel that remembers the conversation →](52-session-types.html)
