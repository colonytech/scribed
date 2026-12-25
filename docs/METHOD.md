# editorial method

read the draft and the records behind it. identify the exact claim, observed result, source, and open hypothesis. preserve numbers, identifiers, citations, and protected passages.

edit a sentence in its paragraph. compare each candidate in context, keep the clearest statement, and record why it stayed. use `scribed lint FILE` (and `scribed lint --airblender FILE` for repository docs) to inspect suspect phrasing, first-person drift, and case drift, and `scribed operator score FILE` to inspect the nine-coordinate residual. check each factual statement against its source and confirm authorship with the author.

revision ledger workflow:

```bash
scribed revise start DIR DRAFT FACTS.json
scribed revise review DIR CANDIDATE
scribed revise keep DIR CANDIDATE --facts-reviewed --reason "what improved"
scribed revise finish DIR --facts-reviewed --reason "why the piece is ready"
```

for a full refinement loop, run `scribed run --source DRAFT.md --work-dir WORK` with a configured generator and cadence service. read the final piece as one argument, then inspect its gate receipt and source record.
