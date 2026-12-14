---
layout: default
title: "FP Overview · Moxie"
---
# FP Overview

This page explains the functional terms that moxie uses, in general terms, and then says how moxie does each one. Each term has its own section, so the [Intros](index.html) and Guides can link to it. Every section links to the [Mixer's Guide](learn/) lessons that show it in code. Terms marked (GC on) work only in GC on.

## 1. Values and functions

### Immutability {#immutability}

A value never changes once it exists. Writing `x = 5` states that `x` is 5 from then on, as in a proof. "Updating" something means building a new value and rebinding a name to it: `p.score += 10` rebuilds `p`, and `list += 4` builds a longer list. Names can be rebound, but values cannot change. Because of this, a value can have several names. After `b = a`, both names refer to the same value, and changing `a` later (by rebinding it) leaves `b` pointing at the old value. An in-place update such as `a(1) = 20` is a rebinding in the program's eyes, and the compiler may reuse the old value's storage only when nothing else can still see that value. With GC off this reuse is a guarantee; with GC on the compiler may do it. Either way the immutability claim holds, and a *[mutable block](learn/56-mutable-blocks.html)* writes its variables in place, and the writes stay inside the block. See *[Immutability: names are fixed to their values](learn/03-values-and-names.html)*, *[Immutability: sharing and in-place updates](learn/03-values-and-names.html)* and *[Lists](learn/15-lists.html)*.

### Expressions {#expression}

Most things produce a value: an `if`, a `when`, a block. You combine values into bigger values instead of changing them step by step. See *[Truth and choices](learn/06-truth-and-choices.html)*.

### Names and binding order {#binding-order}

Read `x = 5` as a statement of equality, not as a box that changes. A function sees only the names bound above it in its file, and `x@` reads a module-level name even where a local shadows it. A function keeps the values it saw when it was written. A function can call only functions declared above it, and two that call each other need a `forward fn` signature first; the same goes for types, with `forward tuple` or `forward enum`. The top level of a library file is module level: each name is bound once and every function below can read it. The top level of the entry file behaves like the body of `main`, so `x = 5` followed by `x += 1` is ordinary rebinding. Two tools reach outer bindings: an `in` line at the start of a block starts a local copy of an outer variable without changing the outer one, and `name@label` reads a local of a labelled enclosing scope. See *[Values and names](learn/03-values-and-names.html)* and *[Functions](learn/08-functions.html)*.

### Higher-order functions {#higher-order}

A function can be stored, passed and returned like any other value. A function that takes or returns a function is higher-order. See *[Functions](learn/08-functions.html)* and *[Anonymous functions and closures](learn/09-lambdas-and-closures.html)*.

### Closures {#closure}

A function can remember the names around it where it was written. The captured values are copied, and that captured data travels with the function. A closure can capture plain data, but not a resource with one owner such as a channel end or a file. A closure can keep private state that no other code can name, which is how moxie hides state without objects (see [Encapsulation](#encapsulation)). Where closures can be stored depends on the mode (see [Limits](#limits)). See *[Anonymous functions and closures](learn/09-lambdas-and-closures.html)*.

### Pattern matching {#pattern-matching}

Instead of a chain of `if`s that test a value's shape, you write one case per shape and the compiler checks that the cases cover them all. A pattern describes a shape and names its parts at the same time. See *[Patterns](learn/19-patterns.html)* and *[Binary patterns and type tags](learn/51-binary-patterns-and-type-tags.html)*.

### Recursion {#recursion}

Without changing variables, a loop becomes a function that calls itself. A loop and a recursive function are two ways of writing the same thing. A recursion that isn't a tail call uses one stack frame per call, and the stack is large but finite. See *[Recursion and function clauses](learn/10-recursion-and-clauses.html)* and *[Loops](learn/07-loops.html)*.

### Tail calls {#tail-call}

A call in tail position is one where nothing is left to do after it returns. Moxie makes a tail call reuse the function's frame, so the recursion can run as long as it needs. The `tailrec` marker makes the compiler check that a recursion really is a tail call. Without a tail call, a deep recursion runs out of stack, and the running fiber aborts with a stack-overflow diagnostic. See *[Recursion and function clauses](learn/10-recursion-and-clauses.html)*.

### Map, filter and fold {#map-filter-fold}

These three replace most explicit loops over a collection. `map` transforms each element, `filter` keeps some, and `fold` (called `reduce` in moxie) combines them into one value. See *[Lists](learn/15-lists.html)* and *[Pipelines and streams](learn/21-streams-and-pipelines.html)*.

### Composition {#composition}

Composition joins two functions into one. `~>` is forward composition: `f ~> g` means "apply `f`, then `g`." `~>` applies stages in the order you write them, so for backward composition you write the stages in reverse. For mathematical order, `compose` takes any number of functions and applies the last one first: `compose(f, g, h)(x)` is `f(g(h(x)))`. A chain of functions passed to `compose` must all take and return the same type. See *[Values, purity, and composing functions](learn/36-purity-and-composition.html)*.

### Combinators {#combinator}

A combinator is a function that builds a new function out of other functions and has no free names of its own. `identity(x)` returns `x`, `const(x)` returns a function that always gives `x`, and `flip(f)` swaps the arguments of `f`. Composition is a combinator too. The standard package `fp.combinators` adds `I`, `K`, `S`, `B`, `C`, `on`, and the fixpoint `fix`. See *[Values, purity, and composing functions](learn/36-purity-and-composition.html)*.

### Pipes {#pipe}

`|>` passes a value into a call: `xs |> f()` passes `xs` into `f`. The compiler places the piped value in the first or last mandatory parameter, whichever fits. If both fit, the call is ambiguous and you mark the slot with `&`. A middle slot also needs `&`. See *[Pipe slots and caching](learn/50-pipe-slots-and-caching.html)*.

### Placeholders {#placeholder}

`_` marks where a value goes in a call, so `map(double, _)` is a function that waits for its list. `_1` and `_2` name the first and second of two or more. Placeholders are legal only where a function type is expected or in a partial call. See *[Values, purity, and composing functions](learn/36-purity-and-composition.html)*.

### Partial applications {#partial-application}

Calling a function with some arguments and leaving the rest for later. In moxie a partial call is written with placeholders: `log("ERROR", _)` is a function that takes the message, and `fn times10 = multiply(_, 10)` names it. Because every function takes its parameters as one bundle, partial application comes from the placeholder call rather than from currying. See *[Values, purity, and composing functions](learn/36-purity-and-composition.html)*.

### Currying {#currying}

A function of several arguments written as a chain of one-argument functions, so `f(a)(b)` calls it. Moxie's functions take all their arguments at once. When you want classic currying, the prelude's `curry(f)` makes a curried version of a function with any number of parameters, and `uncurry[n](g)` goes the other way. See *[Values, purity, and composing functions](learn/36-purity-and-composition.html)*.

### Purity {#purity}

A pure function returns the same result for the same arguments and does nothing else. `pure fn` asks the compiler to check that a function has no effects. A `pure fn` may still contain a `mutable` block (see [Local mutation](#local-mutation)), because nothing inside it can be seen from outside. See *[Values, purity, and composing functions](learn/36-purity-and-composition.html)*.

### Side effects {#side-effect}

An effect outside the function's result, such as printing, reading a channel, writing a file or swapping an `Atom`. Moxie doesn't promise purity everywhere: the compiler works out which functions have effects, and a `pure fn` must have none. There is no IO monad (see [Limits](#limits)). The lesson [Side effects and referential transparency](learn/68-side-effects-and-referential-transparency.html) covers this in full.

### Referential transparency {#referential-transparency}

You can replace a call with its result without changing the program's behavior. In an expression-based language, `f(x)` yields a result, and code can be moved, refactored and tested like mathematics. In a statement-based language, moving code is risky because statements rely on when and where they change the surrounding environment. A `pure fn` is referentially transparent by the compiler's check. Other functions are transparent only when they have no side effects, which the compiler tells you. The lesson [Side effects and referential transparency](learn/68-side-effects-and-referential-transparency.html) covers this in full.

### Laziness {#laziness}

Moxie is eager by default, so laziness is something you ask for, in four places. The first is streams: a stream is a recipe, and nothing happens until a terminal (`collect`, `sum`, `reduce`, `count`, or a `for` loop) pulls on it. Per-element stages (horizontal processing) such as `map`, `filter`, `take`, `scan` and `enumerate` are lazy, so an element that `take` or `filter` rejects is never mapped over further, and an infinite source costs nothing. Stages that need every element first (vertical processing), such as `sort` and `reverse`, collect the whole stream in a buffer. The second place is a `lazy` parameter (see [By name](#by-name)). The third is a `lazy` binding, which runs once on its first read and keeps the value, and the fourth is a `lazy` property or field of a tuple, which does the same for a stored value and can refer to a name defined later (see [Call by need](#by-need)). See *[Pipelines and streams](learn/21-streams-and-pipelines.html)* and *[More stream tools](learn/61-more-stream-tools.html)*. The lesson [Eager and lazy evaluation](learn/69-eager-and-lazy-evaluation.html) covers this in full.

### Eager evaluation {#eager}

Arguments are computed once, before the call. Eager is the default, and the exceptions are `lazy` parameters and streams; a `lazy` binding, property, or field is computed on its first read instead. See [Laziness](#laziness). The lesson [Eager and lazy evaluation](learn/69-eager-and-lazy-evaluation.html) covers this in full.

### Memoization {#memoization}

Storing a result so that the same call is not computed again. Moxie never caches behind your back: nothing is memoized automatically. A cache is something you write on purpose, and the lesson shows the ways to do it. See *[Pipe slots and caching](learn/50-pipe-slots-and-caching.html)*.

### Call-by-value {#by-value}

The default way to receive an argument. The argument is evaluated once, before the call, and the function gets its own value. Nothing it does can change your variable. The lesson [Call by value, reference, name, and need](learn/70-call-by-value-reference-name-and-need.html) covers this in full.

### Call-by-reference (`ref`) {#ref-parameter}

A parameter marked `ref`. It isn't a shared pointer. The function gets a copy, may rebind it, and when the function returns, the final value is copied back into the caller's variable. The caller writes `ref` in front of the variable, so a change is always visible at the call. A `ref` parameter the function never changes draws a compiler warning. See *[Functions](learn/08-functions.html)*. The lesson [Call by value, reference, name, and need](learn/70-call-by-value-reference-name-and-need.html) covers this in full.

### Call-by-name (`lazy`) {#by-name}

A parameter marked `lazy`. The argument isn't evaluated before the call. It is evaluated each time the function reads the parameter, with no cache, and never if the function never reads it. A lazy argument can't contain a `ref`. See [Laziness](#laziness). The lesson [Call by value, reference, name, and need](learn/70-call-by-value-reference-name-and-need.html) covers this in full.

### Call-by-need {#by-need}

By name with a cache, so the value is computed at most once. Moxie has it in a `lazy` binding (`lazy total = expr`), a `lazy` property, and a `lazy` field: each runs a pure expression on its first read and keeps the value. For a parameter, bind it inside the function with `lazy v = x`. See [Memoization](#memoization). The lesson [Call by value, reference, name, and need](learn/70-call-by-value-reference-name-and-need.html) covers this in full.

## 2. Data and types

### Common data types {#common-data-types}

Most FP languages share a core set of types, and moxie has them too:

- Numbers: `Int`, `Double`, `Decimal`, and sized integers such as `UInt8`. Arithmetic checks the types, so an `Int` and a `Double` don't combine without a conversion. See *[Numbers](learn/04-numbers.html)*.
- Strings: `String`, with interpolation such as `"hi ${name}"`. See *[Text](learn/05-text.html)*.
- Collections: `List` for ordered values, `Array` for fixed-size ones, `Dict` for key-value pairs, and `Set` for unique values. All are immutable. See *[Lists](learn/15-lists.html)*, *[Arrays](learn/16-arrays.html)* and *[Dicts and sets](learn/17-dicts-and-sets.html)*.
- Tuples and enums. See [Tuple](#tuple) and [Enum](#enum).

### Tuples {#tuple}

A tuple groups named fields into one value, the structs of moxie. A declared tuple's field can have an inline, unnamed tuple type, so the field needs no named type of its own. Tuples built from literals have their field types inferred and are shared by any literal with the same fields. See *[Tuples](learn/12-tuples.html)*.

### Unification of tuples and parameter lists {#unification}

Moxie treats a tuple and a parameter list as the same shape: a function's parameters have the same type as a tuple of those parameter types. A call with a single tuple argument unpacks into the parameters when the shapes match. Parameter modifiers such as `ref`, `lazy` and `using` have no tuple counterpart, so the match ends at them. See *[Tuples](learn/12-tuples.html)* and *[Functions](learn/08-functions.html)*. The lesson [Unifying tuples and parameter lists](learn/75-unifying-tuples-and-parameters.html) covers this in full.

### Product types {#product-type}

A value that holds several fields together, all present at once. A tuple is moxie's product type. See [Tuple](#tuple).

### Enums {#enum}

A value that is exactly one of several named cases, and each case can hold its own data. A `when` over an enum must cover every case. See *[Enums](learn/13-enums.html)*.

### Sum types {#sum-type}

A type whose value is one of several alternatives, as in an OR. An enum is moxie's sum type. See [Enum](#enum) and [Algebraic data types](#algebraic-data-types).

### Algebraic data types {#algebraic-data-types}

Data built by combining sum types (one of several cases) and product types (several fields together). In moxie, enums are the sums and tuples are the products. A `when` over an enum takes the value apart, and the compiler checks that every case is handled. See [Enum](#enum) and [Tuple](#tuple).

### Options {#option}

A value that may be absent is an `Option[T]`, which is either `Some(value)` or `None`. Moxie has no `null`, so the type says that a value may be missing and the compiler makes the caller handle it. See *[Missing values and failures: Option and Result](learn/14-missing-and-failed.html)*.

### Results {#result}

An operation that may fail returns a `Result[T, E]`, which is `Ok(value)` or `Err(error)`. The compiler makes you handle it. `?` after a call returns the error to the caller and otherwise gives you the value. See *[Missing values and failures: Option and Result](learn/14-missing-and-failed.html)*.

### Refinement types {#refinement-types}

A type with a condition on it, written with `where` after a parameter, result or field: `i Int where i >= 0 and i < len(xs)`. The compiler checks the condition at compile time when it can, and otherwise checks it when the program runs. See *[Refined parameters: proofs in the signature](learn/49-refined-parameters.html)*.

## 3. Iterators, generators and comprehensions

### Iterators {#iterator}

A source you can loop over. Any collection is a loop source: `for x in numbers` walks a list. A `Dict` yields `(key, value)` tuples, a `Range` counts with an optional step, and `zip` pairs two sources. A stream (`to_stream()`) is moxie's general iterator, and `map`, `filter`, `take`, `scan`, `enumerate` and `windows` are its stages. Your own tuple or enum is a source once it has a `to_stream` function that returns a `Stream[T]`. See *[Pipelines and streams](learn/21-streams-and-pipelines.html)* and *[More stream tools](learn/61-more-stream-tools.html)*. The lesson [Iterators and generators](learn/72-iterators-and-generators.html) covers this in full.

### Streams {#stream}

A lazy pipeline of stages over a source. Each element passes through the whole chain before the next one starts, so a stream does only the work its consumer asks for. See [Laziness](#laziness) and *[Pipelines and streams](learn/21-streams-and-pipelines.html)*.

### Generators {#generator}

A function that returns a stream built with `unfold`. The step takes the current state and returns a value together with the next state, or an `Err` to stop. The first pass receives the seed, and each later pass receives the state the previous pass returned. A sequence such as the Fibonacci numbers can be infinite, and `take` is what ends the loop. See *[More stream tools](learn/61-more-stream-tools.html)*. The lesson [Iterators and generators](learn/72-iterators-and-generators.html) covers this in full.

### Comprehensions {#comprehension}

`List`, `Set` and `Dict` each have a comprehension form that builds a collection from a source, with one `if` filter allowed and no nested `for`. The collection's size comes from its declared type. See *[Lists](learn/15-lists.html)*, *[Arrays](learn/16-arrays.html)* and *[Dicts and sets](learn/17-dicts-and-sets.html)*.

### For comprehensions {#for-comprehension}

The block form of `for` with `yield` comes from Scala, widened with ideas from F# computation expressions. It chains steps that can each fail or come up empty, and it stops at the first one that does. It works for `Box`, `Result`, streams, and any other type with the right interfaces. A line `name = expr` binds a value, and a line that has to match a pattern uses a let-else. See *[For comprehensions](learn/38-for-comprehensions.html)*.

## 4. Structure

### Code and data are separate {#code-and-data}

In an object, the data and the methods that work on it live together: `deposit` belongs to the account, and the fields are reached through it. Functional programming keeps them apart. The data is a plain value, a tuple with no behaviour attached, and the functions that act on it are separate values. A function written once works on any data of the right shape, and the same data can be printed, compared, stored, or sent to a fiber without carrying any methods along.

<details markdown="1">
<summary>moxie</summary>

```
tuple Account
  owner String
  balance Double

fn deposit(a Account, amount Double) Account
  Account(owner: a.owner, balance: a.balance + amount)

fn describe(a Account) String
  "${a.owner}: ${a.balance}"

fn total(accounts List[Account]) Double
  balances = accounts |> map()(a) -> a.balance
  balances |> sum()

acct = Account(owner: "ann", balance: 10.0)
println(describe(deposit(acct, 5.0)))
println(total(List(acct, deposit(acct, 2.0))))
```

</details>

This prints `ann: 15.0` and `22.0`. Neither `describe` nor `total` is a method of `Account`, and `Account` has no methods at all. Behaviour can be attached to a type from outside with an `impl` block (see [Methods and interfaces](learn/20-interfaces.html)), and that leaves the data exactly as it was.

**Why the separation is done.** The main reason is reuse. A function that is written once, with no reference to any particular data type, can be used on any data of the right shape. The next example writes `total_by` once and uses it on two different tuples, and `first_or` once for any list.

<details markdown="1">
<summary>moxie</summary>

```
tuple Account deriving show, eq, hash
  owner String
  balance Double

tuple Order deriving show, eq
  item String
  price Double
  qty Int

fn total_by[T](xs List[T], amount (T) -> Double) Double
  amounts = xs |> map()(x) -> amount(x)
  amounts |> sum()

fn first_or[T](xs List[T], fallback T) T
  when xs |> first()
    Ok(x) -> x
    Err(e) -> fallback

accounts = List(Account(owner: "ann", balance: 10.0), Account(owner: "bob", balance: 4.5))
orders = List(Order(item: "pen", price: 1.5, qty: 4), Order(item: "pad", price: 3.0, qty: 2))
println(total_by(accounts, (a) -> a.balance))
println(total_by(orders, (o) -> o.price * cast[Double](o.qty)))
println(first_or(orders, Order(item: "none", price: 0.0, qty: 0)))
```

</details>

This prints `14.5`, `12.0`, and `Order(item: "pen", price: 1.5, qty: 4)`. The function `total_by` does not know what an account or an order is. It only needs a list and a way to get a number from each item, and you supply that way as a function each time you call it. This is where [generics](#generics) come in: the `[T]` in `total_by[T]` and `first_or[T]` is a type variable, so one definition works for every element type, and the compiler checks each use against the type it is given. See *[Generic functions](learn/11-generics.html)*.

Keeping data plain brings other benefits, and they come from the same source:

- **Equality and printing come for free.** A tuple with `deriving eq` compares by value, and `deriving show` prints it, with no code written for either.
- **Data can be a key.** A tuple that derives `hash` can be used as a `Dict` key, so the ledger below is keyed by the account value itself.
- **Data can cross a channel.** Because a tuple holds no methods or hidden state, it can be sent to another fiber as it is.
- **Behaviour can change without touching data.** New functions can be written for an existing type, as in the `describe` and `total` example above, and the code that already uses the data keeps working.

<details markdown="1">
<summary>moxie</summary>

```
tuple Account deriving show, eq, hash
  owner String
  balance Double

saved = Account(owner: "ann", balance: 10.0)
ledger Dict[Account, Int] = Dict(saved -> 1)
println(ledger(saved))
println(saved == Account(owner: "ann", balance: 10.0))
println(saved)
```

</details>

This prints `Ok(1)`, `true`, and `Account(owner: "ann", balance: 10.0)`.

### Modularity without classes {#modularity}

Martin Odersky, who designed Scala, has written on component abstractions (with Matthias Zenger, 2005), and the idea that runs through that work is **modularity**: a program is built from parts that keep their insides private and show the rest of the program a small [interface](#interface), so that one part can be replaced by another without touching the code that uses it. You can have all of that without a class hierarchy, and moxie has it from four pieces that you have already met or will meet below. The lesson [Modularity and encapsulation without classes](learn/74-modularity-and-encapsulation.html) covers this in full.

**An [interface](#interface) is the boundary.** The code that needs a logger asks for the interface, not for a particular logger. Any type that has an `impl` of the interface can be passed in, and nothing else about it is visible. Unlike a structural system (Go, TypeScript), a type joins an interface only by an explicit `impl`, so you can always find the place where it agreed to the contract, and you can add an `impl` for a type that you didn't write.

<details markdown="1">
<summary>moxie</summary>

```
interface Logger
  fn info(self, msg String) Unit
  fn error(self, msg String) Unit

tuple ConsoleLogger
  prefix String
impl Logger for ConsoleLogger
  override fn info(self, msg String) Unit
    println("${self.prefix} info: $msg")
  override fn error(self, msg String) Unit
    println("${self.prefix} ERROR: $msg")

tuple QuietLogger
  level Int
impl Logger for QuietLogger
  override fn info(self, msg String) Unit
    ()
  override fn error(self, msg String) Unit
    println("error: $msg")

fn save[L Logger](log L, name String) Unit
  log.info("saving $name")
  log.error("disk full")

save(ConsoleLogger(prefix: "app"), "report")
save(QuietLogger(level: 1), "report")
```

</details>

`save` has no idea which logger it got, and a test can hand it a fake one.

**`any` is dynamic dispatch without a hierarchy.** When you want a mixed collection, say `any Logger`. `ConsoleLogger` is not a subtype of anything. Each value is simply stored together with the way to call its `Logger` methods.

<details markdown="1">
<summary>moxie</summary>

```
loggers = List[any Logger][2](ConsoleLogger(prefix: "a"), QuietLogger(level: 0))
for l in loggers
  l.error("heterogeneous")
```

</details>

**Hiding state is lexical.** Everything in moxie is immutable, so a part's private state is either a field of its [tuple](#tuple) or something a [closure](#closure) captured, and the code outside can reach it only through the functions you hand out. A function can return a closure that keeps a private counter, and the counter has no name outside it.

<details markdown="1">
<summary>moxie</summary>

```
fn make_counter() () -> Int
  hits = Atom[Int](0)
  bump = fn () Int
    swap(hits, (n) -> n + 1)
  bump

next = make_counter()
next()
next()
println(next())
```

</details>

**Reuse is delegation, not inheritance.** What people miss most when they give up base classes is "override one method and keep the other ten". `proxy` does that: the methods an `impl` doesn't write are forwarded to a field, and the ones it does write win. There is no base class to become fragile, no `super`, and no diamond.

<details markdown="1">
<summary>moxie</summary>

```
interface Logger
  fn info(self, msg String) Unit
  fn error(self, msg String) Unit

tuple ConsoleLogger
  prefix String
impl Logger for ConsoleLogger
  override fn info(self, msg String) Unit
    println("${self.prefix} info: $msg")
  override fn error(self, msg String) Unit
    println("${self.prefix} ERROR: $msg")

tuple Stamped
  base ConsoleLogger
impl Logger for Stamped proxy(base)
  override fn info(self, msg String) Unit
    self.base.info("12:00 $msg")

s = Stamped(base: ConsoleLogger(prefix: "t"))
s.info("saving x")
s.error("disk full")
```

</details>

`error` was forwarded to the `ConsoleLogger` inside, and `info` was replaced.

One thing GC off does not do is store a [closure](#closure) that captures values inside a [tuple](#tuple) field, because the captured values would have no owner. An object that is "a record of functions over private state" is written with an [interface](#interface) and a tuple that holds its state, as above With GC on, the language allows this style, as the next example shows.

With GC on, an object can be a record of [closures](#closure). With a garbage collector, a closure that captures values can be stored in a [tuple](#tuple) field, so Odersky's "an object is a bundle of functions over private state" can be written directly, and the stamped version is an ordinary tuple update with `...`:

<details markdown="1">
<summary>moxie</summary>

```
tuple Log
  info (String) -> Unit
  error (String) -> Unit

fn console_log(prefix String) Log
  info = fn (m String) Unit
    println("$prefix info: $m")
  error = fn (m String) Unit
    println("$prefix ERROR: $m")
  Log(info: info, error: error)

fn stamped(base Log, time String) Log
  info = fn (m String) Unit
    base.info("$time $m")
  Log(...base, info: info)

lg = stamped(console_log("app"), "12:00")
lg.info("started")
lg.error("failed")
```

</details>

Packages and imports are the outer layer of the same idea. See *[Packages and imports](learn/27-packages.html)*.

### Interfaces {#interface}

The boundary a part of a program asks for. Code that needs a logger asks for the interface, not for a particular logger, and any type with an `impl` of that interface can be passed in. A type joins an interface only by an explicit `impl`, so you can always find where it agreed to the contract, and you can add an `impl` for a type you didn't write. See *[Methods and interfaces](learn/20-interfaces.html)*.

### Typeclasses {#typeclass}

Moxie has no separate typeclass feature. A class is an [interface](#interface), an instance is an `impl`, and a constraint is a bound. A type joins one interface or a hundred, and joining adds nothing to the type: no fields, no hidden pointer, no parent. There is no data-type hierarchy and no inheritance. A bound names the interfaces a type must belong to, as in `[T Ordered + Equatable]`. Interfaces can have default method bodies, associated types and properties, and an `impl` can be conditional. Generic code is specialized per use at compile time. The one exception is `any Interface` (see [Existential types](#existential-type)), which stores each value with a way to call its methods. For Haskell programmers: a superclass corresponds to an interface that another interface embeds. See *[Typeclasses](learn/46-typeclasses.html)*.

### Existential types {#existential-type}

`any Interface` holds a value together with the way to call its methods, so a collection can hold values of different types that share an interface, and the code that holds one can't see what is inside. No type is a subtype of another. See *[Typeclasses](learn/46-typeclasses.html)*. The lesson [Existential types](learn/73-existential-types.html) covers this in full.

### Generics {#generics}

A generic function is written once for many types. The compiler checks each use at the type it is given and specializes a copy for it, so nothing is looked up at run time. See *[Generic functions](learn/11-generics.html)*.

### Higher-kinded types {#higher-kinded-types}

A type constructor, such as `List` or `Result[_, E]`, takes a type and makes a type. A function can be generic over a type constructor, as in `fn double_in[F[_] Monad](m F[Int]) F[Int]`, and then it works for every type with that interface. A *type lambda*, such as `[A] -> Result[String, A]`, fixes any argument. Moxie takes at most one hole in an ordinary type constructor. See *[Types that compute](learn/47-types-that-compute.html)*.

### Encapsulating state without objects {#encapsulation}

An object bundles state with the methods that may touch it. Functional languages get the same protection, hidden representation and controlled change, from a handful of tools, and moxie has them. [Modularity](#modularity) covered two, the [interface](#interface) and the [closure](#closure); this section covers the other four. The lesson [Modularity and encapsulation without classes](learn/74-modularity-and-encapsulation.html) covers this in full.

**An [opaque type](#opaque-type) protects an invariant.** An opaque type is the module-level answer to a class with private fields. Other packages can name the type and hold it, but they can't construct or inspect it, so the only way to get an `Account` is through the functions that check the rules. The lesson [Opaque types: genuinely new](learn/18-types-of-types.html#opaque-types-genuinely-new) shows how to write one, with the constructor and the rules that go with it.

**State is threaded, and the compiler can hide the threading.** Where a functional program would use the [State monad](#state-monad), moxie lets a `ref` parameter carry the state. The callee gets a copy, rebinds it, and the final value goes back to the caller's variable, so the code reads like mutation while every value stays immutable and nothing is shared.

<details markdown="1">
<summary>moxie</summary>

```
fn next_id(ref counter Int) Int
  counter += 1
  counter

fn label(name String, ref counter Int) String
  "${name}${next_id(ref counter)}"

n = 0
a = label("tmp", ref n)
b = label("tmp", ref n)
println("$a $b $n")
```

</details>

When you want the state passed explicitly instead, return it with the answer, `(Int, Int)`, and bind both: `a, s1 = next(seed)`.

**Local mutation gets a block of its own.** Haskell needs the `ST` [monad](#monad) and a rank-2 type to prove that a function's private mutable array never leaks, so that the function is still [pure](#purity) from outside. Moxie has a `mutable` block. Inside it, `=` declares a variable the first time and assigns to it after that, and `x += e`, `out(i) = v` and `p.f = e` write into the variable's storage from any depth of loop or branch, with no rebinding, no shadowing and no `@N`. The writes are guaranteed in place, so the in-place algorithms (a sieve, an in-place sort, union-find) cost what they should.

<details markdown="1">
<summary>moxie</summary>

```
fn running_totals(xs Array[Int][5]) Array[Int][5]
  mutable
    out = xs
    total = 0
    for i in 0..<5
      total += xs(i)
      out(i) = total
    out

println(running_totals(Array(3, 1, 4, 1, 5)))
```

</details>

The block is an expression, and its last line is the value. Containment comes from the language's other rules rather than from a type trick: `b = a` inside the block copies, values enter by copy (or by move when the old one is dead) and leave as ordinary immutable values, and a [closure](#closure) made inside takes the current values, so no mutable variable can be reached from outside. A variable keeps its declared type, an outer name is read-only unless copied in on an `in` line, and the block is [pure](#purity) from outside, so a `pure fn` may contain one. Outside a `mutable` block, an update is in place only when the old value is dead, and `moxie build --report` lists the ones that copied. The only truly shared mutable thing is the `Atom`, which holds immutable values that you replace through a pure function, so a closure that captures one (as `make_counter` does above) is where state outlives a call.

**An [existential](#existential-type) hides the representation.** A collection of parts whose internal state types differ, such as widgets or game entities, needs each one to keep its own state private while sharing a behavior. `any Interface` is that existential: the value travels with its methods, and the code that holds it can't see what is inside.

<details markdown="1">
<summary>moxie</summary>

```
interface Component
  fn step(self) any Component
  fn show(self) String

tuple Counter
  n Int
impl Component for Counter
  override fn step(self) any Component
    Counter(n: self.n + 1)
  override fn show(self) String
    "count ${self.n}"

tuple Blinker
  on Bool
impl Component for Blinker
  override fn step(self) any Component
    Blinker(on: not self.on)
  override fn show(self) String
    if self.on
      return "on"
    "off"

parts = List[any Component][2](Counter(n: 0), Blinker(on: false))
parts = parts.map((p) -> p.step())
for p in parts
  println(p.show())
```

</details>

A `Counter` holds an `Int` and a `Blinker` holds a `Bool`, and `step` returns a new component of the same kind with the next state, so the list is stepped without anyone knowing which is which.

| Need | Moxie's tool | Mutability |
| --- | --- | --- |
| Enforce a rule about a value | opaque type with `export`ed functions | Immutable |
| Hide a private counter or handle | A closure over an `Atom`, or a tuple field | Only the `Atom` |
| Thread state through a pipeline | `ref` parameters, returned tuples (the State monad with GC on) | Immutable |
| An in-place algorithm | A `mutable` block | Local only, never visible |
| Parts with different hidden state | `any Interface` | Immutable |

With GC on, the [State monad](#state-monad) is ready-made as `fp.state`, which threads a state through a computation as a value:

<details markdown="1">
<summary>moxie</summary>

```
import fp.state

fn label(name String) state.State[Int, String]
  eval
    u <- state.modify((n Int) -> n + 1)
    state.gets((n Int) -> "${name}${n}")
println(state.traverse(List("a", "b", "c"), label).run(0))
```

</details>

### Opaque types {#opaque-type}

An opaque type is the module-level answer to a class with private fields. Other packages can name the type and hold it, but they can't construct or inspect it, so the only way to get the type is through the functions that check its rules. A "change" is always a new value made by a function you wrote. See *[Naming types: aliases, opaque types, and unions](learn/18-types-of-types.html)*.

### State {#state}

A program carries changing state in two ways that keep every value immutable. A `ref` parameter carries state through a call: the callee gets a copy, rebinds it, and the final value goes back to the caller's variable. Returning the state with the answer, as a tuple, does the same explicitly. See *[State, lenses, lazy sequences, and monoids](learn/39-state-lenses-monoids.html)*.

### Atoms {#atom}

An `Atom` holds an immutable value and swaps in a new one, lock-free, through a pure function, as in `swap(counter, _ + 1)`. Readers always get an immutable snapshot. The `Atom` is the only mutable state that is shared or outlives a call, so a closure that captures one is where state lasts past a single call. See *[Atoms and futures](learn/24-atoms-and-futures.html)*.

### Lenses {#lens}

A path that names a spot inside nested tuples, such as `/User/firm/name`. A lens is an ordinary function, so you can store it, pass it and compose it. Moxie gives you `replace` and `modify` for it, and you never write the nested-copy boilerplate. See *[State, lenses, lazy sequences, and monoids](learn/39-state-lenses-monoids.html)*.

### Ownership and moves {#ownership}

A resource, such as a channel end, a timer, a file or a database connection, is a handle with an identity. It is moved, with one owner at a time, rather than copied, and a tuple that holds a resource is a resource too. See *[Fibers and channels](learn/22-fibers-and-channels.html)*.

### Local mutation {#local-mutation}

Inside a `mutable` block you can write to your own variables in place, and nothing outside can tell, so the function around the block stays [pure](#purity). The full explanation, with an example and the rules for values entering and leaving the block, is in [Encapsulating state without objects](#encapsulation). See *[In-place algorithms: `mutable` blocks](learn/56-mutable-blocks.html)*.

## 5. Monads and abstractions

These are the names for ways of working with a value inside a container. You don't need them to use `map`, `?` or `|>>`, but they matter when you write code that works for every container, or give your own type the same abilities. See *[Functors and monads](learn/37-functors-and-monads.html)*.

### Avoiding the pyramid of doom {#pyramid-of-doom}

Anyone who has written code where every step can fail knows the pyramid of doom. You check the first result, and if it's good you indent and check the second, and if that's good you indent again, until the real work sits at the far right of the screen under a stack of closing brackets. Every level has its own "what if this failed?" branch, and the branches all say the same thing. The lesson [The pyramid of doom](learn/71-the-pyramid-of-doom.html) covers this in full.

Here's that shape in moxie, with three lookups that each return a `Result`:

<details markdown="1">
<summary>moxie</summary>

```
fn pay_nested(id Int) Result[Int, Error]
  when find_user(id)
    Err(e) -> Err(e)
    Ok(user) ->
      when find_rate(user)
        Err(e) -> Err(e)
        Ok(rate) ->
          when find_hours(user)
            Err(e) -> Err(e)
            Ok(hours) -> Ok(rate * hours)
```

</details>

It works, but it's the pyramid. Moxie gives you several ways to flatten it, and they all keep the compiler's checking:

- **`?` hands the failure back for you.** A `?` after a call means "if this failed, return the error to my caller; otherwise give me the value." The same function becomes four flat lines, and every error still reaches the caller:

  ```
  fn pay_flat(id Int) [Result](#result)[Int, Error]
    user = find_user(id)?
    rate = find_rate(user)?
    hours = find_hours(user)?
    Ok(rate * hours)
  ```

- **Let-else is a guard clause for a pattern.** When the value has to have a particular shape, `Active(_, rank) = acct else fail(7, "account closed")` binds the pieces and bails out on the spot if the shape is wrong, so the rest of the function stays at the left margin (see [Expression](#expression)).
- **A `for` comprehension chains steps that depend on each other.** Each line can use the names bound above it, and the first failure ends the chain:

  ```
  fn pay_for(id Int) [Result](#result)[Int, Error]
    for
      user in find_user(id)
      and rate in find_rate(user)
      and hours in find_hours(user)
      yield rate * hours
  ```

- **`|>>` does the same with a pipeline** when each step needs only the result of the one before it, and an early `return` or a trailing `if` (`return fail(1, "negative") if n < 0`) handles the simple guards.

All three versions give `Ok(400)` for a good id, and for a bad id they all give the same `Err` from the failing lookup. The checking didn't go anywhere. You just don't have to write it out at every level.

### Functors {#functor}

An interface with `fmap`, which changes the value inside a container with a plain function. `<$>` is the operator for it. The prelude gives instances for `Result`, `Stream`, `List` and `Array`, and you can write one for your own type. See *[Functors and monads](learn/37-functors-and-monads.html)*.

### Applicatives {#applicative}

An interface for combining several containers. `<*>` applies a function held in a container to a value in another, so independent inputs combine, with the first failure winning. See *[Functors and monads](learn/37-functors-and-monads.html)*.

### Monads {#monad}

An interface with `pure` and `flat_map`, for chaining steps where each produces a new container. `pure` puts a value into the container, and `flat_map` runs the next step on the value inside. The prelude gives instances for `Result`, `Stream`, `List` and `Array`. Types such as `Maybe`, `Either`, `State` and parser types are not built into the language or its library: you define the type and write its `impl Monad[...]`, and then `|>>`, `<$>`, `<*>` and `for` work on it. See *[Functors and monads](learn/37-functors-and-monads.html)*.

### Bind {#bind}

The operator `|>>` runs the next step on the value inside a container and stops at the first failure. It is the right choice when each step needs only the result of the one before it, and it works with any type that has a `Monad` impl. See *[Functors and monads](learn/37-functors-and-monads.html)*.

### Traverse {#traverse}

Applies a function that can fail to every element of a collection. `traverse` stops at the first failure, which is right for a pipeline. `validate` runs the function on every element and gathers the errors, which is right for a form. `par_traverse` is `traverse` for a function that gives a `Result`, run in parallel with a limit. See *[Errors in larger programs](learn/26-errors-in-larger-programs.html)*.

### Sequences {#sequence}

Turns a list of `Result`s into a `Result` of a list, stopping at the first `Err`. `traverse(f, xs)` is `sequence` of `map(f)`. See [Traverse](#traverse).

### Semigroups {#semigroup}

A type with an associative way to combine two values, `combine`. `String` and `List[T]` combine with `+`. A number has more than one way to combine, so you pick one by wrapping it, for example `Sum` or `Min`. See *[State, lenses, lazy sequences, and monoids](learn/39-state-lenses-monoids.html)*.

### Monoids {#monoid}

A semigroup that also has an identity value, `empty`, such as `""` for text or `List()` for lists. `fold_all` combines a list of monoid values, and `fold_map` maps each item to a monoid value first. See [Semigroup](#semigroup) and *[State, lenses, lazy sequences, and monoids](learn/39-state-lenses-monoids.html)*.

### Monad transformers {#monad-transformer}

Stacks two effects into one monad, such as state over failure. Transformers need closures of one type per signature, so they ship only with moxie with GC on, as the library `fp.trans`. With GC off, handle several effects with `Result` and `?` for failure, a tuple threaded through a `reduce` for state, and a `mutable` block for in-place updates. See *[Transformers and the mtl classes](learn/63-transformers.html)*.

### State monads {#state-monad}

A monad that threads state through a computation. (GC on) The standard package `fp.state` provides it. With GC off, the state monad is written as a `ref` parameter or a returned tuple (see [State](#state)). See *[State, lenses, lazy sequences, and monoids](learn/39-state-lenses-monoids.html)*.

### Reader and writer {#reader-writer}

A reader passes a read-only setting to every step, and a writer collects a log alongside a result. (GC on) These are monads in GC on. With GC off, pass the setting as a parameter, or return a tuple `(value, log)`. See *[Reader, writer, and continuations](learn/62-reader-writer-continuations.html)*.

### Continuations {#continuation}

A continuation lets a computation jump out early. (GC on) Continuation monads ship only with GC on. With GC off, use `break(value)` in a loop, a `?` that returns an `Err`, or a `when` that returns early. See *[Reader, writer, and continuations](learn/62-reader-writer-continuations.html)*.

### Free monads {#free-monad}

A program described as data: a command, plus what to do with its answer. A separate handler decides what the commands actually do, so the same program can talk to the real world in production and to a script in a test. The standard package `fp.freer` provides the freer form, which needs no `Functor` for the commands. See *[Programs with effects as data: the freer monad](learn/42-freer-monad.html)*.

### GADT {#gadt}

A generalized algebraic data type: an enum whose cases each state their own result type after their parameters. Such an enum can describe a typed evaluator, where each case knows the type it produces. See *[GADTs and typestate](learn/43-gadts-and-typestate.html)*.

### Tagless final {#tagless-final}

Writes a language as an interface, so a program is a generic function that builds its result through that interface. Each `impl` is an interpreter, and you can add operations and interpreters without touching each other. Unlike a data type, the program is a function, so you can't look inside it. See *[Tagless final: one program, many interpreters](learn/40-tagless-final.html)*.

### Expression problem {#expression-problem}

The difficulty that a new operation is easy to add to a data type, while a new variant means editing the type and every function over it. Tagless final and open data types are two ways out, and the second keeps real data you can inspect, rewrite and serialize. See *[Data types that grow: the expression problem](learn/41-open-data-types.html)*.

## 6. Limits {#limits}

Some functional patterns don't fit in moxie, or fit only with conditions. These are the ones to know.

- **There is no IO monad.** Effects are inferred from what a function does, and `pure fn` lets you ask the compiler to enforce purity.
- **Closures and storage.** A closure's size depends on what it captures, so a capturing closure can live in a `Dict`, a tuple field or a channel only with others that capture the same kinds of values. The type says so with `with`, as in `(Int) -> Int with (Int)`. A function returns a single closure type. Plain functions can be stored: a lambda that uses only constants, or names bound once to values known at compile time, counts as plain. Closures can always be passed, returned and composed.
- **In GC off, a closure can't live in a tuple field.** A closure that captures values in a tuple field would leave the captured values with no owner. The record-of-functions style is written with an interface and a tuple that holds its state, as in [Modularity](#modularity). With GC on the language does allow the record-of-closures style. See *[Moxie with GC on and off, side by side](learn/60-gc-on-and-off.html)*.
- **A State monad can be defined with GC off only as a local value,** with one closure type, no branches that return different closures, and no loops or recursion over runtime-length data. `ref` threading is the recommended way to carry state.
- **Type constructors take at most one hole,** as in `Result[_, E]`. Type lambdas fix any argument.
- **Evaluation is eager,** apart from `lazy` parameters and streams, and nothing is memoized for you.
- **The compiler doesn't check the monad laws.** It checks types and purity, but it doesn't prove that a monad you write obeys them.
