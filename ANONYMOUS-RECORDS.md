# Anonymous tuples, inferred tuple conversion, and shapes

Written 2026-11-30. Question: should moxie infer a declared type from field names, as F# does for records, and should it support F#-style anonymous records and a structural interface? This note records the decisions reached in discussion and marks what is still open. Nothing here changes the compiler yet.

## Where things stand

- **Anonymous tuples are structural.** `(name: "Alice", age: 30)` has the type `(name String, age Int)`, and two anonymous types with the same names and types are the same type (spec, open tuple types).
- **Declared tuples are nominal.** `tuple Address(...)` is its own type. Two declared tuples never convert to each other.
- **An anonymous tuple converts to a matching declared tuple and back**, positional to named by order (spec, declared tuples). The spec does not say whether that conversion is implicit.
- **Open patterns** match by field names: `when t` / `(name: n, ...) -> ...` looks only at the fields named.
- **Interfaces** are nominal: `interface`, `impl I for T`, and `any I` values.

## Decisions

### 1. Inferred tuple conversion at parameters and declared results only

An anonymous tuple converts implicitly to a declared tuple when the expected type is that declared tuple. The expected type comes from a parameter's declared type or a function's declared result type. It does not come from a binding, a field, or a collection element.

The fit is exact:
- Every field of the declared tuple is present in the anonymous value, with a type that fits.
- The anonymous value has no field the declared tuple lacks.
- Defaulted fields of the declared tuple must still be supplied. A default is not filled in silently during a conversion.

If more than one declared tuple fits, the call is a compile error that names each candidate. Nothing is chosen by declaration order.

**Decided (2026-12-01): a union is an expected type, judged one member at a time.** The expected type may be a union. Each member is tested as if it were the expected type: a declared tuple member fits by the exact-fit rules above, and an anonymous member fits by its own field list. If exactly one member fits, the anonymous value converts to that member. If more than one fits, the call is a compile error that names each fitting member, the same as for declared tuples. If none fits, the call is a compile error that names the union. Dog-ness and Cat-ness are judged individually; a member's membership in a union does not change the fit test.

Two consequences follow:
- **Adding a member can break a call.** If `Pet = Dog | Cat` accepts `(name: "Rex")` as a `Dog`, adding `Cat(name String)` later makes that call ambiguous, and it becomes a compile error. This is accepted: a call that fits two members has no single meaning, and the error appears at the call, not at run time.
**Decided (2026-12-01, replaces the earlier rule): untyped lambdas block conversion, and nothing else about function types does.** Conversion is refused when the anonymous value has a field that is an untyped lambda (`(x) -> x + 1`, with no parameter types written). Its type is not known until a candidate is chosen, so its fit would need its body checked against each candidate. Named functions convert, typed lambdas (`(x Int) -> x + 1`) convert, and a declared field of any function type is fine, because a declared tuple's field types are always concrete. The error asks the author to write the constructor, or to give the lambda's parameter types. The rule is on the anonymous value only.

- **Shapes are not unions.** The conversion to a shape still happens only at parameters and declared results, as before, and a union's members are not treated as shape candidates.

```
tuple Address(street String, city String, state String, zip String)

fn get_label(a Address) List[String] = [a.street, a.zip + " " + a.city, a.state]

hq = (street: "123 AI Street", city: "Tech City", state: "CA", zip: "12345")
get_label(hq)              // converts: hq is an anonymous tuple with exactly Address's fields
```

`hq` keeps its anonymous type. The binding does not pick `Address`.

### 2. A binding stays anonymous

`hq = (...)` has the anonymous tuple type, even when its fields match a declared tuple. This differs from F#, where the record type is fixed at the literal. The consequence is that a field or method that only `Address` has is not reachable through `hq` without a conversion or a `when` arm (decision 3).

### 3. `when` can test an anonymous value against a declared tuple

A declared tuple name works as a pattern on an anonymous value. It tests the fit with the same rule as decision 1, and it binds the fields:

```
when hq
  Address(street: s, city: c, state: st, zip: z) -> "${s}, ${c}, ${st} ${z}"
  _ -> "not an address"
```

Inside the arm, `hq` is narrowed to `Address`, as a union member narrows inside its arm. Outside the arm it is still the anonymous type.

The pattern lists every declared field, or uses `...` to leave out the rest. A pattern that names a field the declared tuple does not have is a compile error. The `when` needs a `_` or other catch-all arm, unless the fit is known from the type, in which case the compiler says so.

### 4. Shapes (structural interfaces)

A `shape` declares an interface that a type satisfies by having the members, with no `impl`.

```
shape Drawable
  fn draw(self) String
```

- A shape is checked at compile time. A type satisfies it when every member is present with a matching signature.
- The conversion to a shape happens only at parameters and declared results, the same places as decision 1.
- `interface` and `impl` are unchanged. A type that matches a shape and also has an explicit `impl` of that shape is a compile error (decided 2026-12-01): one of the two would be silently ignored.
- Overload specificity (`MULTIPLE-DISPATCH.md`) extends to shapes the same way it does to `any I`: a concrete method is more specific than a shape method it fits.

Structural matching is opt-in. Opting in means writing a `shape` declaration: the consumer's interface is what makes the match structural, and no type declares anything, as in Go. Go makes every interface structural. Here `interface` stays nominal, because all-structural interfaces would allow accidental matches (a card deck's `draw` satisfying a canvas's `Drawable`), silent changes to `any I` and overload choice when an unrelated type gains a method, and built-in interfaces such as `Show` or `Equatable` changing `println` or `==` by accident. Two unrelated types that both have `draw` do not match `Drawable` unless the shape asks for it, and the shape names exactly what it needs.

## Decided

- **Anonymous tuple types use parentheses.** `(name String, age Int)` is the anonymous tuple type and `(name: "Alice", age: 30)` a value of it. No bracket syntax is added: a declared tuple is named by `tuple`, so the declaration already says which kind it is, and a second spelling would add nothing (checked 2026-11-30 against `tuple Dog` / `type Pet = (name String)`).
- **`any Shape`.** A shape can be used as `any Shape`, with the implementing types found at link time, as for `any I`.

## Status (2026-11-30)

- **Shapes are implemented, with the same parts as interfaces:** method signatures, type parameters (found from the methods that use them), associated types, readable properties, and embedded interfaces, which the type must also implement. `shape` is parsed in `parse_shape_decl` (`moxie/parser.py`); `Checker.derive_shapes` (`moxie/check.py`) finds the types that satisfy each shape after the program's methods are known, and `ev_IfaceDecl` (`moxie/decls.py`) registers the same types at run time. Tests: `tests/run_shapes.py` (13 cases).
- **Compile-time checks for interface-typed parameters.** A parameter written with a bare interface or shape name (`d Drawable`) is now checked when the function is called (`check_iface_params`), as `[T Drawable](d T)` already was. A non-member is a compile error, not a run-time abort.
- **Bindings are accepted.** `d Drawable = Card("ace")` works, and the earlier restriction is dropped: decision 1 now applies to inferred tuple conversion only, and a shape-typed binding takes any value that satisfies it.
- **Inferred tuple conversion works** for a parameter or a declared result: `walk((name: "Rex"))` passes to a `Dog` parameter, and an alias `Pet` accepts a `Dog`.
- **Two declared tuples never convert** (`Cat` where `Dog` is wanted is a compile error).
- **Not yet:** shapes and interfaces for built-in types such as `Int` and `String`, and a shape type parameter that appears inside another type (`List[T]`) rather than as a whole parameter or result type.

## Open questions

1. **Shape and interface together.** Settled (2026-12-01): an explicit `impl` and a matching shape for the same interface are a compile error, not a choice between them.
2. **Conversion and `when` on unions.** Settled (2026-12-01): conversion to a union is per member, as in the decision above. An anonymous member of a union converts or fails by the same exact-fit rules. Narrowing inside a `when` arm is unchanged. The tests in `tests/run_anonymous.py` must be updated to match: case 1 (`who((name: "Rex"))` with `Pet = Dog | Cat`) converts to `Dog`; a new case with `Dog(name String)` and `Cat(name String)` is an ambiguity error that names both; cases 2 and 3 stay errors.

## Next: the Rust parts (decided 2026-11-30)

Rust's answer for each, and what Moxie does:

1. **Default method bodies.** Rust traits may give a method a body, which an impl can override, and the body can call the required methods through `self`. Moxie interfaces already do this (spec, default bodies). **Decided:** shapes do the same. A shape member with a body is a default: a type that satisfies the shape and has no method of that name gets the default, and a type's own method overrides it.
2. **Blanket impls.** Rust has no structural typing, so the closest thing is `impl<T: Trait> Other for T`, which gives `Other` to every type that has `Trait`. **Decided: mandatory.** A shape is exactly this: a structural blanket impl over the types that have its members. An explicit blanket impl for an interface, `impl[T Drawable] Renderable for T`, is also to be allowed, with the same derivation.
3. **Associated constants.** Rust declares `const N: usize;` in a trait, each impl gives a value, and a default is allowed. **Decided:** interfaces and shapes both declare constants with `static property`, the form tuples already use for static values (spec, properties). Decided 2026-11-30: keep `static property`. An impl gives the value (`static property max = 10`), and it is read through a bounded parameter (`C.max`) or a concrete type (`Names.max`).

Rust traits do not hold data fields. Moxie keeps that: the data lives in the implementing tuple, and constants are the only data an interface or shape declares.

## Not in this design

- No inference of a declared type at a binding (decision 2).
- No run-time check on a conversion or a `when` arm. All of this is checked when the program compiles.
- No change to positional tuples. `(10, 20)` stays positional.

## Next steps

- Settle open questions 1 to 4.
- Spec: the shape paragraph is in the interfaces section of `docs/spec.md` and `docs/gc/spec.md`. The anonymous tuple and conversion rules still need a spec entry in the declared tuples section.
- Tests: `tests/run_shapes.py` covers shapes. Still to write: inferred tuple conversion at a parameter, the ambiguous-fit error, a `when` narrowing arm, and a missing-field error (`tests/run_anonymous.py`).
- Write a Mixer's Guide lesson once the behavior is in.
