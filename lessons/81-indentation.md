# Indentation

Moxie uses indentation to show which statements belong together. A line that ends with a block header (such as `if`, `for`, `fn`, or `impl`) has no colon: the lines that follow it and are indented further form its block. Indentation is part of the syntax, so the program's shape is visible on the page.

## Blocks

The block of an `if` is every statement indented under it. Indent by two spaces at each level:

```moxie
n = 7
if n > 5
  println("big")
  println("really big")

println("done")
```
```output
big
really big
done
```

The `println("done")` line is not indented under the `if`, so it always runs.

Functions and loops use the same rule:

```moxie
fn area(w Int, h Int) Int
  w * h

for i in List(1, 2)
  println(area(i, 3))
```
```output
3
6
```

## One-line form

A short block can stay on the header's line by putting `then` after the condition. This is for a single statement only:

```moxie
n = 7
if n > 5 then println("big again")
```
```output
big again
```

## Nested blocks

Each level of nesting adds two spaces. The outer `if` contains the inner `if`:

```moxie
score = 85
if score >= 50
  if score >= 80
    println("excellent")

  else
    println("pass")

else
  println("fail")
```
```output
excellent
```

## Continuation lines

A long expression can continue on the next line when the line is clearly unfinished, as with a pipeline that starts each stage with `|>`. The continuation lines are indented under the first line:

```moxie
xs = List(1, 2, 3)
total = xs
  |> map((n) -> n * 2)
  |> collect()

println(total)
```
```output
List(2, 4, 6)
```

A binding can also put its value on the lines below the `=`. The value is indented under the name, as `List` is here:

```moxie
primes =
  List
    2
    3
    5

println(len(primes))
```
```output
3
```

## Indentation and the rest of the language

Indentation alone decides where a block ends, so there are no braces and no end keywords. The next lesson, [Strict and free style]({{L:strict-and-free-style}}), covers how moxie checks the layout of your code and where it lets you relax it.
