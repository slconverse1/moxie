This page is advice on writing code in moxie that reads well. The style rules are the same in both modes; where a mode changes a rule, the text says so. Two kinds of rule appear here. **Enforced** rules are layout, and `moxie fmt` applies them for you. **Advice** is everything else: the compiler accepts the other choice, and this page says which one to prefer and why.

## Layout (enforced by `moxie fmt`)

Run `moxie fmt` and stop thinking about layout. It has no options, so every moxie file looks the same.

- Two spaces per level, no tabs, no trailing spaces.
- Lines break at 80 columns. A long call or list gets one item per line, two spaces deeper, with the closing bracket back at the original level.
- One space around operators and after a comma, none before a comma.
- An inline fiber has a space after `fn`: `go fn (tx)(out)`, with the body indented below.
- A blank line before each top-level declaration, and no more than two in a row.

## Blocks and the left margin

A keyword block, such as `when`, `select`, `seq`, or `do`, starts at the left margin of the code it belongs to. Its arms, cases, or stages sit under it, and its `else` lines up with its keyword. That keeps the keyword and its `else` in one column, so a reader sees the block's shape at a glance, and it keeps the code near the left edge. If a block starts further right, it is harder to read, and nested blocks push the code toward the right margin.

- **The margin is the column of the statement's first line.** At the top level, that is column 0. Inside a function, the margin is two spaces to the right of its `fn`, and every line of the body starts there. A block inside the body starts at that column, not at column 0.
- **Put a block's keyword at the margin, not after `=`.** Write `r =` on one line, and `when n` on the next line at the margin, with the arms two spaces under it. A pipe into a `seq` works the same way: `a = 500 |>` on one line, then `seq` at the margin.
- **Set a block off with a blank line.** A block that starts on the line after its name gets a blank line before it. A `select` also gets blank lines around each case, and the `else` case counts as a case. An `else` of a `when` or `seq` is not set off by a blank line before it, so it stays with its keyword.

```moxie
n = 2

r =
  when n
    1 -> 2
  else 3

println(r)
```

```moxie
fn is_big(n Int) Bool
  n > 100

fn halve(n Int) Int
  n / 2

fn neg(n Int) Int
  0 - n

a = 500 |>
seq
  is_big -> halve()
else neg()

println(a)
```

## Collections and tuples

- Put a collection or tuple constructor on its own line under the name, and its elements or fields two spaces deeper. The elements then belong to the constructor, and the whole value stays near the left margin:

```moxie
primes =
  List
    2
    3
    5
config =
  Config
    host: "localhost"
    port: 80
```

- Don't put the constructor on the name's line with the elements below it, as in `primes = List`. The elements then seem to hang after a type name, and it is not clear which value they belong to.
- A short collection can stay on one line: `List(1, 2, 3)`.

## Names

- Functions, variables, and fields are `lower_snake_case`. Types and enum cases start with a capital letter.
- Name a function for what it returns when it is pure (`total`, `letter`), and for what it does when it has an effect (`print_report`, `save_roster`).

## Functions

- Give every function a return type, and write `Unit` for one that returns nothing. The compiler requires it, and the signature then reads as a sentence.
- Write the types of the parameters. They are the documentation that the body can't give.
- Keep a function short enough to read without scrolling. When a block grows a second job, give the second job a name.
- Use the one-line form when the body is one expression: `fn double(x Int) Int = x * 2`.
- Update with `+=`, `-=`, and `++` rather than `x = x + 1`. A rebinding inside a loop does not leave the loop, so accumulate with a stream terminal such as `reduce` or `sum`, or break out with a value.

## Lambdas

A lambda is a function with no name, written `(params) -> body`, with a space on each side of the arrow. It is meant to be small, and it is pure. When the body needs an effect, write an anonymous `fn`, which may print, park, or touch a channel, a file, a socket, or SQL. It is declared like a named function with the name left out, `fn (line String) Unit`, with the body indented below, and it has no arrow: only lambdas use `->` in their declaration. The `fn` in front is the signal that something happens.

- **Keep it to one expression, or a few lines.** Past that, declare a function with `fn` and give it a name. A name is documentation.
- **Anything with an effect is written with `fn`.** Bind the anonymous `fn` on its own line, then pass it by name (`reader = fn () String`, body indented, then `with_stdin(text, reader)`), because a block can't sit inside a call's parentheses. When the body is used more than once, or is long enough to deserve a name, declare a function: `transaction(conn, move_funds(_, from_id, to_id, amount))`, with a partial call filling in the rest.
- **Use `_` for the shortest cases.** `xs |> map(_ * 2)` is clearer than `xs |> map((x) -> x * 2)`. Once the body needs the value twice, or a name would help, write the lambda.
- **Use a partial call instead of a lambda that only forwards.** `log("ERROR", _)` beats `(m) -> log("ERROR", m)`.
- **Put the lambda after the call when it is the last argument and the body is longer than a few words:**

  ```
  total = scores
    |> filter()(s) -> s >= 60
    |> sum()
  ```

  Inside the argument list, a short lambda reads fine: `filter((s) -> s >= 60)`.
- **Spread a pair instead of destructuring it.** `zip(xs, ys) |> map((x, y) -> x * y)` needs one pair of parentheses. A tuple pattern, `((x, y)) -> ...`, is legal, but it stacks parentheses, and a nested one such as `(((x, y), z)) -> ...` is hard to read. Past one level of nesting, bind a named lambda with one parameter and take the tuple apart in its body: `sum3 (((Int, Int), Int)) -> Int = (p) ->` and an indented body, then `((a, b), c) = p` on the next line. The name documents it, and no parentheses stack.
- **Bind a lambda with a typed name:** `add (Int, Int) -> Int = (a, b) -> a + b`. The type on the name gives the lambda its types, so the lambda writes none. If it needs to call itself or be generic, it is a function, so use `fn`.
- **Keep a lambda inside brackets in a header.** A lambda body runs to the end of the line, so in a one-line `if` write `if any((x) -> x > 2, xs) then ...`, with the lambda inside the call, and not a bare lambda before `then`.

## Pipelines

- One stage per line once a pipeline passes about two stages, each line starting with `|>`.
- Name the stage when it has a meaning of its own: `filter(is_pass)` reads better than a lambda that spells out `s >= 60`, if `is_pass` is used more than once or the rule deserves a name.
- A same-line lambda body runs to the end of the line, so a `|>` after it joins the body. Put each stage on its own line, as above.

## Choices

- **Write `else` for the catch-all arm, not `_ ->`.** It is the last arm of a `when`, of a `select`, and of a `seq`, and it never takes `->`: `else "big"`, and in a `select` just `else println("nothing")`, with no `case`. Keep `_` for what it is a pattern for, such as `(_, v)` or `Some(_)`. A catch-all that is the whole `when` (nothing else to match) is usually an `if`.
- **Change several fields with `update`, and end each line with a comma.** `base.update` takes `field: value` lines, and the comma comes after every line but the last, as in a constructor call. Write `&` for the field's current value (`retries: & * 2`) instead of repeating the name. A nested tuple takes an indented block of its own.
- **Give a closure a `with` type only when it has to be stored.** A function type written `(Int) -> Int with (Int)` holds closures that capture one `Int`, and is needed in a tuple field, a channel or a collection in moxie. Everywhere else, `(Int) -> Int` accepts any closure.
- **Start with a field; reach for a `property` when a read or write needs code.** A caller can't tell them apart, so changing a field into a property later breaks nobody. Use a field delegate (`delegate as Percent`) when one rule belongs to many fields, and a property when the rule is for one field or needs the others. Give a computed property a `get ->` that is a short expression, mark a setter `priv set` when only the type's own methods should write, and use `lazy` for a pure value that costs something to compute. Share changing state through an Atom with `on_change`, not through a mutable static (there isn't one).
- **Return a pair as a bare `a, b`.** A function that ends with `lo, hi` (or `return lo, hi`) gives the tuple, matching `lo, hi = f()` at the call. Name the fields in the result type when the pair is not obvious: `(lo Int, hi Int)`.
- **Leave early, and keep the main path at the left margin.** Check the unusual cases first and exit: `return Err(...) if bad`, or a one-line `if not (v is Int) then return 0`. What follows then reads straight down with no nesting, and the compiler knows what the test established (a union tested with `is` is narrowed for the rest of the block). A condition too long for the line goes on its own indented `if` line under the action.
- **Write a range as a chain.** `0 <= x <= 100`, not `x >= 0 and x <= 100`; `a == b == c` for all equal. Don't chain a comparison with a bare Bool (`(a < b) == flag` needs its parentheses), and write `a ~= b and b ~= c` rather than `a ~= b ~= c`.
- **Test a union before you use it.** Say which member it is with `is` or a `when`, and bind a collection element to a name before testing it if the test is more than one line.

## Errors

- Handle a `Result` with `?` when the caller can't do anything useful, and with `when` when it can.
- Discard a result on purpose with `\`, so the next reader knows it was deliberate. A `Result` dropped as a statement is a compiler warning for this reason.
- Read outside data (JSON, config) into a `Dyn` with the `json` package, then take what you need with `field` and `as_int`, `as_text` and friends, and build your own tuple from it straight away. Every lookup gives a `Result`, so a missing or wrong-kind value is an `Err`, not an abort.
- Use assertions and aborts for bugs, never for expected failures such as a missing file or bad input.

## Fibers and channels

- A fiber that does real work is a named function, declared with `fn` (with `fiber[n]` when its count needs a limit). Start it with `go name(args)`.
- Keep an inline `go fn (...)` to a few lines. It is for glue, such as handing a value to a channel.
- Declare each channel's size on purpose. The size is how many values may wait, and so how far a producer can run ahead of its consumer.

## Memory

- **moxie** has fixed capacities. Write the size where the program needs one (`List[Int][100]`), and let a declaration's own value give it where it can. Read the pool report that `moxie pools` prints before you raise a limit.
- **With GC on**, there are no sizes to write. The manifest does have `[memory] heap`, and a program that matters should set it, so a runaway program fails with a message and not with a slow machine.

## Comments and documentation

- Comment why, not what. A comment that repeats the code goes stale.
- Put a `///` comment on every exported function. Its examples are checked, so they can't drift from the code.
- Start a file with `//!` that says what the file is for.
