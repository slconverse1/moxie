# Overview

A library is a set of packages in one folder that someone else wrote and you use without changing it. Moxie's standard libraries come with the language, so there is nothing to install. Each one is a set of functions, types, and patterns you reach through an `import`. The lessons in this section cover the libraries you are most likely to use first.

## Getting a library into your program

You access a library with `import`. Three forms cover most cases:

```moxie
import stats

println(stats.mean(Array(1.0, 2.0, 3.0)))
```
```output
2.0
```

`import stats` brings the package in under its own name, so you call its functions with a dot. You can rename it when the name is long or clashes with another:

```moxie
import stats as s

println(s.mean(Array(1.0, 2.0, 3.0)))
```
```output
2.0
```

Or you can name just the things you need, and call them without a prefix:

```moxie
import names (mean) from stats

println(mean(Array(1.0, 2.0, 3.0)))
```
```output
2.0
```

The second and third forms keep your code short. The first keeps it clear about where each name comes from. The package lesson, [Packages]({{L:packages}}), describes how you write your own packages in the same way.

## The standard packages

These are the packages that come with moxie, each imported by name, and the lessons that cover them:

@nogc
- **Algorithms** ([Algorithms](../libraries/algo.html)) sorting, searching, and other common routines over collections.
- **Combinatorics** ([Combinatorics](../libraries/combin.html)) choosing and arranging items: subsets, permutations, and counts.
@end
@gc
- **Algorithms** ([Algorithms](../../libraries/algo.html)) sorting, searching, and other common routines over collections.
- **Combinatorics** ([Combinatorics](../../libraries/combin.html)) choosing and arranging items: subsets, permutations, and counts.
@end
- **Byte streams** ([Byte streams](65-byte-streams.html)) the `Reader` and `Writer` interfaces, and in-memory buffers.
- **JSON** ([JSON](30-json.html)) reads and writes structured data.
@nogc
- **CBOR** ([CBOR](../libraries/cbor.html)) the binary form of the same data (RFC 8949), with `encode` and `decode`.
@end
@gc
- **CBOR** ([CBOR](../../libraries/cbor.html)) the binary form of the same data (RFC 8949), with `encode` and `decode`.
@end
- **Regular expressions** ([Regular expressions]({{L:regex}})) match and replace patterns in text.
- **Data science** ([Data science]({{L:statistics}})) computes means, spreads, and correlations of numbers.
- **Networking** ([Networking](33-networking.html)) talks to other programs over a socket or HTTP.
- **Machine learning** ([Machine learning, lite]({{L:machine-learning-lite}})) fits simple models to data.
@nogc
- **Session types** ([Session types](../libraries/session.html)) typed protocols between the parts of a program.
@end
@gc
- **Session types** ([Session types](../../libraries/session.html)) typed protocols between the parts of a program.
@end

SQLite, files, the standard streams, and dates and times are built into the language and need no import; see [SQLite](35-sql.html), [Input and output](28-input-output-files.html), and [Calendar arithmetic](44-the-system-around-your-program.html#calendar-arithmetic).
@nogc
- **Functional programming** ([fp.cont](../libraries/fp-cont.html), [fp.freer](../libraries/fp-freer.html), [fp.reader](../libraries/fp-reader.html), [fp.state](../libraries/fp-state.html), [fp.writer](../libraries/fp-writer.html), and [fp.trans](../libraries/fp-trans.html)) continuations, the freer, reader, state, and writer monads, and monad transformers.
@end
@gc
- **Functional programming** ([fp.cont](../../libraries/fp-cont.html), [fp.freer](../../libraries/fp-freer.html), [fp.reader](../../libraries/fp-reader.html), [fp.state](../../libraries/fp-state.html), [fp.writer](../../libraries/fp-writer.html), and [fp.trans](../../libraries/fp-trans.html)) continuations, the freer, reader, state, and writer monads, and monad transformers.
@end

Here is a regular expression, imported like any other package:

```moxie
import regex

println(regex.is_match(regex.must("a+"), "caaat"))
```
```output
true
```

## Functional programming

The functional programming modules are a library too, but they reach further into the language. They give you types such as monads and state, and they explain how a program can be built from pure functions. The functional programming lessons begin with [Purity and composition]({{L:purity-and-composition}}), and [Functors and monads]({{L:functors-and-monads}}) introduces the types that the `fp` modules provide.

Some of these modules exist only in GC-on mode, which you select with `--gc`. [The two modes]({{L:gc-on-and-off}}) explains which features each mode has.

## Where to go next

Start with whichever library your program needs. Each library lesson links to a full reference page with every function and its description. The reference for the whole language is the [Spec](../spec.html#s5), and its packages section is the place to read about imports in full.
