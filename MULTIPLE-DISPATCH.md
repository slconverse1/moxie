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

## Decisions proposed (2026-11-29, for approval)

These settle questions 1, 3 and 4 below. Nothing changes until approved.

1. **Declaration order (A).** The methods for one name are declared in source, and every method must be declared above the first call that could use it, as ordinary functions already are. A `forward fn` signature may declare a method early, as for mutual recursion. The one-pass compiler keeps its rule, and no method can be added later.
2. **Which arguments dispatch (A).** Every typed parameter takes part, and nothing is marked at the call site. The signature names every type that decides the method, so a reader sees the dispatch where the method is declared.
3. **Specificity (A).** Method A is more specific than method B when, in every argument position, A's parameter type is the same as, or narrower than, B's. The order of narrowness is: a single type; a union member against its union; a type against an interface it implements; a type against `any I`. A call with one method that is most specific in every position uses it. A call with no such method is ambiguous, and the program does not compile.

## Measurement: the tag costs a word on small payloads

The spec gives a union a tag: "a union is a tag plus the largest member" (Spec section 3). So a dispatch tag is the union's existing tag, not an extra field. The cost is the tag byte plus the padding it causes, and `moxie/layout.py` now sizes unions by that rule (added 2026-11-29), so these figures come from the compiler's layout code.

| Union | Members (size) | Union size | Largest member | Overhead |
|---|---|---|---|---|
| `Shape = Ball \| Wall \| Pad` (Float fields) | 12, 4, 16 | 20 | 16 | +4 (25%) |
| `Points = Pt \| Dot` (Double fields) | 16, 8 | 24 | 16 | +8 (50%) |
| `Small = Int8 \| Int64` | 1, 8 | 16 | 8 | +8 (100%) |
| `Mix = Int \| Double` | 8, 8 | 16 | 8 | +8 (100%) |
| `Flags = Bool \| Int8` | 1, 1 | 2 | 1 | +1 (100%) |

The overhead is set by alignment: the tag takes one byte, and the payload then starts at the members' alignment. For members of 8 bytes or more, the tag costs a whole word, so a union of small values roughly doubles. The earlier estimate of "a few bytes" held only for the `Float` shapes.

Of the lesson code blocks that declare unions, only one parses as a complete program, so the lessons don't yet give a real-program sample. The one union there with a plain `String` member has no fixed size, since a plain `String` has none (only `String[n]` does), so the layout is unknown and the pools refuse it, as they do today.

Conclusion for the design: the tag is acceptable for unions of larger values, and expensive for small ones. Options, to decide before proposal approval:
- Accept the cost and document it for small unions.
- Place the tag inside the largest member's padding where the layout allows it. This is a layout optimization, not a change to dispatch.
- Keep dispatch on small scalars static (types known at compile time) and reserve tags for unions that already carry payloads.

## Proposal (status key as in RELAX.md; approved 2026-11-29)

- **A. Multiple dispatch on closed unions and types.** Method declarations for one name, dispatched on every typed parameter, with the specificity rule above, and compile-time errors for a missing or ambiguous method. No syntax beyond overloading a name by parameter types; the grammar change is to be checked against `grammar.ebnf`.
- **B. An `any I` parameter takes part in dispatch (A).** The spec already fixes the set of types behind an `any I` at link time (Spec, interface values), so an `any I` parameter is the union of the types in the program that implement `I`. A method with `any I` in a position is a method for each of those types, and the compiler checks every combination that a call can reach. Specificity works as in rule 3: a method for a concrete type beats one for `any I`, and two `any I` methods for the same pair are ambiguous. Nothing new is needed at run time beyond the tag the `any` value already carries.
- **C. Keep: no run-time creation of types or methods.** This is what makes the dispatch table complete at compile time.

## Open questions

2. **Interaction with `any I`: settled as proposal B.** One benefit: a `Self`-parameter member such as `==` or `combine(other Self)` cannot be called through `any` today. As a dispatched method on the pair of types, it can be checked for every pair, and a missing pair is a compile error rather than an abort.
5. **Syntax: checked against `docs/grammar.ebnf` (2026-11-29).** No new productions are needed. `fndecl` already accepts several declarations with one name, typed parameters, operator names, and `forward`, in the top level and in an `impl`. What changes is the checker's rules, not the grammar:
   - **Pattern parameters.** `param` also accepts a literal (`fn f(0)`), which is a value match, not a type. A dispatch group must either reject literal and untyped parameters, or the group must be declared as multi-definition. The two forms may not mix under one name.
   - **Adjacency.** Multi-definition clauses must be adjacent and share one signature. Dispatch methods need neither, so the checker must tell the two apart by their parameter types.
   - **Guards.** An `if` guard on a method is a run-time condition, so a guarded method does not count toward coverage, as with clauses today.
   - **Receivers.** The receiver form `fn (ref ident) name` takes one name and no type. A method that dispatches on its receiver type and on other arguments needs the receiver's type from the `impl`, or it must be written with an ordinary typed first parameter.
6. **Error messages: settled below** (see "Error messages").

## Error messages (decided 2026-11-29, for approval)

Every dispatch error is a compile error. Each one follows the form of the existing messages in the Spec (`\`==\` on an \`any Voice\` needs the interface to embed \`Equatable\``): one line that says what is wrong, then the facts, then the fix. Each one names the call, the static type of every argument, and the candidate methods with their locations.

1. **No method.** A call's argument types have no method:

```
error: no method of `collide` takes (Ball, Pad)
  at line 20, `collide(b, p)`: b is Ball, p is Pad
  methods of `collide`:
    collide(Ball, Ball)   line 3
    collide(Ball, Wall)   line 4
  add `fn collide(a Ball, p Pad) Bool`, or pass a different type
```

2. **A union argument reaches a missing combination.** The message names the first missing combination and where the union came from:

```
error: `collide(s, t)` at line 22 can reach (Pad, Pad), which has no method
  s is Shape (Ball, Wall, Pad), t is Shape (Ball, Wall, Pad)
  2 of 9 combinations are covered by no method; the first is (Pad, Pad)
  add `fn collide(a Pad, b Pad) Bool`, or narrow s or t with `when` first
```

3. **Ambiguous.** Two methods fit a call equally well:

```
error: `collide(b, x)` at line 30 is ambiguous for (Ball, any Shape)
  both fit equally well:
    collide(Ball, any Shape)   line 8
    collide(any Shape, Ball)   line 9
  add `fn collide(a Ball, b Ball) Bool` to settle it, or narrow one of them
```

4. **A literal or untyped parameter in a dispatch group.** The group is multi-definition or dispatch, not both:

```
error: `f` mixes a value match (line 12, `f(0)`) with a typed method (line 13, `f(n Int)`)
  a name with a literal or untyped parameter is a multi-definition function
  write the typed methods under another name, or give line 12 a type
```

5. **A guard leaves a call uncovered.** A guarded method does not count toward coverage (as with clauses today):

```
error: `collide(b, p)` at line 40 has no method that is not guarded
  line 14 covers (Ball, Pad) only when `if r > 0` holds
  add an unguarded `fn collide(a Ball, p Pad) Bool`
```

The rules that go with the messages: a message never says "type mismatch" without naming the argument and its type; the candidate list is sorted by line; the fix line is a concrete declaration that would compile.

## Tag cost: decided (2026-11-29, for approval)

Accept the tag cost as the union layout the spec already gives (a tag byte, then the largest member, aligned). Reasons:

- Dispatch needs no extra tag: the union's tag is the dispatch key, so the cost is the layout cost already in the spec.
- A layout that puts the tag inside a member's padding would change the size of every union, and so every pool budget that counts them. That is a separate proposal, with its own test of the pool numbers, not part of multiple dispatch.
- Small unions double in size (the table above). Programs that use many of them see it in their pool budget, so `moxie pools` shows the figure, and the Spec notes it.

Deferred: the padding optimization, to be proposed separately if the pool budgets show it matters.

## Recommendation

Approved 2026-11-29: proposals A, B and C, with the decisions above (declaration order, argument dispatch, specificity, the error messages, and the tag cost). Nothing is built yet, and the spec describes only what moxie does now, so no spec text changes until the checker does what the spec would say.

Implementation, in stages, each with its own tests:

1. **Static dispatch on concrete types.** Several `fn` declarations with one name and typed parameters; the checker selects by the static types of all arguments; ambiguity and no-method errors with the messages above. Multi-definition groups keep their rules, and the checker tells the two forms apart as question 5 describes.
2. **Unions.** Calls with union arguments check every reachable combination, and the no-method error for a union reports the first missing combination.
3. **`any I` parameters (proposal B).** An `any I` position stands for the implementing types, and the call dispatches on the tag the value already carries.
4. **The spec.** Once stages 1 to 3 pass, the spec section is written from what the checker does, and the reference, the Mixer's Guide and the intros are updated to match.

The compiler and interpreter both need stages 1 to 3, and the tests go in `tests/`, following `run_unionuse.py`.

## Status (2026-11-30)

Stages 1 to 3 are in the checker, with tests in `tests/run_overloads.py`. Stage 4 is written: spec section 9e (`docs/spec.md` and `docs/gc/spec.md`, with the Generics line that said overloading was not in the language corrected), the Mixer's Guide lesson 78 (`lessons/78-multiple-dispatch.md`), and superpower 19 in both intros. The reference needs no change: no keyword or prelude function was added.

`forward fn` declarations for overloads work: a `forward` line declares a method early, must match a definition's parameter and result types, and lets a function body call it before the definition. Top-level code still needs the method declared above it. Tests are in `tests/run_overloads.py`.
