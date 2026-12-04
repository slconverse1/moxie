---
layout: default
dialect: gc
learn: true
title: "Documentation and doctests · Moxie/gc Mixer’s Guide"
---
# 42. Documentation and doctests

In the Spec: [Tooling, tests, and checks](../spec.html#s24)
{: .specref}

Moxie keeps documentation next to the code it describes. Two kinds of comment do two jobs: `//` tells a reader of the code why a line is there, and `///` documents the declaration below it. A `///` line can also hold an example, and `moxie test` checks that the example is still true. `moxie doc` turns the same comments into a documentation page. This lesson covers the two comments, the checked examples, and the page.

## Two kinds of comment

A `//` comment is for someone reading the code: it says why, not what. A `///` comment belongs to the declaration directly below it, and `moxie doc` shows it:

```moxie
// The screen counts rows down, so moving up means subtracting.
/// Moves a point up by `n` rows.
fn up(row Int, n Int) Int = row - n
println(up(10, 3))
```
**Output:**

```
7
```

A `/* ... */` comment can switch a block of code off, and it can nest, so a region that already has block comments can be commented out too.

## Examples that are checked

A line that starts `/// >` is an expression, and the `///` lines after it are the value it should give, written as `show` prints it. `moxie test` runs every example in its own fiber:

```moxie
/// Doubles a number.
///
/// > double(4)
/// 8
fn double(x Int) Int
  x * 2

/// Adds one.
/// > add_one(9)
/// 10
fn add_one(x Int) Int = x + 1
```
**Output:**

```
0 passed, 0 failed
ok    doctest double: double(4)
ok    doctest add_one: add_one(9)
```

The `0 passed, 0 failed` line counts the `test` blocks, and this file has none. If an example is wrong, the failure names the declaration. Change `add_one`'s expected value to `11` and `moxie test` reports that `doctest add_one` fails, with the value it actually got. An example is part of the program, so it can't drift out of date without a test failing.

## Making the page

A documentation page is made for a package, a folder with a `Moxie.toml`. `moxie doc` writes a folder of static HTML pages, and `moxie doc --format md` writes Markdown instead. A documentation page is made for a package, a folder with a `Moxie.toml`. `moxie doc` writes a folder of static HTML pages, and `moxie doc --format md` writes Markdown instead. For the two functions above, the page for `double` has its signature, the text "Doubles a number.", and the example `> double(4)` with its value `8`, and the page for `add_one` has the same parts.

Each item shows its signature with its types, its `///` text, its effects, and its examples. A function that only computes from its arguments is marked pure, and a function that prints or reads a file has its effects listed. Only exported names appear by default. `--private` adds the rest, so a helper that the package keeps to itself is documented only when you ask for it.

## What to remember

- Use `//` to say why, and `///` to say what a declaration is for.
- Put an example in a `///` comment with `/// >` and the expected value below it. `moxie test` checks it, and `moxie doc` shows it.
- `moxie doc` makes the page from the same comments. Use `--format md` for Markdown and `--private` to include the names the package doesn't export.

---

[← Formatting and checking: `moxie fmt` and `moxie check`](57-formatting-and-checking.html) · [Contents](./) · [Errors in larger programs →](26-errors-in-larger-programs.html)
