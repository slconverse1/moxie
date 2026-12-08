# Compiler branch conventions

- Compiler work lives on `compiler-work`. `main` and `sql-pipes-2` are not changed by it until a merge is chosen.
- Compiler documentation lives in `docs/compiler/`, so it does not overlap with `docs/spec.md`.
- The grammar copy in the specs and the reference-document generation run only on `main`. After each merge, `compiler-work` takes the grammar from `main`, so the copies stay in step.
- Commits moved from `compiler-work` to `main` use `git cherry-pick -x` and carry the trailer `Compiler-Branch: compiler-work`.
- Tests shared with `main` run on `compiler-work` too; their results are written under this branch only.
