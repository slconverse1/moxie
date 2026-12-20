# Forwarding parameters: proposal

Status: **implemented.** Every design point is settled and built; the spec describes the forms in use. The forms below use the postfix `*` that replaced `...` in 1.0.61.

## 1. Summary

A function can take a **pack** of further arguments. Each argument keeps its own type, and the function can forward the pack to a function it receives. The Atom update functions (`swap`, `swap_vals`, `try_swap`, `try_swap_vals`) already accept extra arguments through a builtin variadic signature. This proposal makes the same mechanism available to user code, so those builtins can become ordinary declarations, and the Atom behaviour is one case of a general rule.

## 2. Motivation

Today a wrapper that forwards extra arguments must name them, spread them at each call, and fix their types in the signature:

```moxie
fn swap_args[T, A](a Atom[T], f (T, A) -> T, args A) T
  swap(a, f(_, args*))
```

This works only for one extra type `A`, and it repeats the spread. Clojure's `apply` and `swap!` take any number of arguments and pass them on. The goal is the same in moxie, with every extra argument still checked against its own parameter.

## 3. Syntax

### 3.1 Pack type parameter

```
TypeParam   ::= Name | Name*            ; Name declares a pack
FnType      ::= ( TypeList ) -> Type      ; TypeList may contain Name*
Param       ::= name Type | name Name*  ; name Name* is the pack parameter
```

- `Ps*` in a type-parameter list declares a pack of types.
- `(Ps*) -> R` in a function type stands for the types of the pack, in order.
- `rest Ps*` in a parameter list is the pack parameter. `rest` is an ordinary name chosen by the author.

### 3.2 Forwarding

A pack parameter passed as the last argument of a call forwards its values, in order, after the arguments written before it:

```moxie
fn apply[R, Ps*](f (Ps*) -> R, rest Ps*) R
  f(rest)
```

### 3.3 Restrictions

- **Position.** A pack parameter is the last parameter of its function. Fixed parameters before it have no defaults.
- **One pack per function.** A function declares at most one pack in this version. Lifting this later would need a way to say which pack a call forwards; that is future work, not part of this proposal.
- **Forwarding position.** A pack parameter may appear only as the last argument of a call.
- **Spreading a collection.** A pack may be filled from a list, an array, or a `List(...)` literal only when every position of the pack has the collection's element type. A collection of mixed types is never a source; mixed packs take written arguments or a tuple.
  - **Array of known size:** the count is in its type, so it is checked at compile time.
  - **List or `List(...)` literal:** a literal written in the call has its count in the source, so it is checked at compile time. A `List` held in a name has no count in its type, so its count is checked when the call runs, as `sum3(zs*)` is today.
- **Forwarding target.** The callee's type must take exactly the rest of the pack. A mismatch is a compile error.
- **Once per path.** A pack parameter is forwarded at most once on any path through the body.
- **No other use.** A pack parameter can't be indexed, named, or used as a whole tuple value in this version. It exists to be forwarded.
- **No named passing.** A pack is passed positionally. A caller who wants a named bundle passes a tuple to an ordinary parameter, which is then spread by its own forwarding call.
- **Lambdas.** A lambda `(params) -> body` can't declare a pack in this version. An anonymous `fn` can. (Accepted.)
- **Binding from an argument (added 2026-12-20).** A pack named only in a function-typed parameter, with no `rest` parameter, is bound by that argument's parameter types. The function returns or uses the pack through its own types.
- **Nested packs (added 2026-12-20).** An anonymous `fn` may take a pack parameter. In a copy of a pack function, its pack becomes one parameter per type, and forwarding it as the last argument of a call passes them in order.

## 4. Typing

1. **Binding.** For a call, a pack `Ps` is bound to the sequence of types of the arguments that fill the pack position. The binding is fixed by the call; it is not a single type.
2. **Checking.** Each argument is checked against its own type in the bound pack. A call with the wrong number or types of arguments is an error.
3. **Expansion.** The checker expands the signature for each call's argument count, so each count is checked as a fixed-arity call, as the builtin variadic is now.
4. **Zero arguments.** An empty pack is legal. Forwarding an empty pack passes no extra arguments.
5. **Mixed types.** Each argument has its own type. A pack is never forced to one element type, so mixed types need no tuple.
6. **Generic result.** The return type may mention the pack, for example `R` in `apply`, and is substituted from the bindings like any type parameter.

## 5. Semantics

- A pack parameter's value is the sequence of the trailing arguments, in call order.
- Forwarding `f(a, rest)` calls `f` with `a`, followed by each value of `rest`.
- Arguments are evaluated once, left to right, before the call, as for any call.
- Purity: the effect rules apply to a forwarding call. If the callee is the function passed to an Atom update, it must be pure, as it is now.

## 6. Examples

Each example's output is the intended output once the feature exists.

### Apply

```moxie
fn mul3(x Int, a Int, b Int) Int
  x * a + b

fn apply[R, Ps*](f (Ps*) -> R, rest Ps*) R
  f(rest)

println(apply(mul3, 2, 1, 3))
println(apply(mul3, 4, 5, 6))
```
Output: `5` and `26`.

### Mixed types

```moxie
fn tag(x Int, label String, k Int) Int
  x + k * label.len()

println(apply(tag, 3, "abc", 2))
```
Output: `9`. `Ps` is `(Int, String, Int)`.

### Logging wrapper

```moxie
fn logged[R, Ps*](name String, f (Ps*) -> R, rest Ps*) R
  println("calling $name")
  f(rest)

println(logged("mul3", mul3, 2, 1, 3))
```
Output: `calling mul3`, then `5`.

### Atom update

```moxie
fn swap[T, Ps*](a Atom[T], f (T, Ps*) -> T, rest Ps*) T
  new = f(@a, rest)
  ...                  // validate and store, as the builtin does now
  new
```

`swap(counter, mul3, 2, 1)` is then an ordinary call. The old value is passed first, and `rest` supplies `2, 1`.

### Errors

```moxie
println(apply(mul3, 2, 1))
```
Error: `apply` binds `Ps` to `(Int, Int)`, but `mul3` takes `(Int, Int, Int)`: argument 3 of `mul3` is missing.

## 7. Interaction with the existing variadic

The current variadic parameter `numbers Int*` is unchanged. It has one element type, and it is a size parameter with GC off or a `List[Int]` with GC on. The pack form is separate and is the only form with mixed types.

- A variadic with one element type is the case where every element of a pack is the same type.
- With GC on, a pack is a compile-time tuple, not a `List`, because a `List` cannot hold mixed types. Packs are expanded per count in both GC modes.

## 8. Decisions

| Question | Proposed answer | Status |
|---|---|---|
| Two packs in one function | Not allowed in this version | Settled here; reopen later if needed |
| Defaults after a pack | Not allowed; the pack is last | Settled here |
| Keyword for the pack | `rest Ps*`, with `rest` an ordinary name | Agreed |
| Forwarding rule | Last argument only, exact rest of pack, once per path | Agreed |
| Lambdas with a pack | Not in this version; anonymous `fn` allowed | Accepted |
| Spreading a collection into a pack | Allowed only when every pack position has the collection's element type. Count checked at compile time for an `Array` of known size and a `List(...)` literal, and at run time for a `List` held in a name. | Accepted |
| Error wording | Name the position, for example "argument 3 of `mul3`" | Settled here |
| Recursion limit | Stop after 64 expansions, and report the chain | Accepted |

## 8a. Details, second pass

### 8a.1 Interactions

- **Method calls.** `x.f(...)` passes the receiver as the first argument, as now. A pack parameter takes the arguments after the receiver.
- **Pipelines.** A pack parameter is not a pipeline slot, as the variadic is not. A piped value fills the first non-pack parameter, and the pack takes the arguments written after it.
- **Named arguments.** Fixed parameters may be named before the pack. A name after the pack's position is an error. Pack arguments are positional (section 3.3).
- **`ref`, `lazy`, `using`, `block`.** A pack parameter can't be `ref`, `lazy`, or `using`, as a variadic can't. It can't also be `block`, because both must be last.
- **Defaults.** A fixed parameter with a default may not come before a pack, as stated in section 3.3. Without that rule, a call could not tell whether an argument fills the defaulted parameter or the pack.
- **Multiple dispatch and overloads.** A clause with a pack is tried after clauses with a fixed count that match the call. Among pack clauses, the one with the fewest fixed parameters that matches is used.

### 8a.2 Inference

Arguments are typed in two passes, as `sig_args` does now: non-lambda arguments first, which bind `R`, `Ps`, and any other type parameters, then lambdas and named functions, which take their parameter types from the bindings. A function passed as `f` with a type that mentions `Ps` is checked against the bound pack, so `apply(mul3, 2, 1, 3)` binds `Ps` from `2, 1, 3` before `mul3` is checked.

### 8a.3 Effects

- A forwarding call has the effects of its callee. The effects of a pack function are the union of the effects of the function it forwards to.
- Where a function is passed to an Atom update, it must be pure, as now.
- A pack function's effects are inferred from its body like any function; they are not declared.

### 8a.4 Overloads of builtins

The builtins that take extra arguments (`swap`, `swap_vals`, `try_swap`, `try_swap_vals`) become declarations once section 9 is done. Other builtins keep their current signatures. No existing name changes meaning.

### 8a.5 Runtime representation

- A pack is a tuple of its argument values in both GC modes. It is not a `List` under GC on, because a `List` can't hold mixed types.
- Spreading a `List` held in a name builds the tuple after the run-time count check. The check is the same one `sum3(zs*)` uses today.
- Forwarding splices the tuple's values into the call. No extra allocation is needed when the pack is forwarded as is.

### 8a.6 Error messages

- Wrong type: `argument 2 of 'mul3': expected Int, got String`.
- Wrong count at compile time: `'apply' binds 2 pack arguments, but 'mul3' takes 3`.
- Wrong count at run time: `pack from 'zs*' has 2 items, but 'mul3' takes 3`.
- Forwarding error: `pack 'rest' may be forwarded only as the last argument of a call`.

Messages name positions, not internal names such as `A~0`.

### 8a.7 Recursion limit

A recursive function whose pack grows on each call is expanded at most 64 times, then the compiler reports the chain.

### 8a.8 Migration of the Atom builtins

- `swap`, `swap_vals`, `try_swap`, and `try_swap_vals` become declarations that call the store step.
- The store step is a builtin, `__store(a, new)`, which checks the validator and fires watchers. Its name begins with `__`, which is reserved for the language itself.
- `reset`, `reset_vals`, `compare_and_set`, `set_validator`, `unset_validator`, and `get_validator` stay builtins, since they take fixed arguments.
- No observable behaviour changes: return values, validator errors, and watcher order stay the same. The tests in section 10 check this.

### 8a.9 Differences from Clojure's `apply` and `swap!`

- **Seqs.** Clojure spreads any seq at run time. Moxie spreads only a `List`, an `Array`, or a literal, as in section 4 and section 3.3.
- **Mixed types.** Clojure has no types. Moxie checks each pack position, so mixed packs are checked and a list can fill only a homogeneous pack.
- **Errors.** Clojure reports a wrong count at call time as an arity exception. Moxie reports it at compile time where the count is known, and at run time otherwise.
- **Retries.** Clojure's `swap!` may run its function more than once on conflict. Moxie has no retries, and its function must be pure.
- **Named bundles.** Clojure has no named pack arguments. Moxie does not add them.

## 9. Implementation plan

1. **Parser.** Accept `Name*` in type-parameter lists, `name Name*` as the pack parameter, and `(Name*) -> R` in function types.
2. **Checker.** Bind the pack to argument types per call. Expand the signature per count. Check forwarding positions and the once-per-path rule. Report errors by position.
3. **Runtime.** Collect the trailing arguments into the pack value. Splice it when it is forwarded.
4. **Builtins.** Replace `swap`, `swap_vals`, `try_swap`, and `try_swap_vals` with declarations. Keep the store and validation steps as a builtin.
5. **Spec and lessons.** Move the *(sketch)* bullet to a full section, and add a lesson with the examples in section 6.

## 10. Tests

- Zero, one, and several extras.
- Mixed argument types, and a wrong type in one position.
- A wrong argument count, with the error naming the position.
- Forwarding to a function whose type does not take the rest of the pack: an error.
- A pack forwarded twice on one path: an error; forwarded once in each branch of an `if`: accepted.
- A pack parameter used other than as a forwarded last argument: an error.
- A pack with a default before it, and a default after it: the second is an error.
- Purity: a forwarding call to an impure function passed to `swap`: an error.
- Recursion with a growing pack: the expansion limit is reported.
- The same behaviour with GC on and GC off.
- `swap` and its three siblings give the same results before and after the move to declarations.
