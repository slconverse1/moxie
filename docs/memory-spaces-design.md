# Design: compile-time checks for the `strings` and `temps` stacks

Status: design only. The spec's checker-gap list (item 3) says memory spaces are not checked by the reference interpreter. This note says what the compiler must check, so the checks can be built and tested against fixed examples. The rules come from the spec's memory section ([Memory model](../docs/spec.md#s3)) and apply only when GC is off.

## Goal

A program that the rules forbid is a compile-time error, not a run-time surprise. A program the rules allow must run exactly as the rules say. The checks must reject no valid program.

## Classes of values

Each expression gets one class:

- **scalar**: `Int`, `Double`, `Bool`, `Unit`, enums of scalars, and fixed-size tuples of scalars. Lives in the frame. Always safe.
- **readonly**: a string literal or a constant. Lives in the static region. Always safe.
- **handle**: a file, socket, channel, atom, timer, or future. Lives in a pool. Safe to bind and pass, since it is an owned handle.
- **S**: a string built at runtime, or a node of a recursive value. Lives on the fiber's `strings` stack. Reclaimed at the next reset.
- **T**: a temporary from a functional transformation (`collect()`, a comprehension, a `set` copy). Lives on the fiber's `temps` stack. Reclaimed at the next reset.

A composite value takes the least safe class of its parts. A tuple holding an S string is S.

## Where classes come from

- A literal, a constant, or a `readonly` string: readonly or scalar.
- An interpolation, a concatenation, a value from `read`, or a string copied out of an atom with `@`: S.
- A call's result has the class the callee returns. The callee's own frame is gone on return, so a returned S or T value stays valid in the caller until the next reset. The class of a call's result is therefore the class of what the callee returns, and the checker must follow the callee's return expression (or, across packages, its exported signature). If the checker cannot tell, it uses S, the conservative choice.

## Current behaviour (checked 2026-12-27)

Run against the reference interpreter as it is on `dev`:

- C1 is **not** enforced. A passed S value (`next_s = s` inside a loop) runs and prints.
- C2 is already rejected, but as a plain `undefined name` error, not a memory-space error.
- C3 is **not** enforced. The rebinding `acc = acc + "x"` needs `in acc` on the first line of the loop block; with that, `check` passes.
- The spec's `in` rule (line 845): an `in name` block changes an outer name only when its result is handed back with `break` or `else`. So a rebinding with no hand-back leaves the outer name unchanged, which matches `after a`. With the hand-back (`acc = for ... in acc ... break(acc) else acc`), the program prints `got ax`.
- Resolved: the no-hand-back case prints a single newline (`println("")`), which the earlier display had trimmed. There is no bug.
- The `break(value)` example runs and prints `n=0`.

## The checks

### C1: daemon-safe loop entry bindings

A `for` or `daemon` loop passes its entry bindings to the next iteration. A passed value must survive the reset, so it must be scalar, readonly, handle, `Error`, or a closure built before the loop. A value of class S or T bound inside the body, and then passed, is an error. A value of class S or T bound before the loop is fine, because the reset rewinds only to the loop-entry position.

Error message: the name, its class, and the loop. The spec already says the compiler rejects such a value, so this check implements an existing rule.

### C2: unbinding

A name of class S or T bound inside an iteration is unbound at the next reset. Using it after the reset (in the next iteration, or after the loop without an exit value) is an error. A `break(value)` or `else` value is exempt, since no reset happens on that path.

The checker must treat a name bound in the body as local to the body: a use in the body is fine, and a use that reaches the loop's next iteration through a passed binding is C1.

### C3: accumulation by rebinding

A loop may not grow a string or list by rebinding a name it passes on, because the reset reclaims the growth. Implemented for strings in a `daemon` body: `acc = acc + e`, where `acc` was bound before the daemon and is a `String`, is an error. A daemon can't exit with a value, so no value built there can be exempt.

Lists are covered the same way: `xs = xs + e`, where `xs` is a `List` bound before the daemon. A `for` loop (including `for true`) is covered too, for a name copied in by an `in` line: `acc = acc + e` and `acc += e` are errors, unless the loop hands the name out with `break(acc)` or an `else` that gives `acc` (the exit makes no reset, so those are exempt).

This is the check for the spec's "Accumulation" rule under GC off. Under GC on the same rebinding is allowed.

Status of C1 (implemented, `tests/run_strings_space.py`): the checker records a memory class on each variable bound inside a loop (`Var.space`, set by `space_of` in `check_control.py`). A class comes from the expression: an interpolated string or a `+` with an S operand is S, a readonly string is readonly, `.collect()`, `|collect` and a call with a comprehension argument are T, and a name bound inside the loop carries its variable's class. A name bound before the loop has no class, so it passes through untouched, as the spec says. The check runs in GC off only, and a name that the loop hands out through `break(value)` is exempt. A call to a function of this program takes the class of what that function returns (`return_class`: the join of its `return` values and its final expression, with names classed by the assignments in its body; recursion is unknown). A call into another package resolves too: through an import alias (`util.f(...)`) or an imported name (`import names (f) from util`), read from that package's declarations, and nested calls resolve in the package they are written in. Not yet: a call through a function value (a variable or a parameter holding a function, which needs flow analysis at each call site; unknown, so accepted), an `if` expression as a function's result (unknown, so accepted by decision: the checker does not look inside `if`). The builtin `set` is class T (a copy made by `set`, on the `temps` stack), unless the program or a package defines its own `set`. Unknown is accepted, not S: the checker reports only proven violations.

## Defaults for the open points

These are the choices I am making, since the spec does not settle them. Each can be changed in review.

1. **Unknown class is accepted, not S** (decided 2026-12-27, replacing the first draft's default). Treating unknown as S would reject valid programs, such as a call into another package that returns a literal, with no way for the user to satisfy the checker except by restructuring. So the checker reports only a proven violation. A warning for unknown calls is open.
2. **Cross-package calls use the exported signature.** The checker does not look into a package's bodies for classes. A package function's return class comes from a declared annotation where one exists, else S.
3. **Exit values are exempt from C2 only.** C1 and C3 still apply to a loop whose exit value is built in its body, since the exit value is not passed on.
4. **Errors, not warnings.** The spec says the compiler rejects these values, so each check is an error.

## Examples that must pass

```
for i in 0..3
  s = "n=$i"           # S, bound in the body and not passed on: fine
  println(s)
```

```
label = "start"        # readonly, bound before the loop
for i in 0..3
  println("$label $i") # passing a readonly string into the body: fine
```

```
result = for i in 0..3
  s = "n=$i"
  break(s)            # exit value built in the body: exempt from C2 (runs today)
else
  "none"
```

## Examples that must fail

```
acc = ""
daemon
  acc = acc + "x"      # C3: a daemon can't exit with a value, so the grown string is reclaimed
  sleep(1ms)
```

```
name = "a"
for i in 0..3
  name = "n=$i"        # C1: an S string built in the body, rebound to a name bound before the loop
```

```
for i in 0..3
  s = "n=$i"
  _ = s
println(s)             # C2: used after the loop, unbound at the reset
```

## Tests

Each example above becomes a case in `tests/run_memory_spaces.py`: the passing ones must run and print the expected output, and the failing ones must exit with the compile error that names the value and the rule. The existing example suite (`tests/run_learn.py`) must still pass unchanged, which is the check on defaults 1 and 2.

## Out of scope

- GC on. Nothing here applies to it.
- The run-time exhaustion aborts (a `strings` or `temps` stack overflow, a stack overflow). Those stay run-time aborts, as the spec says.
- Changing what a program can express. The checks only reject programs the spec already forbids.
