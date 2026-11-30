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
- `interface` and `impl` are unchanged. An explicit `impl` is never overridden by a shape match: if a type has an explicit `impl` for a named interface, that is the one used.
- Overload specificity (`MULTIPLE-DISPATCH.md`) extends to shapes the same way it does to `any I`: a concrete method is more specific than a shape method it fits.

Structural matching is opt-in. Opting in means writing a `shape` declaration: the consumer's interface is what makes the match structural, and no type declares anything, as in Go. Go makes every interface structural. Here `interface` stays nominal, because all-structural interfaces would allow accidental matches (a card deck's `draw` satisfying a canvas's `Drawable`), silent changes to `any I` and overload choice when an unrelated type gains a method, and built-in interfaces such as `Show` or `Equatable` changing `println` or `==` by accident. Two unrelated types that both have `draw` do not match `Drawable` unless the shape asks for it, and the shape names exactly what it needs.

## Decided

- **Anonymous tuple types use parentheses.** `(name String, age Int)` is the anonymous tuple type and `(name: "Alice", age: 30)` a value of it. No bracket syntax is added: a declared tuple is named by `tuple`, so the declaration already says which kind it is, and a second spelling would add nothing (checked 2026-11-30 against `tuple Dog` / `type Pet = (name String)`).
- **`any Shape`.** A shape can be used as `any Shape`, with the implementing types found at link time, as for `any I`.

## Status (2026-11-30)

- **Shapes are implemented.** `shape Name` with indented method signatures (`parse_shape_decl` in `moxie/parser.py`). After the program's methods are known, `Checker.derive_shapes` (in `moxie/check.py`) gives each tuple or enum that has every named method the shape's `impl`-equivalent: the same check is used for bounds and `any`. The derived list is stored on the declaration (`IfaceDecl.shape`), and `ev_IfaceDecl` (in `moxie/decls.py`) registers it at run time, so the run agrees with the checker. Tests: `tests/run_shapes.py` (8 cases).
- **Implicit tuple conversion works** for a parameter or a declared result: `walk((name: "Rex"))` passes to a `Dog` parameter, and an alias `Pet` accepts a `Dog`.
- **Two declared tuples never convert** (`Cat` where `Dog` is wanted is a compile error).
- **Deviation:** an annotated binding of a shape type is accepted, `d Drawable = Card("ace")`. Decision 1 said conversion happens only at parameters and declared results. A plain interface binding is accepted in the same way (open question 3).
- **Gap, not new:** a bare interface parameter, `fn show(d Drawable)`, is checked only at run time, so a non-member is an abort, not a compile error. Plain interfaces have the same gap. The bounded form `fn show[T Drawable](d T)` is checked at compile time. Fixing the sugar would make `d Drawable` an anonymous bounded parameter at compile time (open question 4).
- **Not in v1:** shapes with type parameters, shapes that embed another interface, and built-in scalar types (`Int`, `String`) as implementers (only program tuples and enums are checked).

## Open questions

1. **Shape and interface together.** A type can satisfy a shape and an explicit interface with different method sets. Should an explicit `impl` for an interface suppress the shape for that same interface, or do both apply? An explicit `impl` is never overridden by a shape match, as decision 4 says, so the explicit one is used.
2. **Conversion and `when` on unions.** Whether the conversion in decision 1 applies to a union member that is an anonymous tuple, inside a union arm. Not yet tested.
3. **Bindings.** Keep accepting `d Drawable = x`, or restrict shape-typed bindings to parameters and results, as decision 1 says. My recommendation is to match plain interfaces, which accept bindings.
4. **The bare-interface parameter sugar.** Compile-time check, or keep it as a run-time check as it is now.

## Not in this design

- No inference of a declared type at a binding (decision 2).
- No run-time check on a conversion or a `when` arm. All of this is checked when the program compiles.
- No change to positional tuples. `(10, 20)` stays positional.

## Next steps

- Settle open questions 1 to 4.
- Spec: the shape paragraph is in the interfaces section of `docs/spec.md` and `docs/gc/spec.md`. The anonymous tuple and conversion rules still need a spec entry in the declared tuples section.
- Tests: `tests/run_shapes.py` covers shapes. Still to write: implicit tuple conversion at a parameter, the ambiguous-fit error, a `when` narrowing arm, and a missing-field error (`tests/run_anonymous.py`).
- Write a Mixer's Guide lesson once the behavior is in.
