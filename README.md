# scribed

recursive editorial engine and publication gate.

checks a draft against source facts and protected lines, records a sha-256 receipt, enforces airblender prose hygiene, and refines candidates with spaceship. includes a loopback cadence proxy and optional substack draft staging.

```text
SCRIBED
──────────────────────────────────────────────────────────────

draft + source  ──►  lint + edit operator + ranker + factdiff
                                       │
                                       ├─ loopback cadence proxy
                                       └─ sha-256 gate receipt
```

## install

from a clean clone:

```bash
bash install.sh
scribed doctor
python3 tests/test_smoke.py
```

the installer links `bin/scribed` into `~/.local/bin` and creates `~/.config/scribed/config.json` with local asset paths. add `~/.local/bin` to `PATH` if needed. requires python 3.10 or newer with zero third-party core dependencies.

## gate

```bash
scribed gate draft.md --source source.md --json
```

the receipt records lint, a nine-coordinate edit operator, local ranker, exact fact comparison, and a cadence scan. the live gate requires a reading from the configured cadence service and records the score for comparison. a draft that passes the other checks can pass with a lower score. source and protected-line checks compare exact text and numbers.

set `SCRIBE_METER_PROXY_URL=127.0.0.1:8789` for a proxy under local control, or set `substack_pub`, `scan_draft_id`, and local session credentials in private config. run `scribed proxy` on the machine that holds the upstream session. the proxy binds to loopback by default. store secrets in `~/.config/scribed` or a secret loader, never in git. see `config.example.json`.

## lint and airblender canon

```bash
scribed lint draft.md
scribed lint --airblender README.md
scribed lint --airblender --description "concise lowercase repository description."
scribed gate --airblender README.md --json
```

default `scribed lint` enforces slop, frame, hedge, em-dash, `FIRST-PERSON` (zero `we`, `our`, `us`, `we're`, `we've` outside code, urls, and quoted citations), `BADGE-WALL`, and `BRAND-CASE` rules. adding `--airblender` enforces lowercase headings (`REPO-CASE-HEADING`), lowercase leads (`REPO-CASE-LEAD`), zero emojis (`EMOJI`), and surface separation (`AGENT-SURFACE` on front-page readmes). pass `--title-fields titles.json` to preserve verified publication titles bound by sha-256.

## engine

```bash
scribed run --source draft.md --work-dir ./work
scribed revise start ./work draft.md FACTS.json
scribed operator learn
```

`scribed run` executes the spaceship refinement loop with semantic graph reconstruction, protected facts, candidate ranking, and cadence feedback. set `SCRIBE_GENERATOR_CMD` to an installed generator cli. `scribed revise` keeps a reviewed revision ledger. `scribed operator learn` fits a profile from local before/after pairs.

the asset slots for the local ranker, voice distance, and cadence surrogate contain explicit untrained defaults. a fresh clone uses deterministic lint, fact comparison, operator checks, and heuristic ranking. supply trained profiles through `SCRIBE_RANKER_MODEL`, `SCRIBE_OPERATOR_PROFILE`, `SCRIBE_VOICE_PROFILE`, and `SCRIBE_METER_MODEL`, and brand rules through `SCRIBE_BRANDS_PATH`. no writing corpus, service session, or fitted author weights are published in this repository.

## layout

```text
path           role
──────────────────────────────────────────────────────────────
scribed/       engine and cli
assets/        user-replaceable profile slots and mark
scanner/       optional mac browser scanner
proofs/lean/   lean 4 architecture and editorial-policy proofs
docs/          method, rules, evidence, and gate policy
tests/         offline gate, lint, and proxy smoke suite
```

mark files live at `assets/mark.svg` and `assets/mark-dark.svg`, repository preview at `assets/social-preview.png`, and avatar at `assets/avatar.png`.

mit licensed. see `LICENSE`.
