# Anonymous tuples, implicit tuple conversion, and shapes

Written 2026-11-30. Question: should moxie infer a declared type from field names, as F# does for records, and should it support F#-style anonymous records and a structural interface? This note records the decisions reached in discussion and marks what is still open. Nothing here changes the compiler yet.

## Where things stand

- **Anonymous tuples are structural.** `(name: "Alice", age: 30)` has the type `(name String, age Int)`, and two anonymous types with the same names and types are the same type (spec, open tuple types).
- **Declared tuples are nominal.** `tuple Address(...)` is its own type. Two declared tuples never convert to each other.
- **An anonymous tuple converts to a matching declared tuple and back**, positional to named by order (spec, declared tuples). The spec does not say whether that conversion is implicit.
- **Open patterns** match by field names: `when t` / `(name: n, ...) -> ...` looks only at the fields named.
- **Interfaces** are nominal: `interface`, `impl I for T`, and `any I` values.

## Decisions

### 1. Implicit tuple conversion at parameters and declared results only

An anonymous tuple converts implicitly to a declared tuple when the expected type is that declared tuple. The expected type comes from a parameter's declared type or a function's declared result type. It does not come from a binding, a field, or a collection element.

The fit is exact:
- Every field of the declared tuple is present in the anonymous value, with a type that fits.
- The anonymous value has no field the declared tuple lacks.
- Defaulted fields of the declared tuple must still be supplied. A default is not filled in silently during a conversion.

If more than one declared tuple fits, the call is a compile error that names each candidate. Nothing is chosen by declaration order.

```
tuple Address(street String, city String, state String, zip String)

fn get_label(a Address) List[String] = [a.street, a.zip + " " + a.city, a.state]

hq = {| street: "123 AI Street", city: "Tech City", state: "CA", zip: "12345" |}
get_label(hq)              // converts: hq is an anonymous tuple with exactly Address's fields
```

`hq` keeps its anonymous type. The binding does not pick `Address`.

### 2. A binding stays anonymous

`hq = {| ... |}` has the anonymous tuple type, even when its fields match a declared tuple. This differs from F#, where the record type is fixed at the literal. The consequence is that a field or method that only `Address` has is not reachable through `hq` without a conversion or a `when` arm (decision 3).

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
- `interface` and `impl` are unchanged. An explicit `impl` is never overridden by a shape match: if a type has an explicit `impl` for a named interface, that is the one used.
- Overload specificity (`MULTIPLE-DISPATCH.md`) extends to shapes the same way it does to `any I`: a concrete method is more specific than a shape method it fits.

Structural matching is opt-in. Opting in means writing a `shape` declaration: the consumer's interface is what makes the match structural, and no type declares anything, as in Go. Go makes every interface structural. Here `interface` stays nominal, because all-structural interfaces would allow accidental matches (a card deck's `draw` satisfying a canvas's `Drawable`), silent changes to `any I` and overload choice when an unrelated type gains a method, and built-in interfaces such as `Show` or `Equatable` changing `println` or `==` by accident. Two unrelated types that both have `draw` do not match `Drawable` unless the shape asks for it, and the shape names exactly what it needs.

## Decided

- **Anonymous tuple syntax.** An anonymous tuple written `{| name: String, age: Int |}`, as in F#, so it can be told apart from a regular tuple `(name String, age Int)` at the type and at the literal. The literal is `{| name: "Alice", age: 30 |}`. Parser check (2026-11-30): `{` is used in one place today, the multi-key entry `{alice, bob} -> (31, 26)` inside `Dict(...)` (`parse_multi_entry` in `moxie/pexpr.py`). It starts with a key, never with `|`, so `{|` is free. `|}` needs care: `|` is already a binary operator and an alternative in patterns, so the parser must end an anonymous tuple at `|` followed by `}`. An empty anonymous tuple, `{||}`, lexes as `{`, `|`, `|`, `}`, so it needs its own rule or should be left out.
- **`any Shape`.** A shape can be used as `any Shape`, with the implementing types found at link time, as for `any I`.

## Open questions

1. **Shape and interface together.** Can one type satisfy a shape and an interface with different method sets? Decision 4 says an explicit `impl` wins. This should be checked against an actual example before the spec is written.
2. **Tuple conversion and `when` on unions.** A union member that is an anonymous tuple needs the rule in decision 1 to apply inside a union arm. This should be checked in the union section.

## Not in this design

- No inference of a declared type at a binding (decision 2).
- No run-time check on a conversion or a `when` arm. All of this is checked when the program compiles.
- No change to positional tuples. `(10, 20)` stays positional.

## Next steps

- Settle open questions 1 and 2.
- Add a spec section after the declared tuples section, and a matching section in `docs/gc/spec.md`.
- Add tests to a new `tests/run_anonymous.py`: implicit tuple conversion at a parameter, the ambiguous-fit error, a `when` narrowing arm, a missing-field error, and a shape check.
- Write a Mixer's Guide lesson once the behavior is in.
