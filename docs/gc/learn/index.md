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
2. [Strict and free style](60-strict-and-free-style.html)
3. [Your first program](02-first-program.html)
4. [Values and names](03-values-and-names.html)
5. [Moxie for imperative programmers](58-for-imperative-programmers.html)
6. [Numbers](04-numbers.html)
7. [Text](05-text.html)
8. [Templates and locales](59-fmt-and-locales.html)
9. [Truth and choices](06-truth-and-choices.html)
10. [Loops](07-loops.html)

## Functions

11. [Functions](08-functions.html)
12. [Anonymous functions and closures](09-lambdas-and-closures.html)
13. [Recursion and function clauses](10-recursion-and-clauses.html)
14. [Generic functions](11-generics.html)

## Data

15. [Tuples](12-tuples.html)
16. [Enums](13-enums.html)
17. [Missing values and failures: Option and Result](14-missing-and-failed.html)
18. [Lists](15-lists.html)
19. [Arrays and grids](16-arrays.html)
20. [In-place algorithms: `mutable` blocks](56-mutable-blocks.html)
21. [Dicts and sets](17-dicts-and-sets.html)
22. [Naming types: aliases, opaque types, and unions](18-types-of-types.html)
23. [Patterns](19-patterns.html)
24. [Binary patterns and taking a value apart by its type](51-binary-patterns-and-type-tags.html)
25. [Methods and interfaces](20-interfaces.html)

## Pipelines and streams

26. [Pipelines and streams](21-streams-and-pipelines.html)
27. [One pipeline, one collect](67-one-pipeline-one-collect.html)
28. [More stream tools: sources you build](61-more-stream-tools.html)
29. [Pipe slots, `seq`, and doing work once](50-pipe-slots-and-caching.html)

## Concurrency

30. [Fibers and channels](22-fibers-and-channels.html)
31. [Waiting on several things: select, timers, and cancelling](23-select-timers-cancel.html)
32. [Atoms and futures](24-atoms-and-futures.html)
33. [Session types: a channel that remembers the conversation](52-session-types.html)

## Quality and larger programs

34. [Testing, assertions, and checking](25-testing.html)
35. [Formatting and checking: `moxie fmt` and `moxie check`](57-formatting-and-checking.html)
36. [Documentation and doctests](80-documentation.html)
37. [Errors in larger programs](26-errors-in-larger-programs.html)
38. [Limits, pools, and the memory budget](53-limits-pools-memory.html)

## Packages

39. [Packages and imports](27-packages.html)
40. [Input, output, and files](28-input-output-files.html)
41. [Builders: a DSL without macros](29-builders-and-blocks.html)

## Data from outside

42. [JSON and data from outside](30-json.html)
43. [Regular expressions](31-regex.html)
44. [Statistics and prediction](32-statistics.html)
45. [Networking, deadlines, and parallel work](33-networking.html)
46. [Units of measure](34-units.html)
47. [Databases with SQL](35-sql.html)

## Functional programming

48. [Values, purity, and composing functions](36-purity-and-composition.html)
49. [Mapping, sequencing, and combining: functors, applicatives, and monads](37-functors-and-monads.html)
50. [`for` comprehensions](38-for-comprehensions.html)
51. [State, lenses, lazy sequences, and monoids](39-state-lenses-monoids.html)
52. [Tagless final: the expression problem, or one program, many interpreters](40-tagless-final.html)
53. [A data type that grows: the expression problem revisited](41-open-data-types.html)
54. [Programs with effects as data: the freer monad](42-freer-monad.html)
55. [GADTs and typestate](43-gadts-and-typestate.html)
56. [Reader, writer, and continuations](62-reader-writer-continuations.html)
57. [Transformers and the mtl classes](63-transformers.html)

## Designing with interfaces

58. [Receiver blocks, interface composition, and mocks](45-receiver-blocks-and-mocks.html)
59. [Typeclasses](46-typeclasses.html)
60. [Types that compute](47-types-that-compute.html)

## Fields and promises

61. [Properties, field delegates, and proxies](48-properties-delegates-proxies.html)
62. [Refined parameters: proofs in the signature](49-refined-parameters.html)
63. [Contracts: where and invariant](55-contracts.html)

## Your program and its machine

64. [The system around your program](44-the-system-around-your-program.html)
65. [Calling C](54-calling-c.html)
66. [Byte streams: Reader and Writer](65-byte-streams.html)
67. [Moxie and moxie/gc side by side](60-the-two-dialects.html)
68. […moxie: the rest of the moxie toolbox](66-the-rest-of-moxie.html)

## Ideas and applications

69. [Side effects and referential transparency](68-side-effects-and-referential-transparency.html)
70. [Eager and lazy evaluation](69-eager-and-lazy-evaluation.html)
71. [Call by value, reference, name, and need](70-call-by-value-reference-name-and-need.html)
72. [The pyramid of doom](71-the-pyramid-of-doom.html)
73. [Iterators and generators](72-iterators-and-generators.html)
74. [Existential types](73-existential-types.html)
75. [Modularity and encapsulation without classes](74-modularity-and-encapsulation.html)
76. [Unifying tuples and parameter lists](75-unifying-tuples-and-parameters.html)
77. [Multiple dispatch](78-multiple-dispatch.html)
78. [Machine learning, lite](76-machine-learning-lite.html)
79. [Where to go next](64-where-to-go-next.html)

## Reference

80. [Converting between number types](77-converting-number-types.html)
81. [Algebraic data types](79-algebraic-data-types.html)
