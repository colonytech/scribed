# pattern construction

a reusable voice profile belongs to the author who supplied the corpus. store reference text and comparison text in private local directories. fit the edit operator on local before/after pairs with `scribed operator learn`, and train the ranker on local labeled text:

```bash
scribed train --human-dir DIR --model-dir DIR --out FILE
```

write a new candidate from the source facts. compare the candidate with the source through `scribed factdiff`, inspect the operator vector, and run the cadence scan through a configured proxy. keep the source, candidates, receipts, and decisions in the work directory. repeat on any section that needs a clearer causal link or more exact term.

the bundled profile slots start untrained. fit profiles to private local pairs, evaluate on held-out text, and record the corpus and conditions for each calibration.
