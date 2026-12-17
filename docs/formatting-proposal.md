# Blank-line rules for moxie fmt (implemented)

Today `moxie fmt` collapses blank lines: at most two before a top-level line and one before an indented one (`moxie/fmt.py`). These rules add blank lines in specific places. They are implemented in `_blank_lines` and `_split_block_starts` (`moxie/fmt.py`), and tested in `tests/run_fmtblank.py`.

1. **Standalone keyword blocks.** A standalone keyword block is preceded and followed by a blank line. A `do` block that is part of an `if` is not standalone: it is followed by a blank line, and not preceded by one.

2. **`else` in a `when` or `seq`.** An `else` lined up with its `when` or `seq` gets no blank line before it, so it reads as part of its keyword. A blank line follows the `else` body when another statement comes after it.

3. **`else` in a `select`.** The `else` case is a case like the others, so it is preceded and followed by a blank line, and the `select` itself gets a blank line before it when it has an `else`. This is the one exception to rule 2.

4. **Multi-line pattern clauses.** A multi-line pattern clause is preceded and followed by a blank line, except:
   - if it is the first clause, it is followed by a blank line and not preceded by one;
   - if it is the last clause, it is preceded by a blank line and not followed by one.

5. **`select` cases.** A `select` case is preceded and followed by a blank line.

6. **Multi-line `seq` arms.** A multi-line `seq` arm is preceded and followed by a blank line, except:
   - if it is the first arm, it is followed by a blank line and not preceded by one;
   - if it is the last arm, it is preceded by a blank line and not followed by one.

7. **A block that starts on the next line.** When a `when`, `select` or `seq` starts on the line after `name =` (or after `|>`), the statement gets a blank line before it. `name = when ...` is split into `name =` and `when ...` on the next line at the same indent, so the keyword starts at the margin. The first statement under a header gets no blank line before it.

8. **Top-level functions.** A top-level `fn` followed by code that is not a declaration gets a blank line after its body. A signature that breaks onto lines of its own is not counted as a body, and comments are not separated.

Open question: a clause or arm that is both the first and last of its block (the only one) is not covered. Proposed: it gets no blank lines, since it has no neighbour to separate it from.
