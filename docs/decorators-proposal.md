# Proposal: decorators

Status: **implemented for top-level functions, generic functions, decorator factories, methods of `impl` blocks, methods of generic `impl` blocks, and methods with their own type parameters (2026-12-20)**, with tests in `tests/run_decorators.py`, `tests/run_generic_decorators.py`, and `tests/run_decorator_pkgs.py`. Generic functions and generic methods are decorated per call (see below). The design decisions were agreed in conversation on 2026-12-17, 2026-12-19 and 2026-12-20.

## 1. The idea

A decorator is a function that takes a function and returns one of the same shape, so a caller doesn't change. It adds behaviour around a declared function, such as logging, retry, or timing:

```
decorate log_calls
fn ping() String
  "pong"
```

A decorator is written with the keyword `decorate` on the line above `fn`. The keyword is spelled `decorate` because `wrap` is already a name in the spec (`Err(wrap(e))`, and `Overflow.Wrap`).

## 2. Decisions

- **Scope.** `decorate` applies to named functions only: top-level `fn` declarations and concrete `impl` functions (methods of an `impl` for a type with no type parameters). Lambdas and anonymous `fn`s are not decorated. Generic `impl` members are out of scope for v1.
- **Self-call.** The compiler treats a decorated `fn` as an implicit `forward fn`, declared early, so a self-call resolves to the wrapped binding. This reuses the existing `forward` mechanism, which checks that the signature matches the definition.
- **Stacking.** The first decorator listed is the outermost: in `decorate w1, w2` it runs first on entry and last on exit.
- **Keyword.** `decorate` is a **soft keyword**. It is special only on a line of its own before `fn`, and it stays a legal name everywhere else.
- **Recursion (decided 2026-12-20).** A self-call goes through the wrapper. The wrapped binding is in scope inside the body, so a recursive call is decorated too: `log_calls` logs every level of recursion.
- **Pure functions (decided 2026-12-20).** A decorator whose only extra effect is `trace` keeps a pure function pure, so pure callers still compile. This is the rule in section 5a, and it applies to the decorator's own declared effects, not only to its use.
- **Effects.** Effects are `fn` modifiers in Moxie (`prints`, `parks`, `impure`, and the rest of the list in the spec), not a `with` clause. A decorator that adds an effect changes the modifiers of the function it returns, and the checker enforces them the same way it does for any function.
- **Variadic arguments.** Moxie's pack syntax is a `Ps*` type parameter and a `rest Ps*` parameter, as in forwarding parameters. The proposal's `..Args` is `Args*`, and its `..args` is a `args Args*` parameter, passed on as `f(args)`.

## 3. Declaration and use

```
fn log_calls[Ps*, R](f (Ps*) -> R) (Ps*) -> R
  fn(args Ps*) R
    print("Entering function")
    result = f(args)
    print("Exiting function")
    result

fn retry[Ps*, R, E](attempts Int) ((Ps*) -> Result[R, E]) -> (Ps*) -> Result[R, E]
  fn(f (Ps*) -> Result[R, E]) (Ps*) -> Result[R, E]
    fn(args Ps*) Result[R, E]
      match f(args)
        Ok(v)
          Ok(v)
        Err(e)
          if attempts > 1
            retry(attempts - 1)(f)(args)
          else
            Err(e)

decorate retry(3), log_calls
fn transfer(from_id Int, to_id Int, amount Int) Result[Unit, Error]
  db_transfer(from_id, to_id, amount)
```

The examples are illustrative. The syntax for a decorator's own signature, and whether `fn(args Ps*) R` is a valid anonymous `fn` with a pack parameter, is for the implementation to confirm.

Since Moxie is uncurried, a parameterized decorator such as `retry(3)` is a call that returns a decorator. A decorator with no arguments, such as `log_calls`, is passed as a function value.

## 4. Desugaring

```
decorate w1, w2
fn foo(x Int) String
  body
```

becomes

```
foo = w1(w2(fn(x Int) String
  body
))
```

- `w1` is the outermost decorator, so it runs first on entry and last on exit. This matches the order of Python's `@w1` above `@w2`.
- The result is one binding, `foo`. No undecorated name exists in the module's scope, so a caller in the same module can't reach the undecorated function.
- A decorator line can only sit before `fn`. It is an error before a `tuple`, `enum`, `interface`, or `impl`.
- The `foo = ...` form is a description of the value, not the checker's view. For effect checking, the checker treats `foo` as a named function whose body is the original `fn`, with the decorators' effects added (section 5). So the desugaring must not lose that link: lowering it to a plain value binding would reopen the effect gap.

**Self-calls (decided 2026-12-19).** The desugaring above makes `foo` refer to the wrapped result, while the body refers to `foo` as a self-call. The implementation binds `foo` before the body is compiled, so that a self-call resolves to the wrapped binding, by treating a decorated `fn` as implicitly forward-declared. This matches how `forward` works in the spec and reuses the existing forward-declaration check. Lowering the body into a separate function taking the wrapped name was considered and not chosen, because it needs a closure over the binding.

## 5. Interaction with modifiers and visibility

- **Order.** `decorate` is a line of its own, above the `fn` and its modifiers. The modifiers keep their fixed order (visibility, then `override` and `static`, then behaviour), and they apply to the final binding `foo`.
- **Visibility.** `internal foo` and `export foo` apply to the decorated name, not to the inner function. A decorator cannot change a function's visibility.
- **Effects.** The modifiers of a decorator's result must be a superset of the wrapped function's modifiers. A decorator may add effects, such as `prints`, but may not drop any. A decorator that drops an effect is a type error at the decorator's declaration. The type of `foo` is the outermost decorator's result type. For effect checking, `foo` costs the effects of its original body plus the effects the decorators add (see section 7, decided 2026-12-19). A call to `foo` therefore counts as a call to the body it wraps, so a `pure fn` calling a decorated pure function stays accepted, and a call to a decorated function that prints is treated as printing.
- **Forward declarations.** A `forward` declaration of a decorated function is an error. The declaration and the binding would have to agree on the wrapped type.

## 5a. Debugging decorators

A decorator that only writes a debugging message uses `trace`, which the spec exempts from effect inference (`trace(msg)` writes to the error stream and is removed in release builds). Its wrapper adds no effects, so the superset rule holds, and the wrapped function keeps its declared effects. A pure function decorated with a `trace`-only decorator stays pure, and pure callers still compile.

The exempt set is `dbg` and `trace`, the names the checker exempts from effect inference (decided 2026-12-20). The assert family (`assert`, `assert_eq`, `assert_ne`, `debug_assert`) and aborts are already allowed in a `pure fn`, so a decorator needs no special rule for them. Output (`println`), parking, resources, files, sockets and SQL are not allowed in a decorator that wraps a pure function.

A decorator that prints with `println` is a different case. It adds `prints`, so it can only decorate functions that are already allowed to print, as section 5 says.

## 6. Errors

- A decorator that is not a function, or that does not take a function of the decorated type, is a type error at the `decorate` line.
- An arity mismatch between the decorator's parameter and the function's parameters is a type error, with the decorator and the function both named.
- `decorate` before anything except `fn` is a syntax error.
- A decorator that returns a function of a different type from its input is a type error. The decorator's declared return type is checked, not inferred.

## 7. Settled and open questions

**Settled (2026-12-20):**
- Decorators apply to named functions only: top-level `fn` and concrete `impl` functions. Lambdas and anonymous `fn`s are not decorated.
- Self-calls go through the wrapper, so recursion is decorated.
- A decorator that adds only `trace` can wrap a pure function, and calls to the wrapped function from pure code stay pure.
- The first decorator listed is the outermost: `decorate w2, w1` runs `w2` first on entry and last on exit, so `w2` wraps `w1`.
- Decorator factories. Each name in a `decorate` list is a decorator or a call that returns one, such as `retry(3)`. The call runs once when the module loads. A decorator has type `(F) -> F`, where `F` is the decorated function's type. A bare factory name, such as `decorate retry`, is an error.
- Anonymous `fn`s are bound to a name before use. A decorator that returns a function type is written as a named `fn`, because an anonymous `fn` cannot return a function type.
- Concrete `impl` functions. `self` or `ref self` stays the first parameter of the wrapped method. The decorator sees the method as a function that takes the receiver first, so mutations through `ref self` pass through the wrapper. A function type can carry a `ref` parameter, so `(ref Counter) -> Unit` works, and a wrapper can pass `ref` arguments through (checked 2026-12-20).
- Known checker bug, to fix before decorators: a function returned from a pack-parameter function, such as `(Ps*) -> R`, takes one argument, so variadic wrappers reject multi-argument calls.

This supersedes the 2026-12-17 scope decision, which excluded methods, and the recursion note in section 2.

**Settled (2026-12-17):**
- Methods are out of scope for v1 (top-level `fn` only). Superseded 2026-12-20: concrete impl functions are in scope.
- A self-call binds through an implicit `forward fn`.
- The first decorator listed is the outermost.
- Effects: a decorator's modifiers must be a superset of the wrapped function's.
- Decorators apply only to named `fn` declarations. Lambdas and anonymous `fn`s are not decorated.
- Effect polymorphism is deferred to a later version. In v1, a decorator that must work on both pure and effectful functions is written once for each effect set (for example `log_calls` and `log_calls_io`).

**Settled (2026-12-19):**
- Self-calls use a forward declaration (section 4).
- Effects of a decorated name: `foo` costs the effects of its original body plus the effects the decorators add. The checker costs `foo` as the body it wraps, so the effect of a call to `foo` is known at the call site. A decorator's declaration needs no effect keyword. This replaces the open options that were under discussion (recording effects at the `decorate` site, checking the decorator's result against the body's inferred effects, or inlining the binding at each call).
- Debugging: no `debug fn` in v1. A decorator that only writes debug output uses `trace` (section 5a), which is already exempt from effect inference. A `debug fn` would add a new modifier and checker rule, so it is deferred until `trace` is shown to be insufficient.

**Open:**
- None on effects or self-calls. The decorator's own signature and whether `fn(args Ps*) R` is valid as an anonymous function with a pack parameter are for implementation to confirm (section 3).

**Deferred (future work):**
- Effect polymorphism as a modifier variable, so one decorator takes any modifier set. The superset rule can't express it, because a decorator's modifiers are fixed when it is written. This needs modifiers that can be type parameters, which Moxie doesn't have.

## 8. Keyword count

Once `decorate` is added, the soft keyword count goes from 33 to 34. The count was 32 before `by` was added, so 33 is the current count, not 32. The spec's "Soft keywords" line, `moxie/pbase.py`, and the generator's `SOFT` list in `tools/make_reference.py` all need the new entry. `tests/run_keywords.py` checks that they agree. The reference (`docs/reference.md`, `docs/ref/`) is regenerated after the keyword count is final.

## Generic functions (2026-12-20)

A generic fn (`decorate w` above `fn id[T](x T) T`) is decorated too. The raw body and the wrapper keep the type parameters. The decorated binding cannot be a value whose type mentions `T`, so it is a generic function `id~dec[T]` whose body applies the decorators to the raw body and calls the result. The wrapper calls `id~dec`, and the effect checker costs it as for a plain fn. Consequence: a decorator factory runs on each call of a generic fn, not once at load. A method of a generic `impl`, or a method with its own type parameters, is decorated inside its impl: the raw body, then a method `Type~m~dec` that applies the decorators to a lambda calling the raw body, then the wrapper. A method of an interface impl whose impl or method is generic is still refused.
