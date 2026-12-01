# Checker refactor: one place for implementations, explicit kinds, named protocols

Written 2026-11-30. Question: the checker has grown several ways to satisfy an interface, a shape field that changes meaning during checking, name-based internal protocols, and generated declarations placed by hand. This note proposes four changes that remove those seams without changing what programs mean. Nothing here is implemented yet.

## Where things stand

- **Interfaces and shapes share one node.** `IfaceDecl` has a `shape` field that holds `True` when the parser sees `shape`, a list of satisfying types after `derive_shapes` runs, and `None` or `False` for an ordinary interface. Checks read it with `st.shape not in (None, False)`.
- **Several routes to "T implements I".** An explicit `impl`, `deriving`, a shape match (`derive_shapes`), a blanket impl (`expand_blanket_impls`), and the embedded-interface rule each add entries to `self.impls` or `self.impl_keys` in their own way. `implements` is the common reader.
- **Name-based protocols.** Static properties are stored as static functions named `__get_NAME`, and `__set_` and `__did_set_` follow the same pattern (`expand_props`). The checker recognises them by prefix, including in error messages.
- **Generated declarations.** A blanket impl's copies are inserted into the statement list at a position picked by a rule, and their line numbers are set to an anchor so that the ordering checks accept them. Diagnostics for them point at the anchor, not at the source.

## Decisions

### 1. Split `IfaceDecl.shape` into `kind` and `derived`

```
IfaceDecl: name tparams members embeds vis kind derived
  kind:    "interface" | "shape"   set by the parser; never changed
  derived: [type name]              set by derive_shapes; [] for an interface
```

Behaviour is unchanged. `derive_shapes` writes `derived` and no longer overwrites the kind. Every check that asks "is this a shape?" reads `kind`. `decls.ev_IfaceDecl` registers the types in `derived`. `tests/run_shapes.py` must pass unchanged.

### 2. One function answers "does T implement I?"

Every route records an implementation as one record:

```
Impl: type name, interface name, source ("explicit" | "deriving" | "shape" | "blanket" | "embedded"), origin line
```

`self.impls` and `self.impl_keys` are built from these records, and `implements` is the only reader that decides membership. The explicit-wins rule becomes a rule about the `source` of two records for the same pair: an explicit record is kept, and a blanket or shape record for the same pair is dropped. Diagnostics can then say how a type came to implement an interface.

### 3. Named protocols are a field on the declaration, not a name prefix

```
FnDecl: ... role
  role: None | "static_getter" | "property_setter" | "property_observer"
```

The parser sets `role` where it generates the member (`expand_props`, and the interface branch for `static property`). The checker tests `role`. Error messages use the user's name for the property (`max`), not the internal name (`__get_max`). Method names stay as they are for the runtime, which looks them up through the same table.

### 4. Generated impls are kept apart from the source

Blanket impls and their copies are not inserted into `prog.stmts`. They go on `prog.derived_impls`, each with an `origin` line pointing at the blanket's source line:

```
ImplDecl: ... origin
  origin: line of the blanket impl it came from, or None for a written impl
```

The checker reports against `origin`. The interpreter runs `prog.stmts` after registering `prog.derived_impls`, so the copies are available before any top-level code. This removes the line-number anchoring.

## Risks and how to check them

- **Ordering.** Derived impls are now registered before all top-level code. A program that relied on an impl appearing later in the file would behave differently, but such a program is already an error (the impl must be declared above its use), so nothing that compiles today should change meaning. Check: the full suite, plus `tests/run_blanket.py` and `tests/run_staticprop.py`.
- **Error locations.** Diagnostics for generated members will name the blanket impl's line rather than the copy's. Check: the error cases in the blanket and static-property tests, which match message text.
- **Runtime lookups.** Protocol members are still looked up by name at run time. Keeping the names unchanged means the runtime needs no change for step 3. Check: `run_shapes.py`, `run_staticprop.py`, and the lesson examples that use properties.
- **`implements` consolidation.** Moving the readers onto records is the largest edit. It should go last, after 1 to 4 are in and passing.

## Order of work

1. Split `kind` and `derived` (smallest; no behaviour change).
2. Protocol `role` field (parser and checker only; names unchanged).
3. `origin` on generated impls and `prog.derived_impls` (parser, checker, interpreter).
4. Impl records and a single `implements` reader.

Each step should pass the full suite before the next starts.

## Not in this note

- Splitting `check.py` into modules. That's worth doing, but it's a separate change with its own churn.
- Generating `docs/gc/spec.md` from `docs/spec.md`.
- Changing any language rule. Everything here keeps the current meaning of programs.

## Status (2026-12-01)

- **1. `kind` and `derived`:** done. `IfaceDecl` has `kind` ("interface" or "shape", set by the parser) and `derived` (set by `derive_shapes`). The run registers shapes from `derived`.
- **2. `role` on function declarations:** done. The parser sets `role` on generated accessors (`static_getter`, `getter`, `setter`, `will_set`, `did_set`). The checker and `effects.py` read `role`, and diagnostics use the property's own name through `protocol_name`. Runtime lookups still use the `__get_` names, as decided above.
- **3. `origin` on generated impls:** done, with one change from the plan. Copies stay in the statement list, placed after the declarations, but they no longer get anchor line numbers. A copy carries `origin` (the blanket impl's line). The order rule is not applied inside a generated impl (`in_derived`), and its errors are reported at the blanket's line with "(in the blanket impl at line N)". `prog.derived_impls` was not added: the copies are checked as ordinary statements, which keeps every existing pass working.
- **4. One recorder for implementations:** done in part. `add_impl(type, interface, source, key, origin)` is the only place that records an implementation (sources: explicit, deriving, shape, blanket, inherent). `implements` still reads `impls`, and the "doesn't implement" error can now say which blanket impl needs a bound the type lacks. The explicit-wins rule still uses the existing check; it has not yet been moved onto the recorded source.

Tests: `run_shapes`, `run_blanket`, `run_staticprop`, `run_tuplecycle` and `run_props` pass after each step. The fast test set (`tests/run_all.py --fast`, from `tests/fast.txt`) is the other item from this plan.
