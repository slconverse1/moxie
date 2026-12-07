# Lesson sources (frozen)

The published guide in `docs/learn` and `docs/gc/learn` is now the source of truth. It holds newer text than these files, for example the pipe syntax in lesson 35 and the expanded transformers lesson 63.

These files are kept as history. `tools/make_learn.py` refuses to run unless given `--from-lessons`, because that would overwrite the docs. `tests/run_learn.py` checks the examples in the docs.
