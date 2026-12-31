---
layout: default
learn: true
title: "Call by value, reference, name, and need · Moxie Mixer’s Guide"
---
# 18. Call by value, reference, name, and need

In the Spec: [Functions](../spec.html#s10)
{: .specref}

A function receives its arguments in one of several ways, and the choice decides what the caller sees and when the work happens. The four ways have names, and moxie almost has all of them: *call by value* is the default, *call by reference* is the `ref` parameter, *call by name* is the `lazy` parameter, and *call by need* is a `lazy` binding, which a function can also use on a parameter (see below). Moxie has three of the four as parameter modes; call by need for a parameter is one line you write yourself. Each one is a different answer to two questions: whose variable does the function change, and how often is the argument computed?

## Eager and lazy, in general

Most arguments are evaluated before the call: that is eager. Some are left unevaluated until the function needs them: that is lazy. The rest of this lesson shows where each choice comes from. The detailed rules for when work happens are in [Eager and lazy evaluation](69-eager-and-lazy-evaluation.html), which comes before the pipelines that depend on them.

## Call by value

The default. The argument is computed once, before the call, and the function gets its own copy. Nothing the function does can change the caller's variable.

```moxie
fn add_one(x Int) Int
  x = x + 1
  x

count Int = 1

println(add_one(count))
println(count)
```
**Output:**

```
2
1
```

The function changed its own copy. The caller's `count` is still 1.

## Call by reference

A parameter marked `ref` gives the function the caller's variable. Moxie does this by copying the value in, letting the function change it, and copying the final value back when the function returns. The caller marks the call with `ref` too, so the change is visible where the call is written.

```moxie
fn bump(ref n Int) Unit
  n = n + 1

count Int = 1
bump(ref count)

println(count)
```
**Output:**

```
2
```

[Truth and choices](06-truth-and-choices.html) covers `ref` in more detail. The point here is the name: the function is given a reference to the caller's variable, not a copy of its value.

## Call by name

A parameter marked `lazy` receives the argument as an expression, not a value. The argument is computed each time the function reads the parameter, so a parameter used twice is computed twice:

```moxie
impure fn noisy(n Int) Int
  println("evaluating $n")

  n * 10

fn twice_by_name(lazy x Int) Int
  x + x

println(twice_by_name(noisy(3)))
```
**Output:**

```
evaluating 3
evaluating 3
60
```

Call by name lets a function decide whether, and how often, an argument is used. It is also the way to pass code that should run only on demand, which is why it pairs with the lazy forms in the last lesson.

A word of warning for readers coming from other languages. In many languages with lazy arguments, such as Haskell, a lazy argument is call by need: it's computed at most once and shared. Moxie's `lazy` parameter is call by name, the way Scala's `=>` parameters are. A lazy parameter is never cached, so `x + x` computes the argument twice, as the example above showed.

## Getting call by need for a parameter

A function can turn a lazy parameter into call by need by binding it to a `lazy` name inside the function. The binding runs the argument on its first read and keeps the value:

```moxie
impure fn noisy(n Int) Int
  println("evaluating $n")

  n * 10

fn twice_by_need(lazy x Int) Int
  lazy once = x
  once + once

println(twice_by_need(noisy(3)))
```
**Output:**

```
evaluating 3
60
```

`once` is a `lazy` binding, so its initializer `x` runs when `once` is first read, and the second read uses the same value. The binding belongs to one call, so each call computes the argument once. Without it, the same function computes the argument twice.

## Call by need

Call by need computes a value the first time it is needed, and then keeps it. A `lazy` binding is call by need: its initializer is pure, it runs on the first read, and every later read uses the same value. A `lazy` parameter is call by name, so it runs again on each read; to give it call by need, bind it inside the function with `lazy v = x`. A `lazy` property and a `lazy` field of a tuple work the same way for a stored value.

```moxie
fn read_once(d Int) Int
  lazy v = 100 / d
  v + v

println(read_once(4))
```
**Output:**

```
50
```

The division runs once, and both reads use its result. Call by name would compute it twice, and call by value would compute it before the call even if the function didn't read it.

## Lazy bindings, lazy fields, and cycles

A `lazy` binding and a `lazy` field both store an expression and run it on the first read. Because nothing runs until it is read, a value can refer to something that is defined later, or to itself. That is what makes cycles possible, and the rules depend on when a read happens.

### A binding can wait for a name defined later

A top-level name can be declared with `forward` and defined later. A `lazy` binding that reads it is fine, since the read happens after the definition:

```moxie
forward y Int
lazy x = y + 1
y = 4

println(x)
```
**Output:**

```
5
```

### A value can refer to itself through a lazy field

A `lazy` field takes its argument unevaluated, so a tuple can hold a reference to a value built from itself. Here `ones` is a stream whose tail is `ones` again:

```moxie
tuple Stream(value Int, lazy rest Stream)

forward ones Stream
ones = Stream(1, ones)

fn total(n Int, s Stream) Int
  if n == 0
    0
  else
    s.value + total(n - 1, s.rest)

println(total(4, ones))
```
**Output:**

```
4
```

`Stream(1, ones)` doesn't read `ones`; it stores the argument as a thunk. Reading `s.rest` runs that thunk, which gives back the same `ones`. The stream has no end, so `total` stops at its count, not at the stream.

Two types can refer to each other the same way:

```moxie
forward tuple Pal
tuple Person(name String, lazy pal Pal)

tuple Pal(name String, lazy who Person)

forward a Person
forward b Pal
a = Person("ann", b)
b = Pal("bo", a)

println(a.pal.who.name)
```
**Output:**

```
ann
```

Two nodes can also point at each other, the way the instances in a doubly linked structure do. Each `next` is a lazy field, so neither constructor reads the other node, and both values exist before either is read:

```moxie
tuple Node(value Int, lazy next Node)

forward first Node
forward second Node
first = Node(1, second)
second = Node(2, first)

println(first.next.value)
println(first.next.next.value)
```
**Output:**

```
2
1
```

### A cycle with no way out is refused when it is eager

If an eager definition reads the cycle, the compiler refuses the program, since the read happens before the name has a value:

```moxie
forward y Int
lazy x = y + 1
y = x

println(y)
```
**The compiler says:**

```
error: `x` reads the forward name `y` before its definition (line 1): call it after `y` is bound
```

The checker follows reads through `lazy` bindings and through functions, so a cycle is refused even when the branch that makes the cycle would not run. That is the price of a check that can't run the program.

### A lazy cycle fails when it is read

Two lazy bindings that read each other are not refused, because each is fine on its own. The program fails only when the cycle is actually read, with a message that names the binding:

```moxie
forward y Int
lazy x = y + 1
lazy y = x

println(x)
```
**The compiler says:**

```
abort in fiber main (line 2): circular dependency: `x` reads itself while it is being computed, so it has no value yet
```

A lazy field that reads itself behaves the same way: `tuple T(lazy s Int = s + 1)` builds fine, and reading `s` is the error.

## Comparing the four

| Way | When the argument runs | Can the function change the caller's variable? | Keyword |
|---|---|---|---|
| Call by value | once, before the call | no | (none) |
| Call by reference | once, before the call | yes | `ref` |
| Call by name | at each read | no | `lazy` parameter |
| Call by need | at the first read, once | no | `lazy` binding |

## What to remember

- The default is call by value: a copy, computed once, before the call.
- `ref` gives the function the caller's variable, and the caller writes `ref` too.
- `lazy` on a parameter is call by name: computed at each use, and never cached.
- `lazy` on a binding is call by need: computed at the first use, then kept.
- To get call by need for a parameter, bind it inside the function: `lazy once = x`.
- A lazy binding or field can wait for a name that is defined later, and a value can refer to itself through a lazy field.
- An eager read of such a cycle is a compile error. A lazy cycle that is read fails with a circular-dependency message.

---

[← Generic functions](11-generics.html) · [Contents](./) · [Decorators →](92-decorators.html)
