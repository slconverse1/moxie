---
layout: default
learn: true
title: "Variance · Moxie Mixer’s Guide"
---
# 60. Variance

In the Spec: [Generics](../spec.html#s10a), [Interfaces and `impl` blocks](../spec.html#s13)
{: .specref}

Variance answers one question: when may a value of one type stand where another type is expected? Moxie has no subtype relation between user types, so the answer is about function types, containers, and the one wider type, `any I`. Four kinds matter. A type is **covariant** when a more specific type can go where a more general one is expected in the same direction, **contravariant** when it goes the other way, **invariant** when only the exact type fits, and **bivariant** when both work. Moxie has no bivariant type.

This lesson shows each kind in Moxie, with a Haskell translation beside it. Haskell does not have subtypes either, so the Haskell side shows the same idea with explicit functions such as `fmap` and `contramap`.

## Covariant: the result of a function

A function that returns a more specific type can stand where a function returning a wider type is expected. Here `make_cat` returns a `Cat`, and the caller asks for something that returns `any Animal`:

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

A `Cat` is an `Animal`, so the caller gets what it asked for. The same shape works with a generic container. `map_box` changes the type inside a `Box` and keeps the box:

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

In Haskell the same operation is `fmap`, which is covariant in its type argument:

```haskell
fmap :: Functor f => (a -> b) -> f a -> f b

fmap length (Box "Moxie")   -- Box 5
```

## Contravariant: the parameters of a function

Parameters go the other way. A function that accepts a wider type can stand where a function accepting a narrower type is expected, because it can take anything the caller passes. `any_name` accepts any `Animal`, so it is safe where a function on a `Cat` is wanted:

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

The other direction is an error. A function that needs a `Cat` may not stand where a function over any `Animal` is expected, because the caller could pass a `Dog`:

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

Haskell writes the contravariant direction with `contramap`. Here is a predicate over a type, and a way to turn it into a predicate over a different type that is converted first:

```haskell
newtype Predicate a = Predicate (a -> Bool)

contramap :: (b -> a) -> Predicate a -> Predicate b
contramap f (Predicate p) = Predicate (p . f)
```

Moxie has the same idea as an interface over a type constructor. `Pred` takes a test over a type, and `contramap` changes the type the test accepts:

```moxie
interface Contravariant[F[_]]
  fn contramap[A, B](self F[A], f (B) -> A) F[B]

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

The `Contravariant` interface names its type constructor `F[_]`. Compare the two signatures: `fmap` takes a function `A -> B` and turns an `F[A]` into an `F[B]`, while `contramap` takes a function `B -> A` and still turns an `F[A]` into an `F[B]`. The function runs in the other direction, so the type it changes is the input.

## Invariant: a value that is both read and written

A container that is read and also written must match its type exactly. An `Atom` holds one value that other code can read and replace, so the type of the value can't be widened in either direction. If an `Atom[Cat]` were allowed where an `Atom[any Animal]` is expected, code could store a `Dog` in it, and any later read would expect a `Cat`.

The rule is that `Atom[T]` fits only `Atom[T]`. Haskell has the same rule for a mutable reference. `IORef a` is read with `readIORef :: IORef a -> IO a` and written with `writeIORef :: IORef a -> a -> IO ()`, so `a` appears in both positions. A functor that maps in both directions is invariant, and `invmap` takes both functions:

```haskell
invmap :: (a -> b) -> (b -> a) -> f a -> f b
```

## Arrays and other immutable values

A value never changes in Moxie, so a read-only container of values can be widened safely. An `Array[Cat][2]` can be passed where an `Array[any Animal][2]` is expected. A write inside the function changes only that function's copy:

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

The `mutable` block takes its own copy with `in a`, and the caller still reads `a`. Because nothing shared can change, the wider type is safe. An `Atom` is different, because it is shared and written by other code, so it stays invariant.

## Arity must match

A function of another number of parameters never fits, in either direction. A function with two parameters can't stand where a one-parameter function is expected:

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

- A function type `(P1) -> R1` fits `(P2) -> R2` when `P2` fits `P1` (contravariant parameters) and `R1` fits `R2` (covariant result). The number of parameters must be the same.
- A type fits `any I` when it implements `I`.
- A container of immutable values can be read as a container of a wider type (covariant in practice).
- An `Atom` holds exactly one type (invariant).

| Kind | Moxie | Haskell |
|---|---|---|
| Covariant | the result of a function; `map_box` | `fmap :: (a -> b) -> f a -> f b` |
| Contravariant | the parameters of a function; `Contravariant`, `Pred` | `contramap :: (b -> a) -> f a -> f b` |
| Invariant | `Atom[T]` | `IORef a`, `invmap` |
| Bivariant | none | none |

Moxie has no `in` or `out` annotations. The check happens where a function value is passed, so a program never writes a variance keyword.

## Related lessons

- [Functors and monads](37-functors-and-monads.html) defines `fmap`, the covariant direction used above.
- [Typeclasses](46-typeclasses.html) shows the interface and impl forms used for `Contravariant`.
- [Atoms and futures](24-atoms-and-futures.html) covers the shared value that stays invariant.

---

[← Mapping, sequencing, and combining: functors, applicatives, and monads](37-functors-and-monads.html) · [Contents](./) · [Comprehensions →](84-comprehensions.html)
