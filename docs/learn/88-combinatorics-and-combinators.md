---
layout: default
learn: true
title: "Combinators and combinatorics · Moxie Mixer’s Guide"
---
# 95. Combinators and combinatorics

In the Spec: [Collections](../spec.html#s8), [Packages, modules, imports, exports, linking](../spec.html#s5), [Interfaces and `impl` blocks](../spec.html#s13)
{: .specref}

Combinatorics is the study of how many ways things can be chosen and arranged, and of the programs that list them. Combinators are small functions built from other functions, with no names of their own inside them. This lesson shows the `combin` package, then three examples built with the same ideas: a zipper, power series, and a species.

## Combinators

A **combinator** is a function that builds a new function out of other functions and has no free names of its own. `identity` returns its argument, `const` ignores its second argument, `flip` swaps the arguments of a function, and `compose` joins two functions into one. Combinators let you build a program by joining small functions instead of naming every step.

```moxie
fn twice(f (Int) -> Int) (Int) -> Int
  compose(f, f)

add_three = (x) -> x + 3

println(identity(5))
println(const(7)("ignored"))
println(flip((a, b) -> a - b)(1, 10))
println(twice(add_three)(10))
```

**Output:**
```
5
7
9
16
```

`twice` takes a function and returns a new one that applies it twice. Its body names only `compose` and `f`, so it is a combinator built on the combinator `compose`.

## Combinatorics

The `combin` package counts and lists the ways to pick and order the items of a list. It is a standard package, so `import combin` is enough:

```moxie
import combin

println(combin.choose(5, 2))
println(combin.powerset(List(1, 2)))
println(combin.combinations(List(1, 2, 3), 2))
println(combin.permutations(List(1, 2, 3)))
```

**Output:**
```
10
List(List(), List(2), List(1), List(1, 2))
List(List(1, 2), List(1, 3), List(2, 3))
List(List(1, 2, 3), List(1, 3, 2), List(2, 1, 3), List(2, 3, 1), List(3, 1, 2), List(3, 2, 1))
```

`choose(n, k)` counts the ways to pick `k` items out of `n`, and `combinations` lists them. `powerset` lists every subset, so a list of `n` items has `2` to the power `n` subsets. `permutations` lists every order, and a list of `n` items has `factorial(n)` of them. The `combin` functions return new lists and leave the input alone.

## Combinatorics (Advanced)

### A zipper: editing a tree in place

A tree is immutable, so changing one value would normally mean rebuilding the whole tree. A **zipper** avoids that. It holds the subtree in focus and a list of *crumbs*, one for each step down from the root, so you can move around the tree and edit it one place at a time. Each move and edit costs only the steps it takes, not the size of the tree.

```moxie
enum Tree[T]
  Leaf
  Node
    left Tree[T]
    value T
    right Tree[T]

enum Crumb[T]
  Left
    value T
    right Tree[T]
  Right
    left Tree[T]
    value T

// A zipper: the subtree in focus, and the crumbs that lead back up to the root.
tuple Zipper[T]
  focus Tree[T]
  crumbs List[Crumb[T]]

fn go_left[T](z Zipper[T]) Zipper[T]
  when z.focus
    Node(l, v, r) -> Zipper(l, List(Left(v, r)) + z.crumbs)
    Leaf -> z

fn go_right[T](z Zipper[T]) Zipper[T]
  when z.focus
    Node(l, v, r) -> Zipper(r, List(Right(l, v)) + z.crumbs)
    Leaf -> z

fn go_up[T](z Zipper[T]) Zipper[T]
  when z.crumbs
    List(Left(v, r), rest*) -> Zipper(Node(z.focus, v, r), rest)
    List(Right(l, v), rest*) -> Zipper(Node(l, v, z.focus), rest)
  else z

fn put[T](z Zipper[T], x T) Zipper[T]
  when z.focus
    Node(l, _, r) -> Zipper(Node(l, x, r), z.crumbs)
    Leaf -> Zipper(Node(Leaf, x, Leaf), z.crumbs)

fn top[T](z Zipper[T]) Tree[T]
  when z.crumbs
    List() -> z.focus
  else top(go_up(z))

fn show(t Tree[Int]) String
  when t
    Leaf -> "."

    Node(l, v, r) ->
      ls = show(l)
      rs = show(r)
      "($ls $v $rs)"

tree = Node(Node(Leaf, 1, Leaf), 2, Node(Leaf, 3, Leaf))
z = go_right(Zipper(tree, List()))

println(show(top(put(z, 30))))
println(show(top(put(go_left(z), 10))))
```

**Output:**
```
((. 1 .) 2 (. 30 .))
((. 1 .) 2 ((. 10 .) 3 .))
```

The zipper is the tree with one hole in it. This is the derivative of the tree's type: a `Node` is one value, a left subtree, and a right subtree, and the crumbs record which side the hole came from.

### Power series, truncated

A **formal power series** is an infinite list of coefficients, `a0 + a1 x + a2 x² + ...`. Addition adds coefficients position by position, and multiplication is the Cauchy product, where coefficient `k` of the result is the sum of `a(i) * b(k - i)`. Infinite lists aren't available here, so this example keeps the first `n` coefficients and drops the rest. For the coefficients you keep, the results are exact.

```moxie
// A formal power series, cut off after n coefficients: the list holds a0, a1, ..., a(n-1).
fn add(a List[Int], b List[Int]) List[Int]
  a.zip(b) |> map((x, y) -> x + y) |> collect()

// The Cauchy product: coefficient k is the sum of a(i) * b(k - i).
fn mul(a List[Int], b List[Int]) List[Int]
  n = len(a)

  mutable
    out List[Int] = List()
    for k in 0..<n
      c = 0
      for i in 0..k
        c = c + a(i) * b(k - i)
      out = out + List(c)
    out

// 1 / (1 - x) = 1 + x + x^2 + ...: every coefficient is 1.
geometric = List(1, 1, 1, 1, 1)

println(add(geometric, geometric))
println(mul(geometric, geometric))
println(mul(List(1, 1), List(1, 1)))
```

**Output:**
```
List(2, 2, 2, 2, 2)
List(1, 2, 3, 4, 5)
List(1, 2)
```

The geometric series `1 + x + x² + ...` is `1/(1 - x)`, and squaring it gives `1, 2, 3, 4, 5`, which is `1/(1 - x)²`. Squaring `1 + x` gives `1 + 2x + x²`, so the first two coefficients are `1, 2`.

### Species: one function for many structures

A **species** says, for any set of labels, which structures can be built on them. Sets, arrangements and many other shapes are species. Writing a species as an interface lets one function count the structures of any species, which the three steps of the example below show.

The interface takes a constructor `F[_]` for the structures it builds. `Species` is an interface over a type constructor, as in the functor lesson, and each species is one `impl` of it:

```moxie
import combin

// A species: for any list of labels, the structures that can be built on them.
// Each structure is a list of labels, so a constructor F[_] holds the structures for one species.
interface Species[F[_]]
  static fn build[T](labels List[T]) F[T]
  fn count[T](self) Int

// Sets: the order doesn't matter, so each subset of the labels is one structure.
enum Sets[T]
  Subsets(items List[List[T]])

// Orders: a linear order of the labels, so each permutation is one structure.
enum Orders[T]
  Arrangements(items List[List[T]])

impl Species[Sets] for Sets
  override static fn build[T](labels List[T]) Sets[T]
    Subsets(combin.powerset(labels))
  override fn count[T](self) Int
    len(self.items)

impl Species[Orders] for Orders
  override static fn build[T](labels List[T]) Orders[T]
    Arrangements(combin.permutations(labels))
  override fn count[T](self) Int
    len(self.items)

// One function that works for any species: how many structures it builds on n labels.
fn how_many[F[_] Species](n Int) Int
  F.build((1..n) |> collect()).count()

println(how_many[Sets](3))
println(how_many[Orders](3))
println(how_many[Sets](4))
```

**Output:**
```
8
6
16
```

`how_many` never mentions `Subsets` or `Arrangements`. It builds the structures for `n` labels and counts them, and the interface picks the right code for each species. The counts match the formulas: `2` to the power `n` subsets, and `factorial(n)` arrangements.

This is the value-level version of combinatorial species. The full theory, which combines species with products and sums, needs more than one hole in a type constructor, so the guide doesn't cover it.

## Where to go next

- [Types that compute](47-types-that-compute.html) for the type-level machinery that `Species` uses.
- [Mapping, sequencing, and combining](37-functors-and-monads.html) for the interfaces over type constructors that the species example relies on.

---

[← Algebraic data types](79-algebraic-data-types.html) · [Contents](./) · [Unit parameters →](91-unit-parameters.html)
