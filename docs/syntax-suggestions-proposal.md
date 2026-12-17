# Syntax suggestions (draft, not implemented)

Three small suggestions for cleaner syntax. None is in the parser yet. Each one is a proposal for discussion.

## 1. Guard `else` on its own line only

Spec line 73 lets a guard end with `else value` on the same line as the action. The proposal allows only the indented form, so every `else` value sits under its action:

```moxie
fn check(score Int) String
  return "ok" if score >= 0
    else "invalid"
```

Trade-off: the one-line form is shorter. Removing it keeps one place for `else` values, and it matches the let-else proposal in `docs/spec.md`.

## 2. Guard `else` for `return`, in the same shape

A `return` with an indented `if` line already works (spec line 71). The proposal gives an early exit the same shape as the guard above:

```moxie
fn lookup(id Int) String
  return "missing"
    if id < 0
  ...
```

Here `return "missing"` is the action, taken when the condition holds. Both early-exit forms then read alike.

## 3. Trailing `if` after a binding (already covered)

Spec line 63 forbids a trailing `if` after a binding, so `x = e if cond` is an error. The proposal first asked for `x = e if cond else other`. But the spec already has an `if` expression, and lesson 6 shows it:

```moxie
x = if cond then e else other
```

So this suggestion adds nothing new, and no spec change is needed. It is listed here so the decision is recorded.

## 4. Bin in free style (draft, decided: arms use `->`)

A `Bin` arm lists its layout one item per line, with no brackets or commas. Literal items (`0xCA`) are matches. Labeled items (`version: bits(4)`) bind. The arm's value follows `->`, on the line after the last item:

```moxie
when packet
  Bin
    0xCA
    version: bits(4)
    -> "v${version}"
```

- The `->` line is the same arrow every other `when` arm uses, so there is one value form in arms.
- If the `->` line is missing, the arm returns `Unit`, as a function with no value does. Arms in one `when` that return different types are an error.
- `Bin` then `-> 0` returns `0` for any `Bin`, with no match. `Bin` then `0xCA` then `-> 0` matches and returns `0`.
- `rest: bytes` is optional, as in lesson 51.
- Scope (agreed): free style applies to a `Bin` that starts a `when` arm, and to a `Bin` value that stands on its own line: after `name =`, or as a free-style argument line (its layout is indented under it). `is`, `for`, and let-else keep brackets, and a `Bin` inside a one-line call keeps brackets.
- Construction (agreed in principle, not built): `packet = Bin` with an indented layout, and `write_packet` with a `Bin` argument line. Both use the same element reader as the pattern side, one indent deeper for the argument.
- The construction side (`Bin(...)` building a value) keeps brackets unless a separate rule is written for it.

## 5. `for (n in allowed)` parentheses (withdrawn)

Withdrawn. Lesson 7 says a header with `in` at its top level is the element-loop form (`for n in allowed`). The brackets in `for (n in allowed)` make it a membership test used as a while-style condition, so dropping them would change the meaning. The parentheses stay.

## 6. `proxy` on its own line (preferred)

Current (lesson 48, spec line 630): the clause goes on the header.

```moxie
impl Printer for Logger proxy(printer)
  override fn print_message(self, msg String) Unit
    println("log: ${self.calls} earlier calls")
    self.printer.print_message(msg)
```

Proposed: the clause is an indented line under the header.

```moxie
impl Printer for Logger
  proxy printer
  override fn print_message(self, msg String) Unit
    println("log: ${self.calls} earlier calls")
    self.printer.print_message(msg)
```

Changes this would need: the parser accepts `proxy <field>` as the first line of an `impl ... for` block; the soft-keyword entry for `proxy` in `docs/spec.md` (line 94) and the proxy bullet (line 630) are updated; lesson 48 is rewritten. Open question: whether `proxy` with no `for` is still an error.

## 7. Trailing `if`: one-line form kept, guard `else` on its own line (draft)

- A one-line trailing `if` stays: `return "invalid" if score < 0`, `continue if skip`, `break daemon if done`.
- A guard with an `else` value may not be written on one line. The whole `if` and `else` go on the lines under the action (this refines item 1 above):

```moxie
fn check(score Int) String
  return "ok"
    if score >= 0
    else "invalid"
```

- The wrapped form (an indented `if` under the action) stays for long conditions.
