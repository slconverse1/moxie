---
layout: default
learn: true
title: "Moxie Mixer’s Guide"
---
# MOXIE MIXER’S GUIDE

This is the learning guide for mixers—moxie programmers. Each lesson explains one idea, shows it in small programs, and shows exactly what those programs print. Every example is complete, so you can copy any of them into a file and run it, and every output was produced by running the example on the reference interpreter.

The course has no exercises. It has examples, many of them, and it tries to say what the language does and why. Moxie is a *design language*: a written specification and a working reference interpreter, not yet a compiler that produces native programs. So what you learn here is the language as designed, and what you run is the interpreter that implements it.

You don't need to know any functional programming. If you do, the lessons point out where moxie differs from what you might expect. For the exact rules, the [Spec](../spec.html) is the reference, and the [Tutorial](../tutorial.html) builds one larger program from start to finish.


## Getting started

<ol class="lessons" start="1">
<li><a href="01-run.html">Running moxie</a></li>
<li><a href="02-first-program.html">Your first program</a></li>
<li><a href="81-indentation.html">Indentation</a></li>
<li><a href="60-strict-and-free-style.html">Strict and free style</a></li>
<li><a href="03-values-and-names.html">Values and names</a></li>
<li><a href="04-numbers.html">Numbers</a></li>
<li><a href="34-units.html">Units of measure</a></li>
<li><a href="05-text.html">Text</a></li>
<li><a href="59-fmt-and-locales.html">Templates and locales</a></li>
<li><a href="06-truth-and-choices.html">Truth and choices</a></li>
<li><a href="07-loops.html">Loops</a></li>
<li><a href="85-top-level-files-and-the-entry-file.html">Top-level files, the entry file, startup, and shutdown</a></li>
</ol>

## Functions

<ol class="lessons" start="13">
<li><a href="08-functions.html">Functions</a></li>
<li><a href="83-modifiers-and-their-order.html">Modifiers and their order</a></li>
<li><a href="09-lambdas-and-closures.html">Anonymous functions and closures</a></li>
<li><a href="10-recursion-and-clauses.html">Recursion and function clauses</a></li>
<li><a href="11-generics.html">Generic functions</a></li>
<li><a href="70-call-by-value-reference-name-and-need.html">Call by value, reference, name, and need</a></li>
<li><a href="92-decorators.html">Decorators</a></li>
</ol>

## Data

<ol class="lessons" start="20">
<li><a href="12-tuples.html">Tuples</a></li>
<li><a href="13-enums.html">Enums</a></li>
<li><a href="14-missing-and-failed.html">Missing values and failures: Option and Result</a></li>
<li><a href="15-lists.html">Lists</a></li>
<li><a href="16-arrays.html">Arrays and grids</a></li>
<li><a href="16a-sizes-in-types.html">Sizes in types</a></li>
<li><a href="16b-moving-collections.html">Moving collections</a></li>
<li><a href="56-mutable-blocks.html">In-place algorithms: <code>mutable</code> blocks</a></li>
<li><a href="17-dicts-and-sets.html">Dicts and sets</a></li>
<li><a href="18-types-of-types.html">Naming types: aliases, opaque types, and unions</a></li>
<li><a href="19-patterns.html">Patterns</a></li>
<li><a href="51-binary-patterns-and-type-tags.html">Binary patterns and taking a value apart by its type</a></li>
<li><a href="20-interfaces.html">Methods and interfaces</a></li>
<li><a href="69-eager-and-lazy-evaluation.html">Eager and lazy evaluation</a></li>
</ol>

## Pipelines and streams

<ol class="lessons" start="34">
<li><a href="21-streams-and-pipelines.html">Pipelines and streams</a></li>
<li><a href="67-one-pipeline-one-collect.html">One pipeline, one collect</a></li>
<li><a href="61-more-stream-tools.html">More stream tools: sources you build</a></li>
<li><a href="50-pipe-slots-and-caching.html">Pipe slots, <code>seq</code>, and doing work once</a></li>
</ol>

## Concurrency

<ol class="lessons" start="38">
<li><a href="22-fibers-and-channels.html">Fibers and channels</a></li>
<li><a href="23-select-timers-cancel.html">Waiting on several things: select, timers, and cancelling</a></li>
<li><a href="24-atoms-and-futures.html">Atoms and futures</a></li>
<li><a href="52-session-types.html">Session types: a channel that remembers the conversation</a></li>
</ol>

## Quality and larger programs

<ol class="lessons" start="42">
<li><a href="25-testing.html">Testing, assertions, and checking</a></li>
<li><a href="57-formatting-and-checking.html">Formatting and checking: <code>moxie fmt</code> and <code>moxie check</code></a></li>
<li><a href="80-documentation.html">Documentation and doctests</a></li>
<li><a href="26-errors-in-larger-programs.html">Errors in larger programs</a></li>
<li><a href="53-limits-pools-memory.html">Limits, pools, and the memory budget</a></li>
</ol>

## Packages

<ol class="lessons" start="47">
<li><a href="27-packages.html">Packages and imports</a></li>
<li><a href="28-input-output-files.html">Input, output, and files</a></li>
<li><a href="29-builders-and-blocks.html">Builders: a DSL without macros</a></li>
</ol>

## Data from outside

<ol class="lessons" start="50">
<li><a href="30-json.html">JSON</a></li>
<li><a href="30a-schemas-from-samples.html">Types from sample files</a></li>
<li><a href="33-networking.html">Networking, deadlines, and parallel work</a></li>
<li><a href="35-sql.html">Databases with SQLite</a></li>
<li><a href="35a-typed-rows.html">Typed rows and the schema</a></li>
</ol>

## Libraries

<ol class="lessons" start="55">
<li><a href="82-libraries-overview.html">Overview</a></li>
<li><a href="31-regex.html">Regular expressions</a></li>
<li><a href="32-statistics.html">Data science</a></li>
<li><a href="76-machine-learning-lite.html">Machine learning, lite</a></li>
</ol>

## Functional programming

<ol class="lessons" start="59">
<li><a href="36-purity-and-composition.html">Values, purity, and composing functions</a></li>
<li><a href="37-functors-and-monads.html">Mapping, sequencing, and combining: functors, applicatives, and monads</a></li>
<li><a href="93-variance.html">Variance</a></li>
<li><a href="84-comprehensions.html">Comprehensions</a></li>
<li><a href="38-for-comprehensions.html"><code>for</code> blocks: chaining <code>Result</code> and <code>Option</code></a></li>
<li><a href="72-iterators-and-generators.html">Iterators and generators</a></li>
<li><a href="39-state-lenses-monoids.html">State, lenses, lazy sequences, and monoids</a></li>
<li><a href="40-tagless-final.html">Tagless final: the expression problem, or one program, many interpreters</a></li>
<li><a href="41-open-data-types.html">A data type that grows in 2D: the expression problem revisited</a></li>
<li><a href="42-freer-monad.html">Programs with effects as data: the freer monad</a></li>
<li><a href="43-gadts-and-typestate.html">GADTs and typestate</a></li>
<li><a href="62-reader-writer-continuations.html">Reader, writer, and continuations</a></li>
<li><a href="63-transformers.html">Transformers and the mtl classes</a></li>
</ol>

## Designing with interfaces

<ol class="lessons" start="72">
<li><a href="45-receiver-blocks-and-mocks.html">Receiver blocks, interface composition, and mocks</a></li>
<li><a href="46-typeclasses.html">Typeclasses</a></li>
<li><a href="73-existential-types.html">Existential types</a></li>
<li><a href="47-types-that-compute.html">Types that compute</a></li>
</ol>

## Fields, functions, and promises

<ol class="lessons" start="76">
<li><a href="48-properties-delegates-proxies.html">Properties, field delegates, storage delegates, and proxies</a></li>
<li><a href="49-refined-parameters.html">Refined parameters: proofs in the signature</a></li>
<li><a href="55-contracts.html">Contracts: where and invariant</a></li>
</ol>

## Your program and its machine

<ol class="lessons" start="79">
<li><a href="44-the-system-around-your-program.html">The system around your program</a></li>
<li><a href="54-calling-c.html">Calling C</a></li>
<li><a href="65-byte-streams.html">Byte streams: Reader and Writer</a></li>
<li><a href="60-gc-on-and-off.html">Moxie with GC on and off, side by side</a></li>
<li><a href="66-the-rest-of-moxie.html">…moxie: the rest of the moxie toolbox</a></li>
<li><a href="87-the-manifest.html">The manifest</a></li>
<li><a href="89-dependencies.html">Dependencies</a></li>
</ol>

## Bringing it home

<ol class="lessons" start="86">
<li><a href="68-side-effects-and-referential-transparency.html">Side effects and referential transparency</a></li>
<li><a href="71-the-pyramid-of-doom.html">The pyramid of doom</a></li>
<li><a href="74-modularity-and-encapsulation.html">Modularity and encapsulation without classes</a></li>
<li><a href="75-unifying-tuples-and-parameters.html">Unifying tuples and parameter lists</a></li>
<li><a href="78-multiple-dispatch.html">Multiple dispatch</a></li>
<li><a href="95-the-interpreter-for-prototyping.html">The interpreter for prototyping</a></li>
<li><a href="96-two-stage-development.html">Two-stage application development</a></li>
<li><a href="58-for-imperative-programmers.html">Moxie for imperative programmers</a></li>
<li><a href="64-where-to-go-next.html">Where to go next</a></li>
</ol>

## Reference

<ol class="lessons" start="95">
<li><a href="77-converting-number-types.html">Converting between number types</a></li>
<li><a href="79-algebraic-data-types.html">Algebraic data types</a></li>
</ol>

## Combinatorics

<ol class="lessons" start="97">
<li><a href="88-combinatorics-and-combinators.html">Combinators and combinatorics</a></li>
</ol>

## Units

<ol class="lessons" start="98">
<li><a href="91-unit-parameters.html">Unit parameters</a></li>
</ol>

## Putting it together

<ol class="lessons" start="99">
<li><a href="94-practical-functional.html">Why moxie is a practical functional language</a></li>
</ol>
