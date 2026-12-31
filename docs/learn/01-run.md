---
layout: default
learn: true
title: "Running moxie · Moxie Mixer’s Guide"
---
# 1. Running moxie

In the Spec: [Tooling, tests, and checks](../spec.html#s24), [Program arguments and environment](../spec.html#s22)
{: .specref}

Before any language, you need a way to run programs. There are three, from least to most effort.

**In your browser.** The [Try page](../try.html) runs a program on this site with nothing to install. It is a sandbox: no network, no native libraries, and files that live only in the page. It is the quickest way to try an example from this course.

**With the interpreter.** The reference interpreter is plain Python 3.11 or later, and nothing else. Download [moxie.zip](../moxie.zip), unzip it, and you have a folder named `moxie`. Put a program in a file whose name ends in `.mxi` next to that folder and run it from there. Here is a program, saved as `hello.mxi`:

```moxie
name = "world"

println("Hello, $name!")
```
**Output:**

```
Hello, world!
```

and the command that runs it:

```
$ python3 -m moxie run hello.mxi
Hello, world!
```

**From a clone of the repository.** `git clone https://github.com/slconverse1/moxie` gets you the interpreter, the examples, and the tests. `python3 -m moxie run examples/gradebook.mxi` runs one of the examples.

## The four commands

The interpreter takes a command and a file:

| Command | What it does |
|---|---|
| `python3 -m moxie run hello.mxi` | checks the program, then runs it |
| `python3 -m moxie check hello.mxi` | checks the program and stops: nothing runs |
| `python3 -m moxie test hello.mxi` | runs the program's `test` blocks ([lesson on testing](25-testing.html)) |
| `python3 -m moxie repl` | an interactive session: type an expression, see its value and its type |

"Checks" matters. Moxie finds most mistakes before the program starts: a name that doesn't exist, a number where text was expected, a function called with the wrong arguments. You will see many examples of those compile-time errors in this course, because they are how the language teaches you.

## The REPL

The REPL is the fastest way to explore. Type an expression and it prints the type and the value. The newest result is kept as `$res1`, the one before it as `$res2`, and so on, so the next line can use it. A binding is remembered for the rest of the session:

```
$ python3 -m moxie repl
moxie> 6 * 7
$res1 Int = 42
moxie> $res1 + 1
$res1 Int = 43
moxie> greeting = "hi"
greeting String = "hi"
moxie> "$greeting there"
$res1 String = "hi there"
```

`:help` lists the commands and `:quit` leaves.

## Two modes

Moxie runs in one of two modes, and the lessons say which one a passage is about. With GC off (the default), values that own something (a file, a socket, a big buffer) are tracked by the compiler, and you move them or close them. With GC on, a garbage collector takes over those jobs. The two are the same language for nearly everything in this course. Add `--gc` to any command to run with GC on: `python3 -m moxie --gc run hello.mxi`.
## Two styles

Calls, collections, and declarations can be written in strict style, with commas and parentheses, or in free style, with indentation instead. [Strict and free style](60-strict-and-free-style.html) covers both.

## Windows, macOS, Linux

Unix is the main platform for moxie (macOS, Linux and similar). Check `python3 --version`: if it is older than 3.11, install a current Python from python.org, with `brew install python` on a Mac, or with your system's package manager. Windows has not been tested yet; in principle it should work with `py -m moxie run hello.mxi` from the folder that holds `moxie`.

## An editor

Any text editor works. A [VS Code extension](https://github.com/slconverse1/moxie/tree/main/tools/editor/vscode-moxie) and a [vim syntax file](https://github.com/slconverse1/moxie/tree/main/tools/editor/vim) give colors and 2-space indentation. Indentation matters in moxie: a block is written by indenting its lines two spaces, as you will see in a few lessons.

## The tools that come with moxie

Every tool is a command of the same `moxie` program, and each one works on the same files `moxie run` does.

- `moxie fmt FILE-or-FOLDER` is the pretty printer. It rewrites each file into one layout: two spaces per level of indentation, no trailing spaces, and no extra blank lines. `moxie fmt --check` reports the files that would change and writes nothing. `moxie fmt --stdout FILE` prints the formatted text instead of writing it.
`moxie fmt --suggest FILE` lists places where the code could be written better, such as a bare `Array` line under a typed binding that repeats its type. It writes nothing, and the formatter never makes these changes itself.
- `moxie check FILE` reads the whole program and reports mistakes without running it. `moxie test FILE` runs the test blocks. `moxie run FILE` runs the program, and `moxie -e 'code'` runs a snippet.
- `moxie repl` starts an interactive session. Each expression prints its value and its type, and the newest result is `$res1`, then `$res2`, and so on.
- `moxie doc FILE -o FOLDER` writes documentation from the `///` comments in a file, and it checks the examples in those comments. `--format md` writes Markdown instead of HTML, and `--check` checks without writing.
- `moxie pools FILE` counts the resources the program creates, and `moxie lsp` starts a language server, which an editor uses for errors, formatting, and an outline.
- `moxie schema SAMPLE` writes tuple declarations from a sample JSON or CSV file, and `moxie bindgen HEADER` writes foreign declarations from a C header.

## Reading the documentation offline

The documentation comes with the source, so you do not need the website. In a clone of the repository, `docs/reference.md` lists every keyword, type, and function, `docs/spec.md` is the language specification, and `docs/learn/` holds this guide as one page per lesson. They are plain Markdown, so any text viewer works. The `moxie.zip` download holds only the interpreter, so clone the repository to have the documentation with it.

For your own code, write a `///` comment above a function, and `moxie doc` turns those comments into a page you can open in a browser or read as Markdown.

---

[Contents](./) · [Your first program →](02-first-program.html)
