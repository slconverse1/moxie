# Compiler branch conventions

- Compiler work lives on `compiler-work`. `main` and `sql-pipes-2` are not changed by it until a merge is chosen.
- Compiler documentation lives in `docs/compiler/`, so it does not overlap with `docs/spec.md`.
- The grammar copy in the specs and the reference-document generation run only on `main`. After each merge, `compiler-work` takes the grammar from `main`, so the copies stay in step.
- Commits moved from `compiler-work` to `main` use `git cherry-pick -x` and carry the trailer `Compiler-Branch: compiler-work`.
- Tests shared with `main` run on `compiler-work` too; their results are written under this branch only.

## Independence from the interpreter

- **Compiler code is kept apart.** The compiler's own modules and tests live in `moxie/wasm/` and `tests/compiler/` on this branch. The interpreter (`moxie/interp.py` and its tests) is left as it is here.
- **Shared front end changes go through `main` first.** The parser, lexer and checker are shared. A change to them is made on `main` and then merged into `compiler-work`, so the interpreter keeps working on its own schedule.
- **The interpreter is not needed to run compiler tests.** Expected outputs come from the interpreter once, as golden files under `tests/compiler/golden/`, and the compiler tests compare against those files.
- **Interpreter bugs found by compiler tests are reported, not fixed here**, unless they block the compiler.

## Target

- **WebAssembly is the only compiler target.** The compiler produces WebAssembly, and the existing spike in `moxie/wasm/` is where that starts.
- **Native code comes from a WebAssembly engine, not from a translator of ours.** An engine such as wasmtime, V8 or another JIT compiles WebAssembly to machine code when a module loads, or ahead of time. The compiler does not change for this.
- **The licence question is about the engine.** Check the engine's licence before choosing it. Translators such as WABT's `wasm2c` are a fallback, and their licences also need checking; this has not been verified.
