# Haskell-style sequences: sections and backticks

Written 2026-11-30. The spec currently says there are no infix backticks and no operator sections (spec, "No infix functions"). This note reverses that for one place: Haskell-syntax sequences. It records decisions reached in discussion and marks what is still open. Nothing here changes the compiler yet, and the spec line stays as it is until the design is settled.

## Why

Functor and monadic code reads best as a chain of operators: `f <$> xs >>= g`, `(+ 1) <$> parse n`, `x `div` 2`. Writing those as calls, or as `|>` stages, makes them harder to read, and the Functor and Monad members (`fmap`, `flat_map`) are the usual reason to write them.

Moxie's own partial application is different: placeholders, `log("ERROR", _)` and `_ + 1`. If a Haskell section such as `(+ 1)` were allowed everywhere, moxie would have two ways to write a partial application, and the reader could not tell at a glance which rule applies. So the Haskell forms are confined to the Haskell-style sequence.

## Decisions

1. **Sections and backticks are allowed only inside a Haskell-syntax sequence.** They are not allowed in a `|>` pipeline, in a call, or anywhere else. Outside those sequences, a placeholder is the only partial application, as the spec says now.

2. **Whitespace is significant inside a Haskell-syntax sequence.** `(- 1)` (a minus, a space, then a number) is the right section `\x -> x - 1`. `(-1)` is the negative literal. This is the reverse of Haskell, where `(- 1)` is negation and the section must be written `(subtract 1)`. The change is intentional: in moxie `(- 1)` should read as the section the author meant, and the space is the signal.

3. **Backticks name an infix function.** Inside the sequence, ``a `div` b`` is `div(a, b)`. The same rule applies to any function with two parameters.

## Decided (2026-11-30)

- **Outside a sequence, `(- 1)` is treated as it is now.** It is a syntax error that suggests the placeholder `_ - 1`, and `(-1)` is the negative literal. Nothing changes for code outside a Haskell-syntax sequence.
- **A sequence starts the way a `|>` pipeline does.** A term is followed by a sequence operator, and a line that starts with a sequence operator continues the one above. The lexer already does this for `|>`, `|>>`, `~>`, `<$>` and `<*>` (`CONT_STARTERS` in `moxie/lexer.py`).
- **A section can start a sequence too**, so `(+ 1) <$> parse(n)` is a sequence whose first term is the section.

## Open questions

1. **Precedence.** `<$>` and `<*>` are in the comparison tier today (`COMP_OPS` in `moxie/pexpr.py`), so `f <$> xs == ys` parses as a comparison. Haskell gives `<$>` and `>>=` their own levels (`infixl 4` and `infixl 1`). The precedence table for the sequence operators needs settling before the spec change.
2. **Which operators count.** `<$>`, `<*>`, `>>=`, `>>`, `<|>`, and `.` (composition) are the obvious ones. Is `|>` ever part of a Haskell sequence, or is it always a pipeline? I'd say pipelines stay pipelines.
3. **Whitespace rule scope.** Decision 2 applies only inside a sequence. Outside a sequence, `(- 1)` is already a syntax error that suggests the placeholder `_ - 1`, and `(-1)` is the negative literal (checked against the current compiler). That stays as it is.
4. **Haskell's `(subtract 1)`.** It still works as a call. Confirm that it is not reserved.

## Spec changes once settled

- Replace the "No infix functions" paragraph (spec, operators section): backticks and sections are allowed in Haskell-syntax sequences only, with the whitespace rule from decision 2.
- Add a section for Haskell-syntax sequences, with the delimiter or marker chosen in open question 1.
- Update the Mixer's Guide lesson on operators, if one covers sections.

## Not in this design

- No change to `|>`, placeholders, or ordinary calls.
- No change to the precedence of `<$>`, `>>=` and the other operators. That needs its own table once the sequence is defined.
