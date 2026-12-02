---
layout: default
dialect: gc
learn: true
title: "Moxie/gc Mixer’s Guide"
---
# MOXIE/GC MIXER’S GUIDE

This is the learning guide for mixers—moxie programmers. Each lesson explains one idea, shows it in small programs, and shows exactly what those programs print. Every example is complete, so you can copy any of them into a file and run it, and every output was produced by running the example on the reference interpreter.

The course has no exercises. It has examples, many of them, and it tries to say what the language does and why. Moxie is a *design language*: a written specification and a working reference interpreter, not yet a compiler that produces native programs. So what you learn here is the language as designed, and what you run is the interpreter that implements it.

You don't need to know any functional programming. If you do, the lessons point out where moxie differs from what you might expect. For the exact rules, the [Spec](../spec.html) is the reference, and the [Tutorial](../tutorial.html) builds one larger program from start to finish.


## Getting started

1. [Running moxie](01-run.html)
60. [Strict and free style](60-strict-and-free-style.html)
2. [Your first program](02-first-program.html)
3. [Values and names](03-values-and-names.html)
58. [Moxie for imperative programmers](58-for-imperative-programmers.html)
4. [Numbers](04-numbers.html)
5. [Text](05-text.html)
59. [Templates and locales](59-fmt-and-locales.html)
6. [Truth and choices](06-truth-and-choices.html)
7. [Loops](07-loops.html)

## Functions

8. [Functions](08-functions.html)
9. [Anonymous functions and closures](09-lambdas-and-closures.html)
10. [Recursion and function clauses](10-recursion-and-clauses.html)
11. [Generic functions](11-generics.html)

## Data

12. [Tuples](12-tuples.html)
13. [Enums](13-enums.html)
14. [Missing values and failures: Option and Result](14-missing-and-failed.html)
15. [Lists](15-lists.html)
16. [Arrays and grids](16-arrays.html)
56. [In-place algorithms: `mutable` blocks](56-mutable-blocks.html)
17. [Dicts and sets](17-dicts-and-sets.html)
18. [Naming types: aliases, opaque types, and unions](18-types-of-types.html)
19. [Patterns](19-patterns.html)
51. [Binary patterns and taking a value apart by its type](51-binary-patterns-and-type-tags.html)
20. [Methods and interfaces](20-interfaces.html)

## Pipelines and streams

21. [Pipelines and streams](21-streams-and-pipelines.html)
67. [One pipeline, one collect](67-one-pipeline-one-collect.html)
61. [More stream tools: sources you build](61-more-stream-tools.html)
50. [Pipe slots, `seq`, and doing work once](50-pipe-slots-and-caching.html)

## Concurrency

22. [Fibers and channels](22-fibers-and-channels.html)
23. [Waiting on several things: select, timers, and cancelling](23-select-timers-cancel.html)
24. [Atoms and futures](24-atoms-and-futures.html)
52. [Session types: a channel that remembers the conversation](52-session-types.html)

## Quality and larger programs

25. [Testing, assertions, and checking](25-testing.html)
57. [Formatting and checking: `moxie fmt` and `moxie check`](57-formatting-and-checking.html)
80. [Documentation and doctests](80-documentation.html)
26. [Errors in larger programs](26-errors-in-larger-programs.html)
53. [Limits, pools, and the memory budget](53-limits-pools-memory.html)

## Packages

27. [Packages and imports](27-packages.html)
28. [Input, output, and files](28-input-output-files.html)
29. [Builders: a DSL without macros](29-builders-and-blocks.html)

## Data from outside

30. [JSON and data from outside](30-json.html)
31. [Regular expressions](31-regex.html)
32. [Statistics and prediction](32-statistics.html)
33. [Networking, deadlines, and parallel work](33-networking.html)
34. [Units of measure](34-units.html)
35. [Databases with SQL](35-sql.html)

## Functional programming

36. [Values, purity, and composing functions](36-purity-and-composition.html)
37. [Mapping, sequencing, and combining: functors, applicatives, and monads](37-functors-and-monads.html)
38. [`for` comprehensions](38-for-comprehensions.html)
39. [State, lenses, lazy sequences, and monoids](39-state-lenses-monoids.html)
40. [Tagless final: the expression problem, or one program, many interpreters](40-tagless-final.html)
41. [A data type that grows: the expression problem revisited](41-open-data-types.html)
42. [Programs with effects as data: the freer monad](42-freer-monad.html)
43. [GADTs and typestate](43-gadts-and-typestate.html)
62. [Reader, writer, and continuations](62-reader-writer-continuations.html)
63. [Transformers and the mtl classes](63-transformers.html)

## Designing with interfaces

45. [Receiver blocks, interface composition, and mocks](45-receiver-blocks-and-mocks.html)
46. [Typeclasses](46-typeclasses.html)
47. [Types that compute](47-types-that-compute.html)

## Fields and promises

48. [Properties, field delegates, and proxies](48-properties-delegates-proxies.html)
49. [Refined parameters: proofs in the signature](49-refined-parameters.html)
55. [Contracts: where and invariant](55-contracts.html)

## Your program and its machine

44. [The system around your program](44-the-system-around-your-program.html)
54. [Calling C](54-calling-c.html)
65. [Byte streams: Reader and Writer](65-byte-streams.html)
60. [Moxie and moxie/gc side by side](60-the-two-dialects.html)
66. […moxie: the rest of the moxie toolbox](66-the-rest-of-moxie.html)

## Ideas and applications

68. [Side effects and referential transparency](68-side-effects-and-referential-transparency.html)
69. [Eager and lazy evaluation](69-eager-and-lazy-evaluation.html)
70. [Call by value, reference, name, and need](70-call-by-value-reference-name-and-need.html)
71. [The pyramid of doom](71-the-pyramid-of-doom.html)
72. [Iterators and generators](72-iterators-and-generators.html)
73. [Existential types](73-existential-types.html)
74. [Modularity and encapsulation without classes](74-modularity-and-encapsulation.html)
75. [Unifying tuples and parameter lists](75-unifying-tuples-and-parameters.html)
78. [Multiple dispatch](78-multiple-dispatch.html)
76. [Machine learning, lite](76-machine-learning-lite.html)
64. [Where to go next](64-where-to-go-next.html)

## Reference

77. [Converting between number types](77-converting-number-types.html)
79. [Algebraic data types](79-algebraic-data-types.html)
