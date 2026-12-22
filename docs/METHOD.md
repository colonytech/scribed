# Editorial method

Read the draft and the records it came from. Identify the exact claim, observed result, source, and open hypothesis. Preserve numbers, identifiers, citations, and protected passages.

Edit a sentence in its paragraph. Compare each candidate in context, keep the clearest statement, and record why it stayed. Use `scribed lint FILE` to inspect suspect phrasing and `scribed operator score FILE` to inspect the nine-coordinate residual. Use these signals to choose edits. Check each factual statement against its source and confirm authorship with the author.

Use `scribed revise start DIR DRAFT FACTS.json`, then `scribed revise review DIR CANDIDATE`. Keep a candidate with `scribed revise keep DIR CANDIDATE --facts-reviewed --reason "what improved"`. Finish with `scribed revise finish DIR --facts-reviewed --reason "why the piece is ready"`. The ledger keeps protected literals and the editor's decision.

For a full refinement loop, run `scribed run --source DRAFT.md --work-dir WORK` with a configured generator and cadence service. Read the final piece as one argument, then inspect its gate receipt and source record.
