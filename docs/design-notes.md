---
layout: default
title: "Design notes moxie"
toc: true
---
# DESIGN NOTES MOXIE

Entries marked **GC off** or **GC on** apply to that mode only. Unmarked entries apply to both.

The decisions behind the language, kept by date. They are a record of what was decided and when, and the wording of an early note may be older than the language: the [Spec](spec.html) is the reference for what moxie does now.

## Decisions recorded on 2026-10-31 and 2026-11-01 (GC on)

- **GC on:** One shared heap, collected by a generational collector that works in bounded slices at safe points.
- **GC on:** `List`, `Dict`, and `Set` are persistent (O(log n) lookups and updates), and `Array` updates copy.
- **GC on:** Running out of heap ends the program.
- **GC on:** Dead names hold nothing: the collector counts a local only until its last use.
- **GC on:** A channel's capacity is declared and may be any `Int` expression, and `#unbounded` is the explicit unbounded form.
- **GC on:** `go` waits (and `try_go` fails with NO_SLOT) only when a declared fiber cap is full, and `[fibers] limit` is an optional default cap.
- **GC on:** `put` returns the updated Dict, as the function form of `d(k) = v`.
- **GC on:** Atoms and channel elements take any value that is not a resource. `go` arguments are copied in both modes, so a fiber never shares a value with its parent.
- **GC on:** a planned allocation report (`moxie build --report`) is not in the reference interpreter yet, and the manifest has a `[memory]` table with `heap` and `slice`.
- **GC on:** The collector's generation sizes belong to the runtime, there is one young generation for the whole heap, and there is no multi-core scheduling, per-fiber young generation, or per-fiber heap cap.
- **GC on:** The allocation report has a static part (allocation sites by kind) and an optional run-time part (`moxie run --profile`).
- **GC on:** The prelude gets `take_last(n)` and `Ring[T](n)` for bounded history.

## Decisions recorded on 2026-11-01

- String slices count bytes, and a cut inside a multi-byte character aborts.
- `return` inside a lambda leaves the lambda.
- `clone` stays out of loops, as a starting rule.
- In partial type application the hole is the first type argument (`Result[_, E]`).
- Enum cases print with their type name (`Shape.Circle(10)`).
- `<$>` and `<*>` sit in the comparison precedence tier, so mixed chains are parenthesized.
- An impl that overrides a default method replaces it wholesale.

## Decisions recorded on 2026-11-02

- The prelude gets `distinct`, `intersperse`, `flatten`, `min_by`, `max_by`, `span`, and `split_at`, and `zip_with`, `reduce_right`, and `cycle` are settled.
- A function clause may carry an `if` guard, and `tailrec fn` makes a non-tail self-call an error.
- Doctests are designed in outline, and `moxie fmt` has its layout and spacing rules built (section 22).
- `moxie doc` generates documentation from `///` comments, including each item's contract and inferred effects (section 22).
- Contracts are designed in outline (section 9c): `where` on parameters and results of free functions, extension functions, and interface members, `invariant` on tuples, checked in debug builds and `moxie test`.
- An abort in any fiber ends the program, so moxie has no supervisors, links, or restarts. A test block's abort fails only that test.
- Multi-core scheduling is ruled out, since moxie's freedom from data races depends on one fiber running at a time.
- Contracts: a postcondition sees a `ref` parameter's final value only, the release key is `keep_in_release`, an `impl` adding contracts is a compile error, and a failing constant precondition is a compile error.
- Active patterns (`pattern fn`) and units of measure were dropped at first and are now in the language. `NonEmpty` is added to the prelude, and binary patterns are sketched in section 8.
- `moxie doc` marks an effect as declared (a promise to callers) or inferred (not promised), and `--check` warns about an exported function with no effect declaration.
- `curry(f)` works for any number of parameters, and `uncurry[n](g)` is its inverse with the count written in brackets; each is a compiler-known function with its own typing rule, so no parameter packs are needed (section 11).
- Foreign functions (section 19a): a `foreign "lib"` block of body-less declarations with required, trusted effect declarations; scalars, tuples of scalars, byte arrays as pointer and length, `ref` out-parameters, and opaque handles as resources cross the boundary; callbacks only for the length of a call; `parks` calls run on an OS helper thread; only a package with `[native]` may declare them; `moxie bindgen` generates the declarations.
- `[native]` read (2026-11-04, section 19a): `libs` limits the libraries a package may name and `paths` are searched first; a manifest with no `[native]` refuses `foreign` in its package, and a missing manifest does not.
- FFI handles (2026-11-03): `handle Name closes fn` inside a `foreign` block declares an opaque C pointer as a move-only resource. A function returning one is declared `Result[H, Error]` (NULL is `Err(MISSING)`) or plain `H` (NULL aborts). The closing function consumes the handle (later use is a compile error); a handle left open is closed when the program ends. `moxie bindgen` declares handles and finds the closing function by name or from `[handles.NAME] closes` in `bindgen.toml`. Out-parameter handles, the pool tally, and callbacks remain open.
- Standard input and output (2026-11-03, section 19b): `stdin`, `stdout`, `stderr` are borrowed runtime-owned values (never moved or closed); `print`/`println` take an optional stream first; `eprint`/`eprintln`, `flush`; `read_line()` (Result, `CLOSED` at end of input), `read_all()`, `stdin_lines()` are `parks`; UTF-8 only with a new reserved code `BAD_ENCODING`; `with_stdin(text, f)` for tests. Stdin is ambient (permissions parked); binary I/O is undesigned.
- Files and sockets (2026-11-03, section 19c): one resource type `Io` for files, sockets, and the standard streams; `open_file(path, mode)` with prelude enum `FileMode` (`ReadOnly`, `Create`, `Append`, `ReadWrite`), `read_file`/`write_file`, `connect`, `listen`/`accept`; new reserved codes `NOT_FOUND`, `DENIED`, `IO_ERROR`; ambient for now with capabilities left to the permissions design; paths are `/`-separated UTF-8 strings. Moxie assumes no particular operating system (section 1).
- Program arguments (2026-11-03, section 20): arguments stay plain `String`s converted with `read[T]`; typed argument parsing and flag parsing are left to packages, not the language.
- FFI callbacks (2026-11-03): a function-typed parameter of a foreign function is a C callback, valid for the length of the call; the callee runs inline, so such a function cannot be `parks` and the callback must not park; an abort in a callback ends the program when the call returns; no user-data pointer is needed because closures carry context; `moxie bindgen` declares callbacks of plain values. Buffers, user data, and callbacks that C keeps are open.
- FFI callback buffers and user data (2026-11-03): in a callback's function type, `Array[Byte]` followed by an integer type is C's (pointer, length) pair and arrives as one read-only array; `UserData` is C's `void *` user-data argument (hidden from the moxie function, and declared `ud UserData` and omitted by the caller on the foreign function). Callbacks that C keeps, and callbacks that take other pointers, remain open.
- `moxie bindgen --wrap` (2026-11-03): writes `wrappers.mxi` with a default exported wrapper per declared function: `String` for `CString`, library prefix removed from the name, callback types without `UserData` and lengths, and `Result` for an int status (0 is success) with out-parameters. Guesses are listed in the report and corrected in `bindgen.toml` (`returns`, `outs`).
- `bindgen.toml` format (2026-11-03): top-level `lib`; `[functions.NAME]` with `effects`, `skip`, `pair`, `returns`, `outs`, `rename`; `[handles.TYPE]` with `closes`. The file is validated on every run (unknown keys and bad values are errors with a suggestion; entries that match nothing are warnings).
- Callbacks that C keeps (2026-11-03): a parameter `cb Events[T]` takes the write end of a channel (`move tx`); each C call is copied into a message on it, so moxie code never runs on a foreign thread. The callback must return nothing; a full channel drops events (counted and reported at exit); the registration lasts for the rest of the program; waiting fibers are not a deadlock while one exists. `bindgen.toml` gets `keeps = ["cb"]`.
- FFI handle out-parameters (2026-11-03): a `ref` parameter of handle type is a C `H **` that the call fills in and the caller does not supply. The declared result `Result[H, Error]` means C returns an int status (0 is success, other values become the error code, and any handle C left is closed); a plain `H` result ignores C's own result and aborts on NULL. `moxie bindgen` declares `T **` to an opaque type this way.
- **GC off:** Pool tally for files, sockets, and handles (2026-11-03, section 19): `Io`, `Listener`, and each foreign handle type are tallied like connections, one creation per call to `open_file`, `connect`, `listen`, `accept`, or a handle-returning foreign function. The compiler's static tally has a first version (see the next entry); `moxie --pools run FILE` prints the most of each kind that were open at once (files, sockets, listeners, handles, connections, channels, futures, timers, atoms), which the static tally must cover.
- OS helper threads (2026-11-03): reads, `connect`, `accept`, and `parks` foreign functions run on an OS helper thread while their fiber parks; moxie code stays on one thread; while calls are in flight, sleepers and timers run in real time up to the next due one (2026-11-05; before that, virtual time waited for every in-flight call, so a timeout fiber could not fire during a wait).
- Lambdas without `fn` (2026-11-04, section 9): a function with no name is a lambda whatever its size, written `(params) -> body`; `fn (params) = body` is the anonymous function that may have effects (an inline fiber is one). A lambda is a value bound with `=` and a typed name (`add (Int, Int) -> Int = (a, b) -> a + b`), cannot recurse, is not generic, is pure, has no immediately-called form, and takes a builder receiver from its expected type (no `fn Config.()` literal).
- Return type required (2026-11-04, section 9): the checker reports a function with no return type (write `Unit` for none); later clauses of a function take the first clause's. The reference interpreter had accepted and inferred it.
- Parameter types required (2026-11-04, section 9): the checker reports a plain-name parameter of a named function with no type; later clauses take the first clause's, and lambdas keep inferring theirs from context.
- **GC off:** Pool sizes in the budget (2026-11-04, section 3a): `[program] memory` counts the slots of the pools as well as the fibers, with slot sizes by kind and layout sizes for values; a pool whose size is not known cannot be budgeted; the `strings` and `temps` split is still open.
- `moxie fmt` line width (2026-11-04): a line over 80 columns is broken one bracket group at a time, one item to a line, with the closing bracket on its own line and no comma added or removed; lines with a comment are left alone.
- Effects and permission needs across packages (2026-11-03): calls into imported packages (qualified, imported by name, or UFCS `x.f()` to an impl method) carry the callee's effects and needs; a package's top level counts for needs; per-package ceilings are still checked file by file.
- **GC off:** The pool header at start (2026-11-03, section 3a): `--header=FILE` or `[pools] header`; a hash of the tokens of the program and its packages catches a stale header; the tally follows package calls, package top levels, and fibers started through helper functions; `[program] memory` is a total budget checked as fibers x (`memory` + `stack`); pools and the fiber count are held to the header's numbers. Pool sizes and the `strings`/`temps` split are not in the budget.
- TLS (2026-11-03, section 19c): `connect_tls(host, port[, ca: path])` and `listen_tls(port, cert, key)` over the same `Io` and `Listener`; the certificate and name are always checked; no options for versions, ciphers, or client certificates.
- UDP (2026-11-04, section 19c): a `Udp` resource with `bind_udp`, `send_to`, and `receive` (a `Packet` of host, port, and bytes, with an optional `timeout:`); one datagram per call, no connection, no `select` arm; permissions are `net.listen` for the bind and `net.connect` for each send; it counts as an `Io` socket in the pool tally.
- Directories and paths (2026-11-03, section 19c): `list_dir`, `file_info` (`FileInfo`), `path_exists`, `make_dir`, `remove_file`, `remove_dir`, `rename_path`, and the text-only `path_join`, `path_parent`, `path_name`, `path_stem`, `path_ext`. Named with a `path_` or verb prefix so that they do not take common names like `exists` or `remove`. A `Path` type, recursive operations, links, and times are left out.
- Per-package permissions (2026-11-03): `[permissions.packages.NAME]` tables are ceilings on code written in that package, checked by the package a call is written in, with a compile-time check of the whole package. Packages without a table are unchanged. A package that calls another package is checked in its own file; what a package gets by calling a package with a wider ceiling is not tracked.
- `moxie fmt` (2026-11-03): indentation, blank lines, trailing spaces, final newline, operator and comma spacing, and blank lines before top-level declarations, with token, parse-tree, and idempotence checks before writing; long lines are broken at 80 columns (2026-11-04).
- Bin building and coverage (2026-11-03): `Bin(value: kind, *)` as an expression builds an `Array[Byte]` (a value out of range aborts); a `when` of only `Bin` arms is checked by byte length, and arms with a literal, a guard, or a field-sized `bytes(n)` earn no credit.
- Language gaps (2026-11-03): (1) a call whose arguments are all constants and that fails a precondition is a compile error (the constants may be numbers, text, and booleans, with arithmetic, comparisons, `and`, `or`, `not`); (2) `curry(f)` is rejected at compile time when `f` has fewer than two parameters or a `ref`, `lazy`, `using`, or variadic parameter, `curryN` when `f` does not have N, `uncurry[n]` when n is not a constant of 2 or more or `g` has other than one parameter, and a call of `curry(f)(...)` or `uncurry[n](g)(...)` with the wrong number of arguments; (3) binary patterns `Bin(...)` are implemented for matching (section 8).
- **GC off:** The closing rule (2026-11-03, section 19): a closable resource that is bound to a name and released in the same scope counts once in a loop or recursion; a kept resource, and any atom, channel, timer, or future, created in a loop or recursion is a compile error because the pool cannot be sized. moxie with GC on has no pools, so the rule does not apply there.
- **GC off:** Fiber limits and the pool header (2026-11-03, sections 13 and 19): `fiber[n] fn` is parsed, the entry package's `[fibers] limit` (validated, with `[pools]`) is the default, and `go` waits (and `try_go` returns NO_SLOT) when all of a function's slots are alive. The tally multiplies what a fiber function creates by its limit, counts the fibers it starts from their own limits, and reports the largest possible fiber count (the entry fiber plus every limit). A fiber function with no limit anywhere has an unknown multiplier: its resources print with a plus sign and a warning. `moxie pools FILE --header OUT` writes the pool header as JSON (counts per kind, null where unknown; fibers per function; the largest fiber count), which a runtime reads at startup.
- **GC off:** Splitting a fiber's memory (2026-11-04, section 3a): `[fibers]` takes `strings` and `temps` as a division of `memory`; the budget message shows the split; the interpreter does not enforce either space.
- Property tests (2026-11-04, section 22): `forall name Type, ...` inside `test` runs its body for 100 generated cases from a fixed seed (`moxie test --cases N --seed N`), shrinks a failing input, and reports the case, the seed, and the smaller input. Generators exist for the number types, `Bool`, `Char`, `String`, `List`, `Array`, tuples, declared tuples, and enums; the body must be pure; a type implements `Generatable` (`static fn generate(g Gen) Self`, optional `fn shrink`) to control how its values are made, with `gen_int`, `gen_bool`, `gen_pick`, and `sample[T]` to build them.
- The system (2026-11-04, section 19e): `now` and `monotonic` (a `Duration`, with `nanos`, `millis`, `seconds` to convert out), `random`, `random_int`, `random_bytes`, `seeded`, `exit`, `signals` (a channel of `#interrupt`, `#terminate`, `#hangup`), `cwd`, `home_dir`, `temp_dir`, `hostname`, `os_name`, `is_terminal`, `terminal_size`, `lookup_host`, `make_temp_file`, and `make_temp_dir`. Effect inference gains a third effect, uses the system. File watching is not designed.
- Platforms (2026-11-04, section 19e): `moxie --platform=browser` (and Try moxie) grants no network or ffi and refuses `signals` at check time; `os_name()` is `"browser"` there. Other platforms are not designed.
- Running other programs (2026-11-04, section 19e): `run_command` (to the end, with `stdin:`, `env:`, `cwd:`, `timeout:`) and `spawn` with `child_stdin`, `child_stdout`, `wait_child`, `kill_child`, behind a new permission kind `process` (`--allow-run`). There is no shell. Pseudo-terminals, process groups, and signals to a child other than kill are not designed.
- Dates and times (2026-11-04, section 19e): `DateTime` (no zone, defaults for the time fields), `to_utc`, `to_local`, `to_zone`, `to_instant`, `iso`, `format_time`, `parse_time`, `parse_iso`, `weekday`, `day_of_year`, and `days_in_month`. A `DateTime` has no zone and no arithmetic of its own; durations of days are 24 hours. Calendars other than the Gregorian, leap seconds, and time zone offsets in `parse_iso` are not designed.
- Unix sockets and named pipes (2026-11-05, section 19c): `listen_unix(path)` and `connect_unix(path)` reuse `Listener` and `Io`; `make_fifo(path)` and `open_file` on it give a named pipe. They need `fs.write` on the path. No anonymous in-process pipe: channels are for fibers and pipes are for processes, a pipe between two fibers could hang the whole program when full, and a spawned program's pipes already exist (`child_stdin`, `child_stdout`).
- Watching files (2026-11-05, section 19c): `watch(path)` returns a channel of `FileChange(path, kind)` with `#created`, `#modified`, `#deleted`. A polling thread (every 100 ms) keeps it portable and needs no library; the cost is that changes arrive in batches and two writes inside one tick may report once. One level deep for a directory. Needs `fs.read`. Reasoning: a build loop or a reload-on-save tool is the usual need, and a channel is how moxie already hands outside events to fibers (`signals`).
- Raw terminal input (2026-11-04, section 19e): `raw_terminal()` returns `Result[Terminal, Error]` (`MISSING` when standard input is not a terminal or the platform is the browser), `read_key(t)` returns `Result[Key, Error]`, and `Key` is a prelude enum (`Typed`, `Ctrl`, `Alt`, `Fn`, the named keys, `Other`). Raw means no echo, no line editing, and Ctrl-C and Ctrl-Z as keys; output processing is left alone. The terminal is restored by `close`, by exit, and by an abort; one `Terminal` at a time; needs `stdin`. Reasoning: a program that wants single keys (a menu, a game, a pager) should not need a library or a shell `stty`, and giving up the signal keys is the point of raw mode, so `signals()` is the way to still hear a kill.
- **GC off:** Static pool tally, first version (2026-11-03, section 19): `moxie pools FILE` counts the creation sites of each counted resource (Atom, Chan, Timer, Future, Connection, files, sockets, listeners, foreign handles) through the call graph. A count is exact (a true upper bound) when no site is in a loop, a comprehension, a daemon, or a recursive function and none is reached from `go`; otherwise it is printed as `N+` with the reason, because the number of runs of a site is not known statically, and `moxie --pools run` supplies the evidence. `--pools run` prints both reports and warns if an observed peak exceeds an exact count. The refusal of unbounded creation is the closing rule (a later entry); fibers and the header are the fiber multiplier entry.
- Permissions (2026-11-03, section 19d): kinds `fs.read`, `fs.write`, `net.connect`, `net.listen`, `ffi`, `stdin`, `env`, granted in `Moxie.toml` `[permissions]` or by `--allow-*` / `--deny-all` flags (flags replace the manifest). A program with neither is unrestricted; a `[permissions]` table restricts it. A denied call returns `Err(DENIED)`; an ungranted native library stops the program before it runs. The compiler follows the kinds through calls like effects and reports a kind that nothing grants. Paths are checked after resolving `..` and symbolic links. Per-package ceilings are in the Packages bullet of section 19d.
- Arrays of numbers and `Ptr[T]` (2026-11-03, section 19a): `Array[T]` of any number type crosses the boundary like `Array[Byte]` (copied in, `ref` copied back, `n UInt = len(a)` for the length), `size UInt = size_of(a)` gives the element size, and in a callback type `Array[T]` plus a length is one array while `Ptr[T]` is a `const T *` received as the value. `qsort` can be declared. `moxie bindgen` maps a number pointer followed by a length to an array.
- Handler callbacks (2026-11-03, section 19a): `cb Handler[F]` is a callback that C keeps and that must answer. On the scheduler's thread it runs at once; on a foreign thread it runs in a fiber of its own, which may park, while the C thread waits. A foreign function that waits for such a thread must be `parks`. `keeps` in `bindgen.toml` gives a `Handler` when the callback returns a value.
- Effect inference follows a call-site rule for function parameters (section 14).
- `trace(msg)` is added: a debug message to the error stream, exempt from effects and removed in release builds.
- A function may declare its effects (`pure`, `prints`, `parks`, `impure`); a declaration must agree with the inferred effects both ways, and on a bodyless interface member or forward declaration it is an upper bound for the impls (section 14).

## Decisions recorded on 2026-11-05

- `Secret[T]` wraps a value so that showing or printing it gives `Secret(***)`; `secret`, `reveal`, and `secret_eq` are the way in and out, and comparing with `==` is an error.
- `graphemes(s)` streams the user-perceived characters of a string, and `grapheme_count(s)` counts them; `len` still counts bytes.
- A Dict key larger than 64 bytes draws a warning; `key_warning` under `[program]` in `Moxie.toml` changes the limit.
- A type function (section 9a) that needs more than 64 reductions in one use is an error; `type_fuel` under `[program]` in `Moxie.toml` changes the limit (a whole number, 1 or more).
- Memoization is a documented recipe, not a prelude function.
- `Locale` carries separators, date order, 24-hour choice, and day and month names; `format_time` and `parse_time` read the one in scope or one passed as a third argument; `%x` and `%X` write the locale's date and time.
- The checker covers generics in part: operator bounds in the body, one type per parameter in a call, and type-argument counts.
- `go` moves its resource arguments; a second fiber needs `clone`.
- `moxie doc` turns `[`name`]` into a link to the item, within a page and across the pages of one run.
- Type lambdas `[A] -> T` (2026-11-05, section 9a): anonymous or named by a generic alias, first or higher order, applied by substitution. Type-level programming (type functions with `when` arms, recursion, and tuple patterns with `...T`) was built on 2026-11-06, as `TYPE-LEVEL.md` records; the spec's *Type functions* section describes it. Variance annotations and default type parameters are not in the language.

## Decisions recorded on 2026-11-26 (draft)

*Implemented on fp-primer: the free style, the `;` rule, and the removal of `!`. Everything under "Proposed" is not built or in the spec yet.*

- **Free style.** Inside `( ... )`, one item per line with no commas is allowed for parameters, arguments, constructors, and local-name lists. A line break ends an item when the item is complete and the next line starts a new one. A line starting with an operator, a keyword, a `.` method name, or `-` followed by a space continues the line above. A line starting with `-` directly followed by its operand starts a new item (`-b`). The open-tuple marker `...` starts a new item. The strict style (commas) is unchanged, and the two may mix in one call. Brackets `[ ]` and braces `{ }` have no free style.
- **Formatting.** `moxie fmt` keeps the form each call was written in and never converts one to the other. In a free call, a continuation line is indented two spaces inside the line that opens the call, and a closing `)` lines up with that line. A mixed call stays mixed.
- **Statements.** `;` may join statements anywhere inside a block. A one-line `then`, `do`, or `else` body, lambda, or arm takes one statement, so a `;` after it is an error.
- **Negation.** `!` is not a token. `not` is the only negation.

**Proposed: formatting.** Interpolation keeps one mechanism, `${expr}`. Formatting is a pipe of named steps, with no spec language inside the string:

    "${price |> fixed(2) |> pad_left(8)} | ${name |> pad_right(5)}"

The helpers are ordinary typed prelude functions. The existing `${expr:spec}` and `fmt` forms stay valid, so spec style and pipe style work side by side. Whether the old forms are marked deprecated is open.

**Proposed: grouping.** `Locale` gets a group-size field: `(3)` for thousands, and `(3, 2)` for Indian grouping, where the last size repeats. `1234567` formats as `1,234,567` under `Locale.EN_US` and `12,34,567` under `Locale.en_in`.

**Proposed: currency.** A currency is named in source by its ISO 4217 code, as in `|> money("USD")` and `|> money("INR")`. The code is the only identifier. `Locale` holds a table from code to display symbol: `$` for `USD` under `Locale.EN_US`, and `₹` for `INR` under `Locale.en_in`. Where a symbol would be ambiguous, the locale shows a prefixed form such as `CA$`, or the code itself. Symbols are display only and never identify a currency.

**Decided (2026-11-26).**

- **`money` is a type with arithmetic.** A `Money` value holds an exact `Decimal` amount and its ISO code. `+` and `-` work only between two values with the same code, and a mix is a compile error when both codes are literals and an `Err` otherwise. `*` and `/` take a `Decimal` or `Int` factor. Comparisons follow the same rule as `+`. Arithmetic is exact; nothing rounds until display or an explicit `round_to`.
- **Rounding.** Display rounds to the currency's minor units (2 for `USD`, `INR`, and `EUR`; 0 for `JPY`). A stored value is rounded only when the program asks.
- **Helper names.** `fixed(x, places)`, `pad_left(s, width)`, `pad_right(s, width)`, `percent(x, places)`, `money(code)`. They use the spec's existing verbs and take no spec strings.
- **`fmt` templates and `${expr:spec}`.** Not deprecated, and both stay valid. Pipe style is an addition; it is not the preferred form for simple values, which stay in spec style.
- **Placement.** Each `Locale` records whether the symbol goes before the amount and whether a space separates them. `Locale.EN_US` puts `$` before with no space, `Locale.DE_DE` puts `€` after with a space (`1.234,50 €`), and so on.


**Decided (2026-11-26, later).** The multi-line strict style is removed: a call or parameter list that runs over several lines takes one item per line, with no commas (the lexer reports it). One-line lists keep their commas. The spec's function descriptions use strict style for one or two parameters and free style for three or more. Pipelines stay strict style. Multi-line `[ ]` lists still use commas, which is open.

**Decided (2026-11-26, later still).** Square brackets `[ ]` hold type parameters and type arguments, never values (`[1, 2]` is an error). A multi-line `[ ]` list is free style, as `( )` is. If any part of a declaration or call runs over several lines, every bracket group in it is free style; one line keeps strict style throughout. Not yet enforced by the lexer.

## Shape matching (draft, 2026-12-01)

**Today.** A `shape` is a structural interface. A tuple or enum satisfies it when it has every method and property the shape names, with the same parameter and result types, and no `impl` is written (`tests/run_shapes.py`). Built-in types don't satisfy a shape at all, even when they have the method: `String` and `Int` fail `shape Showy` with `fn show(self) String`, and `List` fails `shape Sized` with `fn size(self) Int`, because `len` is a function, not a method.

**Bug found while writing this note.** A shape with a type parameter is accepted by a built-in generic type whose method has a different result type. `shape Firsty[T]` with `fn first(self) T` accepts `List(4, 5)` as `Firsty[Int]`, but the prelude declares `first[T, E](xs Collection[T]) Result[T, E]`. A function declared to return `Int` then returns `Ok(4)` at run time. The checker has to compare the result type after the type arguments are substituted, exactly as it does for a user type. This is to be fixed before any of the proposals below.

**Decided (2026-12-01, item 6): built-in types match shapes through the prelude.** The prelude's functions are the built-in methods. A built-in type has the method `m` when a prelude function named `m` takes the type as its receiver (the first or last parameter, as `sigs.py` records it), and its other parameters and result are exactly `m`'s after substitution. A receiver is `Collection` for a list, array or stream, and the type itself otherwise. So `len` (prelude `len(String) Int` and `len(Collection[T]) Int`) satisfies `shape Sized` with `fn len(self) Int`, and a prelude change can change which programs satisfy a shape. A prelude function whose type parameters appear outside the receiver does not match (`first` gives `Result[T, E]`, so `shape Firsty[T]` is rejected). `tests/run_prelude_shapes.py` is the golden record of which built-in values satisfy which probe shapes; a change to it is a decision.

**Proposed: shape type parameters in compound types.** A shape's type parameters are solved from the type being checked. `shape Firsty[T]` against `List[Int]` binds `T` to the element type and then compares the method's result with `T`, with no unification leniency. The same rule applies to `Array[Int]` and to `Dict[K, V]`, where the shape's type arguments follow the type's own parameter order. A shape whose parameter is itself a shape (a shape of shapes) is out of scope for now.

**Decided (2026-12-01): a shape and an explicit impl of the same shape are an error.** A type that satisfies a shape by its own methods and also has `impl Shape for T` gets a compile error that names both, so the impl's methods can't be silently ignored. `derive_shapes` reports it, and `tests/run_shapes.py` checks it.

**Decided (2026-12-01, item 5): a shape type parameter can bind to a generic instance.** `shape Getter[T]` with `fn get(self) List[Int]` on a user type satisfies `Getter[List[Int]]`, and a bound `G Getter[T]` infers `T = List[Int]` (`tests/run_shapes.py`). For built-in types this has no effect yet: the built-in matcher still rejects shapes with type parameters, because no built-in method binds one.

**Decided and implemented (2026-12-01, item 8): anonymous tuples in union arms.** `tests/run_anonymous.py` records the cases. A union is judged one member at a time: an anonymous tuple converts to the one member it fits, is ambiguous (a compile error naming the members) when it fits several, and is an error when it fits none. A declared tuple accepts no extra fields. An untyped lambda field blocks conversion; typed lambdas and named functions convert. Compile-time checks decide all of this, so the run-time `type error in call` abort stays only as a backstop.

**Open decisions** (not decided; the note records them so the next session doesn't guess):

1. Should a shape match a built-in interface that the checker already knows, such as `Show` (its `show` for `String` and `Int`), or only the methods the prelude declares? The first is more useful; the second is simpler to explain.
2. Should a built-in type with a method of the right name but a different result type be reported as "doesn't implement" (the user-type message), or with a note that the prelude method differs?
3. Should `shape Firsty[T]` be allowed to bind `T` to a type that is itself a generic instance, such as `List[Int]`, or should that be an error until the feature has a use case?
4. Decided with item 6: the built-in table is the prelude, read from `sigs.py`. A change to the prelude can change which programs satisfy a shape, and that is accepted.


## Decisions recorded on 2026-12-30 (GC off)

- **GC off:** A fiber's call frames are bounded before the program runs when the bound can be followed: a call chain with no recursion, and any call of a function value counts the largest top-level function of its arity. A bound over `[fibers] stack` is a compile-time refusal.
- **GC off:** Recursion and calls the bound cannot follow (methods, lambdas of the same arity, nested functions) are counted at run time, as are strings and temps. A static bound for those would need a depth limit or a size model for each value, so they are left to the run-time counters by design.

- **Refined conditions:** The checker refuses a refined value only when its condition can never hold. A value that might fail its condition is checked at run time, and the run time reports the condition. No range prover is planned.

## Decisions recorded on 2026-12-14

- **Atoms take extra arguments.** `swap`, `swap_vals`, `try_swap`, and `try_swap_vals` take the arguments after the function, and the function is called with the old value first, then those arguments in order. Each extra argument is checked against its own parameter, so mixed types need no tuple. `reset` and `reset_vals` still take one value, as in Clojure.
- **Atom extra-argument functions are declared in the prelude.** `swap`, `swap_vals`, `try_swap`, and `try_swap_vals` are written in moxie in `moxie/mxprelude.py`, with a pack parameter `rest Ps*` that they forward to the update function. Each one reads `@a`, calls the function, and passes the result to the store step `__atom_store`, whose name begins with `__`, a prefix reserved for the language itself (or `__atom_try_store` for the `try_` forms), which checks the validator and fires watchers. The builtin variadic signatures for these four were removed. The checker reads a prelude pack function the way it reads the program's own, and places its copies before the program's declarations. The prelude's nodes carry line 0, so an abort from one of these functions reports the user's call line.
- **Atom operations added.** `compare_and_set(a, expected, new)` stores `new` only if the current value equals `expected`, and returns `true` or `false`. `set_validator(a, f)` installs a validator on an existing atom; the current value must pass it. `get_validator(a)` returns `Some(f)` or `None`. `unset_validator(a)` removes the validator and does nothing else.
- **Watchers are not keyed.** Calling `on_change` again with the same handler adds another watcher, so the handler runs once per registration. Clojure's `add-watch` replaces a watcher with the same key; moxie has no key.
- **Forwarding parameters (accepted, implemented).** A type parameter `Ps*` is a pack of types bound by the call. A parameter `rest Ps*` receives the trailing arguments, each typed by its position. Passing `rest` as the last argument of a call forwards them. The full proposal is in `docs/forwarding-parameters-proposal.md`.
  - A pack parameter is the last parameter, with no fixed parameter after it that has a default. A function has at most one pack.
  - A pack parameter may be passed only as the last argument of a call, only to a function whose type takes exactly the rest of the pack, and at most once on any path.
  - A pack is positional. Lambdas can't declare a pack; an anonymous `fn` can.
  - A pack may be filled from a collection only when every position has the collection's element type. An `Array` of known size and a `List(...)` literal are counted at compile time. A `List` held in a name is counted when the call runs.
  - A recursive pack expansion stops after 64 expansions, and the compiler reports the chain.
  - Pack clauses are tried after fixed-count clauses that match the call. Among pack clauses, the one with the fewest fixed parameters that matches is used.
  - Runtime: a pack is a tuple of its argument values in both GC modes.
  - The atom update builtins become declarations over a hidden store step, with no change in observable behaviour.

## Decisions recorded for GC on (from the moxie with GC on notes)

- **GC on:** Heap limit in the reference interpreter (2026-11-04): `[memory] heap` is enforced by measuring live values against a layout model, and `[memory]` is refused without `--gc`; `slice` is checked but not enforced.
- **GC on:** Fiber caps (2026-11-03, section 13): `fiber[n] fn` is parsed and the entry package's `[fibers] limit` is the default cap; `go` waits (and `try_go` returns NO_SLOT) when all of a function's slots are alive, and a function with no cap always succeeds. Both are checked by the reference interpreter.
- **GC on:** `ListM` is the List `Monad` (a plain `List` is a `Functor` and a pipeline source), and moxie with GC on ships `fp.state`, `fp.reader`, `fp.writer`, `fp.cont` (each the matching transformer over `Identity` with plain results), and `fp.trans` (transformers `StateT`, `ReaderT`, `WriterT`, `ExceptT`, and `ContT` with mtl-style classes `MonadState`, `MonadReader`, `MonadWriter`, `MonadError`, `MonadCont`). A generic `MonadTrans` class stays out (section 12).