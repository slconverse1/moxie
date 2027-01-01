---
layout: default
learn: true
title: "Variance · Moxie Mixer’s Guide"
---
# 61. Variance

In the Spec: [Generics](../spec.html#s10a), [Interfaces and `impl` blocks](../spec.html#s13)
{: .specref}

Variance answers one question: when may a value of one type stand where another type is expected? Moxie has no subtype relation between user types, so the answer depends on how a type uses its element. Each kind of type falls into one of four roles:

- A **producer** hands values out. A function's result is a producer, and so is a channel's receiving end. A producer of `Cat`s is also a producer of `any Animal`s, so a narrow producer fits where a wide one is expected. This is **covariant**.
- A **consumer** takes values in. A function's parameter is a consumer, and so is a channel's sending end. A consumer of `any Animal`s can take a `Cat`, so a wide consumer fits where a narrow one is expected. This is **contravariant**.
- A type that **both** produces and consumes the same value must match exactly. An `Atom` is read and written, so it is **invariant**.
- A type that does neither has no element to vary, so it is **bivariant**. Moxie has no such type.

Haskell has no subtypes either, so the Haskell side shows the same roles with explicit functions: `fmap` for producers, `contramap` for consumers, and `invmap` for types that do both.

## Producers are covariant: function results

A function that returns a narrower type can stand where a function returning a wider type is expected. `make_cat` produces a `Cat`, and the caller asks for something that produces an `any Animal`:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

fn make_cat() Cat
  Cat(n: "Tom")

fn show(f () -> any Animal) String
  f().name()

println(show(make_cat))
```
**Output:**

```
Tom
```

A `Box` is also a producer of its element, and `map_box` changes the element while keeping the box:

```moxie
tuple Box[A]
  v A

fn map_box[A, B](b Box[A], f (A) -> B) Box[B]
  Box(v: f(b.v))

fn length_of(s String) Int
  s.len()

println(map_box(Box(v: "Moxie"), length_of).v)
```
**Output:**

```
5
```

In Haskell the same operation is `fmap`, which maps over what a producer produces:

```haskell
fmap :: Functor f => (a -> b) -> f a -> f b

fmap length (Box "Moxie")   -- Box 5
```

## Consumers are contravariant: function parameters

A function that accepts a wider type can stand where a function accepting a narrower type is expected. `any_name` consumes any `Animal`, so it is safe where a function consuming a `Cat` is wanted:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn any_name(a any Animal) Bool
  a.name().len() > 2

fn check_cat(f (Cat) -> Bool, c Cat) Bool
  f(c)

fn check_any(f (any Animal) -> Bool) Bool
  f(Cat(n: "Tom"))

println(check_cat(any_name, Cat(n: "Tom")))
println(check_any(any_name))
```
**Output:**

```
true
true
```

The other direction is refused. A function that consumes only a `Cat` may not stand where a function consuming any `Animal` is expected, because the caller could pass a `Dog`:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn is_named_cat(c Cat) Bool
  c.n == "Tom"

fn check_animal(f (any Animal) -> Bool, c any Animal) Bool
  f(c)

println(check_animal(is_named_cat, Dog(bark: "woof")))
```
**The compiler says:**

```
mismatched types: expected `(any Animal) -> Bool`, found `(Cat) -> Bool`
```

Haskell writes a consumer's adapter with `contramap`. A predicate consumes values of a type, and `contramap` converts the input before the predicate sees it:

```haskell
newtype Predicate a = Predicate (a -> Bool)

contramap :: (b -> a) -> Predicate a -> Predicate b
contramap f (Predicate p) = Predicate (p . f)
```

Moxie has the same idea as an interface over a type constructor. The prelude defines `Contravariant[F[_]]` with `contramap`, just as it defines `Functor`. `Pred` consumes a test over a type, and `contramap` changes the type its input comes in as:

```moxie
tuple Pred[A]
  test (A) -> Bool

impl Contravariant for Pred
  override fn contramap[A, B](self Pred[A], f (B) -> A) Pred[B]
    Pred(test: (b B) -> self.test(f(b)))

long_text = Pred(test: (s String) -> s.len() > 3)
by_len = long_text.contramap((n Int) -> "${n}")

println(by_len.test(12345))
println(by_len.test(2))
```
**Output:**

```
true
false
```

A logger is a consumer too. This one takes an `any Animal` and prints it, and `contramap` wraps it so that it takes a `Cat`. A function that prints must be a named `fn`, because a lambda may not have effects:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

tuple Logger[T]
  log (T) -> Unit

fn contramap[A, B](f (B) -> A, lg Logger[A]) Logger[B]
  Logger(log: (b B) -> lg.log(f(b)))

fn cat_to_animal(c Cat) any Animal
  c

fn log_animal(a any Animal) Unit
  println("Logging animal: ${a.name()}")

animal_logger = Logger(log: log_animal)
cat_logger = contramap(cat_to_animal, animal_logger)
cat_logger.log(Cat(n: "Whiskers"))
```
**Output:**

```
Logging animal: Whiskers
```

## Both: invariant

An `Atom` holds one value that other code reads and writes. If an `Atom[Cat]` were accepted where an `Atom[any Animal]` is expected, the consumer side could store a `Dog` into a cell that the producer side expects to hold only `Cat`s. So only the exact type fits:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn to_dog(_ any Animal) any Animal
  Dog(bark: "woof")

fn put_dog(c Atom[any Animal]) Int
  swap(c, to_dog)
  0

cat_cell = Atom[Cat](Cat(n: "a"))
put_dog(cat_cell)

println((@cat_cell).name())
```
**The compiler says:**

```
mismatched types: expected `Atom[any Animal]`, found `Atom[Cat]`
```

Haskell has the same rule for a mutable reference. `IORef a` is read with `readIORef :: IORef a -> IO a` and written with `writeIORef :: IORef a -> a -> IO ()`, so `a` appears in both positions. A functor that maps in both directions is invariant, and `invmap` takes both functions:

```haskell
invmap :: (a -> b) -> (b -> a) -> f a -> f b
```

## Immutable containers are producers

A value never changes in Moxie, so a read-only container of values is a producer, and an `Array[Cat][2]` can be passed where an `Array[any Animal][2]` is expected. A write inside the function changes only that function's copy:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn put_dog(a Array[any Animal][2]) Int

  mutable
    in a
    a(0) = Dog(bark: "woof")
    0

  2

cats Array[Cat][2] = (Cat(n: "a"), Cat(n: "b"))
put_dog(cats)

println(cats(0).n)
```
**Output:**

```
a
```

The `mutable` block takes its own copy with `in a`, so the caller still reads `a`. A channel is different: its receiving end is a producer and its sending end is a consumer.

## Channels: receiving is a producer, sending is a consumer

`Chan[T][n]()` gives a `ChanR[T]` receiving end and a `ChanW[T]` sending end. A `ChanR` of `Cat`s is a producer of `Cat`s, so it fits where a producer of `any Animal`s is expected:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn take_wide(r ChanR[any Animal]) Int
  0

rx, tx = Chan[Cat][2]()
take_wide(rx)

println("got")
```
**Output:**

```
got
```

The reverse is refused. A `ChanR` of `any Animal`s may produce a `Dog`, and a reader expecting `Cat`s cannot take it:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn take_cat(r ChanR[Cat]) Int
  0

rx, tx = Chan[any Animal][2]()
take_cat(rx)

println("got")
```
**The compiler says:**

```
mismatched types: expected `ChanR[Cat]`, found `ChanR[any Animal]`
```

A `ChanW` is a consumer. A `ChanW` of `any Animal`s takes any `Animal`, so it fits where a sender of `Cat`s is expected:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn feed(c ChanW[Cat]) Unit
  \write(c, Cat(n: "a"))

rx, tx = Chan[any Animal][2]()
feed(tx)

println("sent")
```
**Output:**

```
sent
```

The reverse is refused. A `ChanW` of `Cat`s would receive a `Dog` from a sender of `any Animal`s:

```moxie
interface Animal
  fn name(self) String

tuple Cat
  n String

impl Animal for Cat
  override fn name(self) String
    self.n

tuple Dog
  bark String

impl Animal for Dog
  override fn name(self) String
    self.bark

fn feed_any(c ChanW[any Animal]) Unit
  \write(c, Cat(n: "a"))

rx, tx = Chan[Cat][2]()
feed_any(tx)

println("sent")
```
**The compiler says:**

```
mismatched types: expected `ChanW[any Animal]`, found `ChanW[Cat]`
```

## Arity must match

A function of another number of parameters never fits. A function with two parameters can't stand where a one-parameter function is expected:

```moxie
fn apply1(f (Int) -> Int, b Int) Int
  f(b)

fn two(b Int, j Int) Int
  b + j

println(apply1(two, 3))
```
**The compiler says:**

```
mismatched types: expected `(Int) -> Int`, found `(Int, Int) -> Int`
```

## The rules

- A function type `(P1) -> R1` fits `(P2) -> R2` when `P2` fits `P1` (the function consumes its parameters) and `R1` fits `R2` (the function produces its result). The number of parameters must be the same.
- A producer fits a wider producer: a `Cat` result fits an `any Animal` result, and a `ChanR` of `Cat`s fits a `ChanR` of `any Animal`s.
- A consumer fits a narrower consumer: a parameter of `any Animal` fits where `Cat` is expected, and a `ChanW` of `any Animal`s fits where a `ChanW` of `Cat`s is expected.
- A type that both produces and consumes its element, such as an `Atom`, must match exactly.
- A type fits `any I` when it implements `I`.

| Role | Example in Moxie | Haskell | Variance |
|---|---|---|---|
| Producer | function result, `ChanR`, `Box` | `fmap :: (a -> b) -> f a -> f b` | covariant |
| Consumer | function parameter, `ChanW`, `Pred`, `Logger` | `contramap :: (b -> a) -> f a -> f b` | contravariant |
| Both | `Atom[T]` | `IORef a`, `invmap` | invariant |
| Neither | none | none | bivariant |

Moxie has no `in` or `out` annotations. The check happens where a function value or a channel is passed, so a program never writes a variance keyword.

## Related lessons

- [Functors and monads](37-functors-and-monads.html) defines `fmap`, the producer side used above.
- [Typeclasses](46-typeclasses.html) shows the interface and impl forms used for `Contravariant`.
- [Atoms and futures](24-atoms-and-futures.html) covers the shared value that stays invariant.

---

[← Mapping, sequencing, and combining: functors, applicatives, and monads](37-functors-and-monads.html) · [Contents](./) · [Comprehensions →](84-comprehensions.html)
