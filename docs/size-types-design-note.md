# Size types: symbolic bounds and existential sizes — design note

Status: proposed (2026-12-31). Nothing here is implemented. When it is, the Spec and the lessons on arrays and bounds change with it.

## What already exists

Most of the machinery is in place, so this note covers only the gap.

- **Refinement solver.** `where` clauses on parameters and results are proved at each call by `moxie/refine.py` (spec: Refined parameters). It handles integer linear arithmetic with `+`, `-`, constant factors, `<`, `<=`, `>`, `>=`, `==`, `~=`, `and`, `or`, `not`, and `len(x)`. It uses Fourier–Motzkin elimination with integer tightening. It is sound and incomplete, and it caps the work at 256 clauses and 1,500 rows.
- **Not-equal.** Moxie writes not-equal as `~=`. The solver turns it into two alternatives inside the same clause cap, so no separate handling is needed.
- **Facts from control flow.** `if`, `elif`, and `else` branches, early exits, and `for` ranges with linear ends all add facts.
- **Sizes and bounds.** Arrays have sizes in their types (`Array[T][n]`), and `Int[0..7]` is a literal bounded integer. Bounds checks are dropped only when proved.
- **Existentials.** GADT cases bind existential type variables (`A'`). Sizes are not existential yet.

The spec says bounds that depend on other values, such as `Int[0..<n]`, are not supported. This note lifts that restriction and adds existential sizes.

## What is new

1. **Symbolic bounds.** `Int[0..<n]`, where `n` is a size or a parameter, is an integer with `0 <= i < n`. In `fn get[T](xs Array[T][n], i Int[0..<n]) T`, a call proves the bound from the caller's facts, and `xs(i)` needs no check.
2. **Size arithmetic in types.** `Array[T][n + m]` is a valid type, so `concat` can state its result. Two sizes are equal when the solver proves their difference is zero.
3. **Existential result sizes.** A result written `Array[T][?k]` is a size the caller does not know. The caller gets a fresh `k` that equals only itself. A result `where` clause, such as `where k <= n`, gives the caller the facts it needs.

## Typing rules

- **Index parameters.** A call with `i Int[0..<n]` substitutes the arguments and proves `0 <= i` and `i < n` with the existing solver. An unproved call is a compile error, and an unknown one falls back to a run-time check, as `where` does now.
- **Indexing.** `a(i)` skips its check when `a` has size `n` and `i` has type `Int[0..<n]` with the same `n`. Otherwise the check stays.
- **Existentials.** A function with result `Array[T][?k]` binds a fresh `k` at each call. Two results from separate calls have different sizes, so `zip` of them is an error unless a fact links them.
- **Size variables.** A call binds size variables from the arguments before the solver runs.

## Example

```moxie
fn safe_zip[T, U](xs Array[T][n], ys Array[U][m]) Option[Array[(T, U)][n]]
  if n == m
    Some(zip(xs, ys))
  else
    None
```

The `if` branch adds `n == m`, so `zip` type-checks with a length of `n`. The solver already handles this fact.

## Decided

1. **Size variables are declared** in the brackets, as `[T, n]`, following the spec's generics (`Array[T][R, C]`). A size used in a type must be declared or come from a parameter's type. Nothing is inferred from argument types alone.
2. **Errors list the facts.** A refused program shows the facts in scope and the one it needed, one per line.
3. **Result `where` clauses name existential sizes by their declared name.** In `Array[Int][?k] where k <= n`, `k` is the name written after `?`. `result` still names the whole value, as the spec's `where result >= 0` does.
4. **A declared size is a value in the body.** In `fn f[T, n](xs Array[T][n])`, `n` is an `Int` inside the body, bound to `len(xs)` on entry, so `for i in 0..<n` works. Outside the body it is still a type-level name. Stage 1 already rewrites `n` as `len(xs)` in conditions, so the body rule uses the same binding.
5. **Universal sizes are the caller's choice.** A size declared in brackets is chosen by the call, from the argument's length. Sizes are not passed by hand. Generics stay rank-one, so a size-polymorphic function cannot be passed as a value of another size.

## Naming in the guide

The guide uses two terms and keeps them separate: **size-dependent types** for the types in this note (`Array[T][n]`, where the type depends on an integer size), and **path-dependent types** for Scala's idea (a type that depends on a value's path, such as `outer.Inner`). The two topics can be taught in different lessons. The rule is only that each term means one thing everywhere it appears.

## Stages

1. Symbolic `Int[0..<n]` parameters, reusing `refine.py`. Done (`bd74758b`). The body's check on `xs(i)` is not dropped yet: the interpreter always checks.
2. Size arithmetic in `Array` types. Done for run time: `Array[T][n + m]` works, and a result of the wrong size aborts. Done for compile time where the solver can tell: a result whose size the facts contradict is refused, and one it can't decide gets a warning and a run-time check. Not done: the checker does not track sizes through bindings, so a size that only a binding carries is unknown.
3. Existential result sizes `?k`. Done in part: `Array[Int][?k]` parses, a result's `where` may name `k` (the result's length), the run-time check runs, and each call's existential size is a fresh size that equals only itself. Two different calls' sizes passed for one size parameter are refused at compile time. Known sizes that differ for one size parameter are refused at compile time and aborted at run time. The caller gets the result's `where` as a fact: for `small = evens(nums)` with `where k <= n`, the solver knows `len(small) <= len(nums)`, so a parameter `where len(xs) <= 4` is proved for `short(small)` when `nums` has size 4. Not done: a `where` on a size type parameter (`fn f[m where m <= 4]`) is still checked by `check_generics.py`, which does not use these facts and warns.

Each stage gets tests in `tests/` and examples checked by `moxie fmt --check`.
