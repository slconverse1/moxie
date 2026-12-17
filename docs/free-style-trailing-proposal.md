# Proposal: trailing functions in free style

Status: proposal, not implemented. Lesson and spec text would follow only after the rules below are settled.

## The gap

Free style has no brackets and no commas. A call is its name alone on a line, with each argument indented under it. Two kinds of call stay strict:

- a call with no arguments, `pair()`, because a bare name is a value;
- a trailing function, `map()(x) -> x * 3`, whose arguments stay in parentheses.

This proposal covers the second. A trailing function is a function passed as the last argument of a call, and it is the only construction that still needs brackets in an otherwise free-style call.

## Current form (strict)

A trailing function is the call's last argument. Here `scale_all` takes its function last:

    scale_all(xs)(x) -> x * 3

## Proposed form (free)

The trailing function is written as its own indented line, after the other arguments. The line holds the parameters and the arrow. A multi-line body is indented beneath that line:

    scale_all
      xs
      (x) -> x * 3

    scale_all
      xs
      (x) ->
        y = x * 2
        y + 1

## Argument order

A `(params) -> body` line is an ordinary argument. It can sit wherever an argument goes, so `map` keeps its function first:

    r = map
      (x Int) -> x * 3
      List(1, 2)

Pipelines are unaffected, and `stream |> map()(x) -> x * 3` stays as it is.

## Pipelines are excluded

A pipeline stays on one line, in its current form, and the new trailing form does not apply to it. `stream |> map()(x) -> x * 3` keeps its brackets. This keeps every pipeline readable in one line, and it means the pipe rules do not change.

## Rules

1. A line that begins with `(params) ->` is a function argument, on a line of its own. It may appear anywhere among the arguments.
2. A multi-line body is indented under the line.
3. The placeholder form, `f(args) -> _ * 2`, has no free form. It stays strict. Adding it would make two free forms for one meaning.
4. A call with a trailing function is still a call with arguments, so the `pair()` rule does not change.

## Open questions

- **Ambiguity.** An indented line that starts with `(` is a function when `->` follows its parentheses, and a tuple otherwise. Tests confirm the tuple case stays a tuple.
- **Lesson placement.** This belongs in lesson 60, next to the free-style examples, rather than in a new lesson.

## Tests

- The strict and free forms give the same result on direct calls, for a user function with the function parameter last.
- A pipeline with a trailing function is unchanged and still on one line.
- A one-expression body and a multi-line body both work.
- A tuple argument whose first element is parenthesised is still a tuple.
- A placeholder call inside a free trailing function still works.
- Both GC modes.

## Decisions

- **Zero-argument calls keep their parentheses** (`pair()`). A bare name is a value, and no rule is proposed for dropping them. Lesson 12 already says so.
- **Pipelines stay on one line.** The trailing form does not apply to them, so `stream |> map()(x) -> x * 3` is written on one line. Nested calls in free style stay nested, one indent per level.
