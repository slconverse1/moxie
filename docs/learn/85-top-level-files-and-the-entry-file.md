---
layout: default
learn: true
title: "Top-level files, the entry file, startup, and shutdown · Moxie Mixer’s Guide"
---
# 12. Top-level files, the entry file, startup, and shutdown

In the Spec: [Source, blocks, bindings](../spec.html#s1), [The Moxie Runtime](../spec.html#s4), [Packages, modules, imports, exports, linking](../spec.html#s5)
{: .specref}

A moxie program is made of files. Each file has a top level, the lines that aren't inside a function, a type, or an indented block, and those lines run or are bound when the program starts. This lesson covers how the top level of each file behaves, how `=` binds names there, and the order in which a program starts. You will see `import` in the examples. It brings in another file or package, which the [packages lesson](27-packages.html) covers in full.

## The top level of a file

Two kinds of file treat their top level differently.

The top level of a library file is *module level*. A name bound there is bound once, and every function in the package can read it. Binding it again is an error.

The top level of the entry file, the file that `moxie run` starts, behaves like the body of `main`, so a name can be bound again there:

```moxie
n = 1
n += 1

println(n)
```
**Output:**

```
2
```

That is allowed only while no function reads the name. Once a function has read a top-level name, the name can't be bound again below that function, because the function would quietly see a different value:

```moxie
total = 10
fn show() Int = total
total = 11

println(show())
```
**The compiler says:**

```
error: `total` is read by function `show` (line 2), so this later binding would not be the one it sees: give it a new name
```

## What `=` does

`x = e` means different things depending on where it is written.

| Where it is written | What it does |
|---|---|
| Inside a function or block | Binds a new local `x`. It can hide a top-level name with the same name, and the top-level name is unchanged. |
| The top level of a library file | Binds a module-level `x` once. A second binding of the same name is a compile error. |
| The top level of the entry file | Binds `x`, and a later `x = e` or `x += e` rebinds it, as long as no function has read `x` yet. |

A local binding hides the module-level name inside its own scope:

```moxie
x = 1

fn f() Int
  x = 5
  x

println(f())
println(x)
```
**Output:**

```
5
1
```

Inside `f`, the `x = 5` is a new local, so the `x` at the top level is still 1 afterward.

## Startup

When a program starts, the runtime runs the top level of every file in the program before it runs the entry file. The order follows the imports: a package runs after the packages it imports, and a package that is imported twice runs once. Here is a program with two packages, where `outer` imports `inner`:

**`inner.mxi`**

```moxie

println("inner: module level")

init
  println("inner: init")

export fn greeting() String = "hi"
```
**`outer.mxi`**

```moxie
import inner

println("outer: module level")

init
  println("outer: init")

export fn hello() String = inner.greeting()
```
```moxie
import outer

println("main: module level")
println(outer.hello())
```
**Output:**

```
inner: module level
inner: init
outer: module level
outer: init
main: module level
hi
```

`inner` starts first because `outer` imports it. Within each file, the module-level lines run first and then its `init` blocks, so `inner: init` comes before `outer: module level`. The entry file's own lines run last, after every package has started.

Module-level code and `init` blocks can create atoms, but they can't start a fiber with `go`, park, or create channels, timers, or futures. Those need a running fiber, and the entry file is the first one. So a package that needs a channel creates it inside a function, which runs later.

## The entry file

The entry file is the file that `moxie run` starts. Its statements run in order, after every package has started. Its names follow the rules for a function body, and `args` and `env` are available there. It is also where you read configuration that the rest of the program depends on, since everything else has already started by then.

## Shutdown

A program ends in one of two ways. The entry file can finish, or a fault can stop the program. When the entry file finishes, the program ends, and any fiber still running is stopped before it does more work, so a fiber that hasn't finished never gets to report anything. A fault, such as a division by zero, aborts the whole program: the runtime prints the fiber and the line where it happened, and exits with status 1. The fault is reported; the runtime doesn't try to carry on past it. [Fibers and channels](22-fibers-and-channels.html) explains how fibers run together, and [Errors in larger programs](26-errors-in-larger-programs.html) shows how a program handles the failures it expects.

## Everything is an expression

The top level is made of the same expressions as the rest of a program: a binding, an `if`, a `for`, or a block all produce a value. [Values and names](03-values-and-names.html) shows the first of these, and the lessons that follow show the rest.

---

[← Loops](07-loops.html) · [Contents](./) · [Functions →](08-functions.html)
