# Proposal: `*` in place of `...` for packs, variadics and spreads

Status: **implemented** on `dev` and released as 1.0.61. The `...` form is removed from the language; there is no warning period and no `moxie fmt` rewrite, since no release used it.

## Problem

Moxie uses `...` for four different jobs, and it sits in different places in each:

- A variadic parameter puts it between the name and the type: `numbers ...Int`.
- A forwarding parameter puts it before the name: `...rest Ps`.
- A type pack is declared in brackets with it before the name: `[R, ...Ps]`.
- A spread at a call, in a tuple value, or in a type-level arm puts it before the value: `total(1, ...values)`, `(H, ...Concat[T, B])`.

A rest pattern also uses it: `List(head, ...tail)`.

A reader has to learn the placement rule for each form. The variadic and forwarding parameters do the same job, collecting the trailing arguments, but they are written differently.

## Proposal

Use a postfix `*` on the thing that is repeated, and drop `...` from the language.

| Use | Today | Proposed |
|---|---|---|
| Variadic parameter | `numbers ...Int` | `numbers Int*` |
| Type pack | `[R, ...Ps]` | `[R, Ps*]` |
| Forwarding parameter | `...rest Ps` | `rest Ps*` |
| Function type over a pack | `(...Ps) -> R` | `(Ps*) -> R` |
| Spread at a call | `total(1, ...values)` | `total(1, values*)` |
| Spread in a tuple value | `(1, ...pair)` | `(1, pair*)` |
| Rest pattern | `List(head, ...tail)` | `List(head, tail*)` |
| Skip the rest of a pattern | `List(head, ...)` | `List(head, *)` |
| Type-level arm | `(H, ...T) -> (H, ...Concat[T, B])` | `(H, T*) -> (H, Concat[T, B]*)` |

With this, `*` after a name or a type means "the rest of these", in signatures, calls, tuples and patterns. A pack is forwarded by its name, as `f(rest)`, because the name already says it is a pack; `*` is only for a value that is spread at the call, such as `values*`.

Example:

```
fn total(base Int, numbers Int*) Int
  base + sum(numbers)

fn apply[R, Ps*](f (Ps*) -> R, rest Ps*) R
  f(rest)

values = Array(10, 20, 30)
println(total(1, values*))
```

## Lexical rule

`*` is multiplication, so the parser needs a rule to tell them apart:

- A `*` directly after a name, a type or a closing bracket, and followed by `,`, `)`, `]` or the end of its line, is a postfix spread or a pack marker.
- A `*` followed by an operand on the same line is multiplication, so `rest * 2` works.
- A line may not end in a binary `*`: the operand must follow on the same line. This is needed because a free-style item ends at the end of its line, so `values*` at the end of an item must be a spread. Today `3 *` followed by `4` on the next item line is read as the single item `3 * 4`, so the rule without this clause would misread the spread.

Checked on the current parser: multiplication works with the operand on the same line, in `a*2`, `2*a`, `(a)*(a)`, `a * -2`, `a *(2)` and `xs(0) * xs(1)`, all on one line. Multiplication across two lines also works today when the line ends in the `*` (`x = a *` then `b`), and that is the one form the new clause would reject. No Moxie code in `examples`, `moxie/std`, `moxie/selfhost`, `tests`, `lessons` or `docs/learn` ends a line with a bare `*`, so requiring the operand on the same line changes no existing program. The one change is that `x = a *` followed by an indented `b` on the next line, which parses today, becomes an error.

## What does not change

- Call sites that pass values one by one, with no spread.
- Type-level `when` arms and their shapes.
- The meaning of every form. Only the notation changes.

## Migration

- `...` is removed, not deprecated. Writing it is a syntax error that names the `*` form to use instead.
- The lessons, the spec, the intro and the guide are updated in the same change.

## Open questions

1. **Tuple rest patterns.** Decided: tuple rest patterns are added to the value level now, in the trailing form `(first, rest*)`. The rename to `(first, rest*)` and the parser rule are done. Tests are in `tests/run_tuplerest.py`.
2. **Scala credit.** Decided: the `*` syntax is credited to Scala in the intro's Debts owed, and nothing else is credited there. `Ps*` is defined in the spec on its own terms, without reference to Scala.
3. **Readability.** Decided: the trailing form is used everywhere, so the tuple rest pattern is `(first, rest*)`, matching `values*` and `Ps*`. The `*` prefix is removed from patterns, so `*rest` is a syntax error. A rest pattern is `rest*`, and a bare `*` skips the rest without naming it. Both are read only in pattern position, where a binary `*` cannot appear. `...` is removed in the same change as the other `*` forms. The lessons should show whether the trailing form reads as clearly.
4. **Lookahead.** Decided: the lexer rule needs the extra clause that a line may not end in a binary `*`. The current parser reads `3 *` followed by `4` on the next free-style item as `3 * 4`, so without the clause a spread at the end of an item would be misread. No Moxie source ends a line with a bare `*`, so the clause changes no existing program. The clause is adopted, so a trailing `x = a *` continuation becomes an error. A future `(*)` operator-as-function form would still need an exception.
