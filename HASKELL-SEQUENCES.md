# Haskell-style sequences: sections and backticks

Written 2026-11-30. The spec currently says there are no infix backticks and no operator sections (spec, "No infix functions"). This note reverses that for one place: Haskell-syntax sequences. It records decisions reached in discussion and marks what is still open. Nothing here changes the compiler yet, and the spec line stays as it is until the design is settled.

## Why

Functor and monadic code reads best as a chain of operators: `f <$> xs >>= g`, `(+ 1) <$> parse n`, `x `div` 2`. Writing those as calls, or as `|>` stages, makes them harder to read, and the Functor and Monad members (`fmap`, `flat_map`) are the usual reason to write them.

Moxie's own partial application is different: placeholders, `log("ERROR", _)` and `_ + 1`. If a Haskell section such as `(+ 1)` were allowed everywhere, moxie would have two ways to write a partial application, and the reader could not tell at a glance which rule applies. So the Haskell forms are confined to the Haskell-style sequence.

## Decisions

1. **Sections and backticks are allowed only inside a Haskell-syntax sequence.** They are not allowed in a `|>` pipeline, in a call, or anywhere else. Outside those sequences, a placeholder is the only partial application, as the spec says now.

2. **Whitespace is significant inside a Haskell-syntax sequence.** `(- 1)` (a minus, a space, then a number) is the right section `\x -> x - 1`. `(-1)` is the negative literal. This is the reverse of Haskell, where `(- 1)` is negation and the section must be written `(subtract 1)`. The change is intentional: in moxie `(- 1)` should read as the section the author meant, and the space is the signal.

3. **Backticks appear only in sections.** A backtick function is written as a section, such as ``(`div` 6)`` (the function applied with 6 on the right) or ``(6 `div`)`` (with 6 on the left), and only inside a Haskell sequence. A full infix form, ``a `div` b``, is not in the language. A section is a parenthesized term, so its precedence is never in question.

## Decided (2026-11-30)

- **Outside a sequence, `(- 1)` is treated as it is now.** It is a syntax error that suggests the placeholder `_ - 1`, and `(-1)` is the negative literal. Nothing changes for code outside a Haskell-syntax sequence.
- **A sequence starts the way a `|>` pipeline does.** A term is followed by a sequence operator, and a line that starts with a sequence operator continues the one above. The lexer already does this for `|>`, `|>>`, `~>`, `<$>` and `<*>` (`CONT_STARTERS` in `moxie/lexer.py`).
- **A section can start a sequence too**, so `(+ 1) <$> parse(n)` is a sequence whose first term is the section.

- **Inside a sequence, Haskell's precedence and associativity apply.** Outside it, moxie's own table applies. `f <$> xs == ys` is therefore a compile error in a sequence: `==` (`infix 4`) and `<$>` (`infixl 4`) share a level but do not associate, so the line needs parentheses, as in Haskell.

### Fixities used in sequences (Haskell Prelude)

| Operator | Fixity |
|---|---|
| `$` | infixr 0 |
| `>>=`, `>>` | infixl 1 |
| `=<<`, `>=>` | infixr 1 |
| `\|\|` | infixr 2 |
| `&&` | infixr 3 |
| `==`, `/=`, `<`, `<=`, `>`, `>=` | infix 4 |
| `<$>`, `<$`, `<*>`, `*>`, `<*` | infixl 4 |
| `:`, `++` | infixr 5 |
| `<>` | infixr 6 |
| `+`, `-` | infixl 6 |
| `*`, `/`, `div`, `mod` | infixl 7 |
| `.` | infixr 9 |


- **Haskell operators never mix with `|>`.** A Haskell sequence does not contain `|>`, and a `|>` pipeline does not contain a Haskell operator, a backtick or a section. Each form is written on its own. Outside a Haskell sequence, the Haskell operators are not part of the language.

- **Haskell operators are confined to Haskell sequences.** `<$>` and `<*>` move out of moxie's operator table, so outside a sequence they are errors. Inside a sequence they use the Haskell precedence table above, and nothing else. They have one table of their own, the one above, and it is used only inside sequences.
- **Moxie words are not allowed inside a Haskell sequence.** `and`, `or`, `not`, `in` and `is` are errors there. A sequence that needs a logical operator writes the Haskell one.

## Delimiter and implementation (decided 2026-12-01)

- **The delimiter is `hs{...}`**: the word `hs` written directly before a parenthesis (no space). Inside the group, the Haskell table above applies to every operator in it, including operators in nested parentheses and call arguments. Moxie-only operators (`|>`, `|>>`, `~>`, `..`, `+%`) and moxie words (`and`, `or`, `not`, `in`, `is`) are errors anywhere inside.
- **Outside a group, `<$>` and `<*>` are errors**, with a message that names `hs{...}`. `>>` keeps its shift meaning outside a group (`1 >> 2`).
- **`>>=` and `>>` are flat_map.** `m >>= f` is `m |>> f`. `m >> k` is `m |>> (\_ -> k)`, so `k` is evaluated only when `m` has a value, as in Haskell.
- **Implemented:** `<$>`, `<*>`, `>>=`, `>>`, `+`, `-`, `*`, `/`, and the comparisons `==`, `<`, `<=`, `>`, `>=`. A comparison or `<$>`/`<*>` can't chain with another operator of the same level without parentheses (`f <$> x == y` is an error, as in Haskell).
- **Not yet implemented:** `.` (composition), `$`, `&&`, `||`, `<>`, `++`, `:`, `=<<`, `>=>`, `*>`, `<*`, `/=`, sections and backticks (decisions 1 to 3 above). They stay in the note and are not in the compiler.
- **Cost:** `hs` followed directly by `{` is now a keyword, so a function named `hs` can't be called as `hs{x}`. A `{` already means a multi-entry key list inside `Dict(...)`, but a name followed by `{` is not parsed anywhere else, so there is no grammar clash. The grammar in `docs/grammar.ebnf` does not yet have the `hs` production; `docs/spec.md` describes it in prose.

## Which operators count (decided 2026-12-01)

- **In:** `<$>`, `<*>`, `>>=`, `>>`, and `.` (composition). `>>=` is the bind operator and stays.
- **Out:** `<|>`. It needs a type that is both a Monad and an Alternative (MonadPlus), and moxie has no such combined interface, so the operator is dropped.
- `|>` stays out, as decided above.

## Open questions

(None on operators.)

## Spec changes once settled

- Replace the "No infix functions" paragraph (spec, operators section): backticks and sections are allowed in Haskell-syntax sequences only, with the whitespace rule from decision 2.
- Add a section for Haskell-syntax sequences, with the delimiter or marker chosen in open question 1.
- Update the Mixer's Guide lesson on operators, if one covers sections.

## Not in this design

- No change to `|>`, placeholders, or ordinary calls.
- No change to the precedence of `<$>`, `>>=` and the other operators. That needs its own table once the sequence is defined.
