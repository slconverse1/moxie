# Multiple dispatch for moxie: a design note

Written 2026-11-29. Question: should moxie choose a function's method by the types of all its arguments, as Julia does, so that the same name can serve many combinations of types without any loss of compile-time type safety? This note says what that would take and recommends settling the open questions below before any compiler work.

Nothing here changes syntax or the Spec. The example syntax is a sketch.

## Where moxie stands

- **Single dispatch today.** An `impl` gives methods on one type, and an interface call chooses by the type of the receiver (the first argument). Other arguments do not take part.
- **Specialization.** Each generic function is compiled once per concrete use, so no type is looked up at run time, and no type is stored on an ordinary value (superpower 28).
- **Unions.** A union of types is a checked type that can hold any one of its members.
- **Closed world.** Moxie is compiled as a whole program. Everything the program can call is known at compile time.

## The idea

A function name can have several methods, each for a tuple of parameter types. A call chooses the most specific method that matches all of its arguments.

```
tuple Ball(x Float, y Float, r Float)
tuple Wall(x Float)
tuple Pad(x Float, y Float, w Float, h Float)

fn collide(a Ball, b Ball) Bool ...
fn collide(a Ball, w Wall) Bool ...
fn collide(a Ball, p Pad) Bool ...
```

A list of mixed shapes has the union type `Shape = Ball | Wall | Pad`. A call `collide(s, t)` on two `Shape` values is checked against every pair of members, so the compiler can report a missing method at the call, not at run time.

## Why the closed world matters

Julia loads methods and types while the program runs, so it has to dispatch at run time. Moxie's whole program is known before it runs, and the design forbids creating types or methods at run time. Under that rule:

- The dispatch table can be built once, from every method in the program.
- Every call either resolves at compile time (when its argument types are known) or ranges over a union whose members are all known.
- The only run-time work is a tag lookup for a union value.

## Rules

1. **Static calls.** When every argument's type is known, the method is chosen at compile time, as generic specialization already is.
2. **Union calls.** When an argument is a union, the compiler checks every combination of its members. A combination with no method is a compile error, as a non-exhaustive `when` is.
3. **Ambiguity.** If two methods match a call equally well, the program does not compile. The programmer adds a more specific method for the pair.
4. **Return types.** A union call's result type is the union of the return types of the methods it can reach. It is a checked type, not `any`.
5. **Tags.** A union value carries a small integer tag for its member type. Ordinary values, and values of a single known type, carry no tag.
6. **Scope.** Methods are declared in the program's source, and no method can be added at run time.

## What it adds

- **One operation across many types.** A simulation, a serializer, or a numeric library can define one name and let the new types join in by adding methods, without touching existing code.
- **Cross-type operations.** `Vector * Matrix`, `Money * Rate`, and `collide(ball, wall)` have a natural place, without wrapper functions that inspect both values.
- **A better fit with interfaces.** Interfaces stay as they are for single-receiver use. Multiple dispatch covers the cases where more than one argument decides.

## Safety

- Every call resolves to exactly one method, or the program does not compile.
- The only run-time step, the tag lookup, cannot fail if the compile-time checks passed.
- What the compiler still does not prove: that a method's body computes the right result. That is already true of ordinary functions.

## Costs

- **Tags** on union values take space. A union's size is the largest member plus the tag, so a union of large types is large. This is the main cost to measure.
- **Dispatch table size.** Each generic name with many methods adds table entries. Specialization already copies code per use, so the table is the smaller cost.
- **Compile time.** Ambiguity and union checks add work to each call site. The cost is bounded by the number of union members combined.

## Open questions

1. **Declaration order.** Moxie requires names to be declared before use, and the one-pass compiler depends on it. Multiple methods for one name could be declared together, or collected in a first pass that sees every method before any call is checked. The first is simpler and matches the existing rule.
2. **Interaction with `any I`.** `any` values are dynamically typed through an interface. It is unclear whether multiple dispatch should replace `any` for cross-type work, or sit beside it. Beside is the safer choice.
3. **Which arguments dispatch.** Every argument, or only those marked in the signature? Marking would make the dispatch visible to a reader.
4. **Specificity.** The exact rule for "more specific" (a `Ball` method beats an `any` one, a tuple of two types beats one of a single type) needs a precise definition before ambiguity can be reported.
5. **Syntax.** Overloading one name by parameter types may conflict with other uses of names. It needs a check against the current grammar (`grammar.ebnf`).
6. **Error messages.** A missing or ambiguous method has to name the call, the argument types, and the candidate methods. This is the part users will see most.

## Recommendation

Do not build it yet. Settle questions 1, 3 and 4 in a short follow-up, since they decide what a method declaration looks like and how the compiler checks it. Then measure the tag size cost on a sample program with unions of the sizes moxie programs use. If both are acceptable, write it as a proposal in the same form as `RELAX.md`, with the status of each change marked.
