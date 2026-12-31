---
layout: default
learn: true
title: "Tuples · Moxie Mixer’s Guide"
---
# 20. Tuples

In the Spec: [Tuples, enums, aliases, unions](../spec.html#s7), [Patterns and `when`](../spec.html#s9)
{: .specref}

A *tuple* groups a few values into one. It is moxie's way of making a record: a point is an `x` and a `y`, a user is a name and an age. Tuples hold values of any types, and each field has a name.

Long declarations and calls can run across several lines in one of two forms. The strict style separates items with commas. The free style puts one item on each line, with no commas. The examples here use the free style. The free style does not apply everywhere. A call with no arguments keeps its parentheses (`pair()`), because a bare name is a value. A call whose arguments fit on one line stays in strict style. A `Bin(...)` on one line keeps its brackets, as in `Bin(0xCA, v: bits(4), rest: bytes)`. A `Bin` that stands on a line of its own, after `name =`, as a `when` arm, or as a call's argument, takes its items one to a line under it, with no brackets. A function argument may also stand on a line of its own in free style, as `(x Int) -> x * 3` does under `map`; in strict style it keeps its parentheses, as in `apply(3)(n) -> n + 1`. A call that takes a block keeps its other arguments on the call's own line, with the block's items indented below it.

## An unnamed tuple

The simplest tuple is a few values in parentheses. You have already met them: `divmod` returned `(Int, Int)`.

```moxie
pair = (3, "three")

println(pair)
println(pair(0))
println(pair(1))
```
**Output:**

```
(3, "three")
3
three
```

A field of a tuple is read by its position in parentheses, starting at 0. A tuple binding takes the whole thing apart:

```moxie
pair = (3, "three")
number, word = pair

println("$number is $word")
```
**Output:**

```
3 is three
```

## Giving the fields names

Positions are easy to mix up. Put names on the fields and the tuple documents itself. Such a tuple needs no declaration; its type is made from what you write:

```moxie
user = (name: "Alice", age: 30)

println(user)
println(user.name)
println(user.age)
println(user(1))
```
**Output:**

```
(name: "Alice", age: 30)
Alice
30
30
```

A named field is read with a dot, or by position as before. Two tuples with the same field names and types are the same type.

## Declaring a tuple type

When you use the same shape in many places, declare it with `tuple`. A declaration gives the type a name and lists its fields, each as a name and a type, with no colons:

```moxie
tuple Point deriving show
  x Double
  y Double

p = Point(x: 1.5, y: 2.0)

println(p)
println(p.x * 3)
```
**Output:**

```
Point(x: 1.5, y: 2.0)
4.5
```

A short tuple can go on one line, with the fields in parentheses after the name:

```moxie
tuple Point deriving show
  x Int
  y Int

p = Point(3, 4)

println(p)
println(p.x + p.y)
```
**Output:**

```
Point(x: 3, y: 4)
7
```

You build a value by writing the type's name and the fields. You can name them, in any order, or give them by position when that is clear.

## Printing and comparing

A declared tuple doesn't print or compare until you ask. `deriving` lists what to generate: `show` (to print), `eq` (to compare with `==`), `ord` (to order with `<`), `hash` (to use as a Dict key or in a Set), and `read` (to parse from text):

```moxie
tuple Product deriving show, eq
  name String
  price Int

a = Product(name: "Keyboard", price: 120)
b = Product(name: "Keyboard", price: 120)
c = Product(name: "Mouse", price: 25)

println(a)
println(a == b)
println(a == c)
```
**Output:**

```
Product(name: "Keyboard", price: 120)
true
false
```

Comparing declared tuples is checked: without `deriving eq`, `==` on them is a compile error that tells you what to add.

```moxie
tuple Point
  x Int
  y Int

println(Point(1, 2) == Point(1, 2))
```
**The compiler says:**

```
error: `==` on `Point` needs `eq`: write `deriving eq` on its declaration (or an `impl Equatable`)
```

Nothing is compared, ordered, or hashed unless the declaration says so, which keeps the meaning of `==` under your control. (The unnamed tuples in the first part of this lesson need no `deriving`: they print and compare by their parts.)

## Changing a tuple: it makes a new one

Tuples are values, so you never change one in place. You make a new tuple that is the old one with some fields different. A *spread*, `p*`, brings in all the old fields, and the fields you write after it replace them:

```moxie
tuple Point deriving show
  x Int
  y Int

p = Point(3, 4)
q = Point(p*, y: 9)

println(p)
println(q)
```
**Output:**

```
Point(x: 3, y: 4)
Point(x: 3, y: 9)
```

`p` is unchanged. The `update` form says the same thing and reads well for several changes, because the new values can use the old ones:

```moxie
tuple Account deriving show
  name String
  score Int

a = Account("Bob", 150)
b = a.update
  score: a.score + 10

println(b)
```
**Output:**

```
Account(name: "Bob", score: 160)
```

A compound assignment works on a field too: `a.score += 10` means "rebind `a` to a copy with the score raised by ten".

```moxie
tuple Account deriving show
  name String
  score Int

a = Account("Bob", 150)
a.score += 10

println(a)
```
**Output:**

```
Account(name: "Bob", score: 160)
```

## Prepending and joining

Tuples have no `+`. To put a field in front of a tuple, or to join two tuples, spread the old ones into a new tuple literal. This works for unnamed tuples:

```moxie
t = (1, 2)
u = (3, 4)

println((0, t*))
println((t*, u*))
```
**Output:**

```
(0, 1, 2)
(1, 2, 3, 4)
```

Named tuples work the same way. A new field can come before or after a spread:

```moxie
n = (a: 1, b: 2)
m = (c: 3, d: 4)

println((z: 0, n*))
println((n*, m*))
```
**Output:**

```
(z: 0, a: 1, b: 2)
(a: 1, b: 2, c: 3, d: 4)
```

If two parts give the same name, the later value wins, and the field keeps the place where it first appeared, just as `Point(p*, y: 9)` does:

```moxie
n = (a: 1, b: 2)

println((n*, b: 7))
println((b: 7, n*))
```
**Output:**

```
(a: 1, b: 7)
(b: 2, a: 1)
```

A declared tuple is built the same way. Its spread supplies the fields it already has, and the new one is written after it:

```moxie
tuple Pair deriving show
  a Int
  b Int

tuple Triple deriving show
  a Int
  b Int
  c Int

p = Pair(1, 2)

println(Triple(p*, c: 9))
```
**Output:**

```
Triple(a: 1, b: 2, c: 9)
```

## Default values

Trailing fields can have defaults, written with `=`. The default must be something the compiler can work out ahead of time, such as a literal. Leave those fields out when you build the value:

```moxie
tuple Options deriving show
  host String = "localhost"
  port Int = 4000
  retries Int = 3

println(Options())
println(Options(retries: 5))
println(Options(host: "example.com", port: 80))
```
**Output:**

```
Options(host: "localhost", port: 4000, retries: 3)
Options(host: "localhost", port: 4000, retries: 5)
Options(host: "example.com", port: 80, retries: 3)
```

## Tuples as arguments

Tuples are the natural way to pass a bundle of values, and a function can ask only for the fields it needs. A parameter written `(name String, *)` accepts *any* tuple with at least a `name` field of type `String`, and ignores the rest:

```moxie
tuple Employee
  name String
  age Int
  salary Int

fn greet(who (name String, *)) String = "hi ${who.name}"

println(greet((name: "Alice", age: 30)))
println(greet(Employee(name: "Bo", age: 40, salary: 9)))
```
**Output:**

```
hi Alice
hi Bo
```

A tuple whose fields don't include what the function asks for is a compile error that names the missing field.

## Taking tuples apart with patterns

A pattern with the type's name takes a tuple apart in a binding, and can name only some of the fields:

```moxie
tuple Point
  x Double
  y Double

Point(x, y) = Point(1.5, 2.0)

println("$x $y")
```
**Output:**

```
1.5 2.0
```

The [lesson on patterns](19-patterns.html) shows every shape a pattern can take, in `when`, in function parameters, and in `is` tests.

## A tuple holding a resource

A tuple that holds something that must be closed or handed over exactly once, such as a channel end, is itself such a resource. The [lessons on resources and concurrency](22-fibers-and-channels.html) cover that.

## Tuples that hold tuples

A tuple may hold another tuple, and a tuple may hold a list of itself, as long as the recursion can end. A list can be empty, so a tree of tuples can stop there:

```moxie
tuple Rose
  n Int
  kids List[Rose]

leaf = Rose(3, List[Rose]())
root = Rose(1, List(leaf, Rose(2, List[Rose]())))

println(len(root.kids))
println(root.n)
```
**Output:**

```
2
1
```

A tuple can't hold itself directly, or through a field or an `Array` of itself, because it has a fixed size and every value would need another one. `tuple Node(next Node)` and `tuple Node(next Array[Node][2])` are compile errors. An enum ends a recursion with a case that has no payload, such as `Leaf` in `enum Tree`, as the [lesson on enums](13-enums.html) shows.

---

[← Decorators](92-decorators.html) · [Contents](./) · [Enums →](13-enums.html)
