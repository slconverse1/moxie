# Variance in Moxie functions: design note

Status: the checker follows the rule below for function values (2026-12-20). A function value fits a function-typed parameter when its parameters accept the expected ones (contravariant) and its result fits the expected result (covariant); a function of another arity does not fit. An `Atom` is invariant, so `Atom[Cat]` does not fit `Atom[any Animal]`. An `any I` type written inside another type (`Atom[any Animal]`, a function's result) is the checker's `any` type. Tests: `tests/run_fnfit.py`. The change is not committed yet. The spec says variance is not in the language (`docs/spec.md`, "Not in the language"); the rules above are how the checker treats the function and `Atom` cases that the spec's "exactly" wording covers.

## The question

When can a function value be passed where a function type is expected? Take a function that expects a `Cat` and returns a `Bool`:

```moxie
fn is_named_cat(c Cat) Bool
  c.n == "Tom"
```

and a function that takes a parameter of type `(any Animal) -> Bool`:

```moxie
fn check_animal(f (any Animal) -> Bool, c any Animal) Bool
  f(c)
```

Should `check_animal(is_named_cat, ...)` compile? The answer depends on which way the types may go.

## What the checker does today

Two cases were tested with the `any Animal` interface, where a `Cat` or a `Dog` implements `Animal`:

1. **A function that accepts any `Animal` is passed where `(Cat) -> Bool` is expected.** It compiles and runs. This is safe: anything that works with any animal also works with a cat.

2. **A function that accepts only a `Cat` is passed where `(any Animal) -> Bool` is expected.** It also compiles. This is the hole. Then `check_animal(is_named_cat, Dog(bark: "woof"))` runs `is_named_cat` on a `Dog`, reads a field the dog does not have, and prints `false` with no error.

The spec says an argument fits a parameter "of the same type, exactly" (`docs/spec.md`, 10e). Case 2 does not follow that rule, so the check for function-typed arguments is looser than the spec. This is a bug in the checker, not a design choice.

## What the rule should be

For a function type `(P1) -> R1` to be given where `(P2) -> R2` is expected:

- **Each parameter goes the other way.** `P2` must fit into `P1`. A function may accept more than the caller promises, never less. Case 1 is allowed, case 2 is not.
- **The result goes the same way.** `R1` must fit into `R2`. A function may return something narrower than the caller allows, never wider.

In Moxie this needs no subtype relation between user types. The only "wider" type is `any I`, and a concrete type fits into it. So the check is: for each parameter, the expected parameter type must fit the given function's parameter type. Equal types always pass.

## The same idea in Java

Java has the same rule for generic function types, written with `? super`:

```java
Predicate<Animal> checkAnimal = a -> a.name().equals("Tom");
Predicate<? super Cat> p = checkAnimal;   // allowed: accepts every Cat
Predicate<Animal> worse = catOnly;         // rejected: catOnly would get a Dog
```

Java's `? super Cat` is the rule for parameters: the type that goes in must be at least as wide as `Cat`. Moxie's version of this rule is the check for function-typed arguments above, with `any I` playing the part of the wide type.

## Proposal

1. **Fix the hole.** Function-typed arguments must follow the rule above for parameters. The spec's "exactly" wording is correct for ordinary types and should say what it means for function types. Case 2 should be a compile error that names the parameter.
2. **Check the result (producer) side** the same way, with a test where a function returns a wider type than the caller expects. (Done: `tests/run_fnfit.py`.)
3. **Add tests** for both directions, and for a function stored in a tuple field, which the spec puts under concrete annotations (10e).
4. **Do not add variance annotations** (`in`, `out`) to the language. The check is applied at the argument, so a user never writes it.

## Open questions

- Should the parameter rule also apply to function values stored in tuples and collections, where the spec currently allows only plain functions in some positions?
- Is there any other place where a concrete type fits a wider one (for example, a refined type inside an `any`)? The check should be written once, for all of them.

## Related checker gap

A lambda with the wrong number of parameters is accepted when it is passed to a function-typed parameter, and then aborts at run time with "missing argument". This is reproducible with a bound lambda (`lam = fn(b Int, j Int) Int`) passed to `fn apply1(f (Int) -> Int, b Int)`. A named function with the wrong arity is caught at compile time, so the gap is in the check for lambda arguments. It is the same kind of check as the hole above, and both should be fixed together.

## Channels

A producer hands values out and a consumer takes values in. A `ChanR` is a producer, so it is covariant. A `ChanW` is a consumer, so it is contravariant. The text below uses those words.

`Chan[T][n]()` gives a receiving end `ChanR[T]` and a sending end `ChanW[T]`. The receiving end is covariant: a `ChanR` of `Cat`s fits where a `ChanR` of any `Animal`s is expected, because each value read is an `Animal`. The sending end is contravariant: a `ChanW` of any `Animal`s fits where a `ChanW` of `Cat`s is expected, because only `Cat`s are sent, but a `ChanW` of `Cat`s does not fit where a `ChanW` of any `Animal`s is expected, because a `Dog` could be sent into it. The checker follows these rules in `tys.py` (`CONTRAVARIANT_HEADS`, `match`, `compatible`). A repeated type parameter takes the `any` type when the other type fits it, so `write(ChanW[any Animal], Cat)` checks. Tests: `tests/run_fnfit.py`.
