---
layout: default
learn: true
title: "Two-stage application development · Moxie Mixer’s Guide"
---
# 92. Two-stage application development

In the Spec: [Principles](../spec.html#s0), [Memory model: the `strings` and `temps` stacks, resets, and the heap](../spec.html#s3), [Packages, modules, imports, exports, linking](../spec.html#s5), [Pipelines and streams](../spec.html#s14)
{: .specref}

A moxie program goes through two stages. In the first, you run it on the reference interpreter, with no compile step, and change it until it does what you want. In the second, you compile the finished program once, test the compiled program, and ship it.

The interpreter is built and this guide runs on it. The compiler is not written yet. Where this lesson describes the compiler, it describes the plan.

## Stage one: no compile

While you are working out what a program should do, every change is a run. [The interpreter for prototyping](95-the-interpreter-for-prototyping.html) covers that loop, and its errors come before the run, so a mismatched type is reported before the program starts.

## Stage two: compile once

The compiler is planned to produce WebAssembly (Wasm). Two reasons:

- **Build speed.** Wasm is a stack machine. The compiler does not have to allocate registers or pick machine instructions for a particular CPU, so it does the front-end work (parsing, checking) and emits portable code. The Wasm runtime turns that code into machine code when the program loads.
- **Portability.** One `.wasm` file is planned to run in browsers, in Wasmtime and Wasmer, and on edge runtimes, with no per-platform build.

The cost is execution speed. A Wasm program runs slower than the same program compiled to native code. The attached article puts it at about 10% to 30% slower than LLVM-compiled native code, even when the Wasm is translated ahead of time. The compiler also cannot tune code for one CPU, since the target is the same everywhere. We accept that for a faster build and a single portable file.

## Why the build stays fast

The language leaves out the features that slow compilers down:

- **No macros.** The spec leaves them out on purpose, so there is no expansion pass before parsing. See [the Spec](../spec.html#s0).
- **Cyclic imports are an error.** A package is compiled where it is imported, and a cycle stops the build. See [the Spec](../spec.html#s5).
- **Unused imports are an error, and their packages are skipped.** An import nothing uses stops the build, and the compiler does not check, compile or load that package. See [the Spec](../spec.html#s5).

Build caching and separate compilation of packages are not in the spec yet, so they are not part of this plan.

## Execution after the compile

The interpreter and the compiler must give the same results. The compiler is free to do the following, and the spec already says what each one may not change.

**Pipelines fuse.** Horizontal stages (`map`, `filter`, `take`, `flat_map`, `scan`) are lazy, and one element travels the whole chain at a time, with no buffer between stages. The compiler can turn a pipeline into one loop. This is the plan, not yet built. The interpreter already gives the same results:

```moxie
tuple Coord
  x Int
  y Int

for c in 0.. |> map((i) -> Coord(i, i * 2)) |> take(5)
  println(c.x)
```
**Output:**

```
0
1
2
3
4
```

A `take` before any filter fixes the number of iterations, so the fused loop needs no counter. A filter before `take` needs a counter and an exit. See [the Spec](../spec.html#s14) for the rules.

**Collections update in place.** With GC off, an update writes into the collection when the old value is dead, and copies when another name still holds it. A parameter marked `move` gives its body ownership, so the body can write to it in place. [Moving collections](16b-moving-collections.html) covers the rules and the cases that copy.

**Collections are persistent with GC on.** An update shares structure with the old version, so most updates cost little, and the program's results do not depend on which choice the compiler makes. See [the Spec](../spec.html#s3).

## What is built and what is planned

| Part | Status |
| --- | --- |
| Interpreter, checker, and the rules in this guide | Built |
| In-place updates and `move` parameters with GC off | Built |
| Compile to Wasm | Planned |
| Fused pipelines in the compiler | Planned |
| Specialized copies of generic functions in the compiler | Planned |

---

[← The interpreter for prototyping](95-the-interpreter-for-prototyping.html) · [Contents](./) · [Moxie for imperative programmers →](58-for-imperative-programmers.html)
