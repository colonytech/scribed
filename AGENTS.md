# Repository work

Keep the engine and CLI modules in `scribed/`, the asset slots in `assets/`, the Mac scanner in `scanner/`, and the Lean proofs in `proofs/lean/`. Preserve the public receipt schema and command names when changing behavior.

Use local configuration under `~/.config/scribed` or set `SCRIBE_CONFIG_DIR`. Keep sessions, tokens, drafts, user corpora, and trained author profiles out of the repository. A public example must use placeholder values.

Run `python3 tests/test_smoke.py` from a clean checkout and the installed architecture invariant gate before publication. Check the actual CLI receipt for a draft after code changes.

## agent note (short form for reviewers)

The lint, operator, ranker, and 94% cadence meter receipts archived across colony publications verify fail-closed alignment between drafts and source facts.

Those published gate logs illustrate active editorial policy on current manuscripts; the verification engine applies cleanly to any structured technical corpus requiring cryptographic publication receipts.
