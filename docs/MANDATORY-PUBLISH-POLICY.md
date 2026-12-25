# publication gate

run `scribed gate DRAFT.md --source SOURCE.md --json` before publishing a draft. configure the loopback cadence proxy or a direct upstream service before running a live gate. the receipt records the checked file hash and the result of each check.

for repository readmes, technical docs, and about descriptions, run with `--airblender`:

```bash
scribed lint --airblender README.md
scribed lint --airblender --description "lowercase repository description."
scribed gate --airblender README.md --json
```

the gate checks deterministic lint (including `FIRST-PERSON`, `BADGE-WALL`, `BRAND-CASE`, and optional `--airblender` checks), the nine-coordinate edit operator, local ranking, exact fact comparison when a source is supplied, and availability of a live cadence reading. the cadence score is a reference signal. review source facts, citations, protected passages, and final text before release.

pass `--title-fields MANIFEST.json` when a draft contains verified publication titles. the manifest binds the draft `sha256` and exact one-based title lines so the opening-colon rule applies only to prose while all other lint rules still apply.

the repository contains no session or author corpus. keep organization rules and credentials in private local configuration.
