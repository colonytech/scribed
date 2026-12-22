# Pattern construction

A reusable voice profile belongs to the author who supplied the corpus. Put reference text and comparison text in private local directories. Use `scribed operator learn` on local before/after pairs to fit the edit operator. Train the ranker on local labeled text with `scribed train --human-dir DIR --model-dir DIR --out FILE`.

Write a new candidate from the source facts. Compare the candidate with the source through `scribed factdiff`, inspect the operator vector, and run the cadence scan through a configured proxy. Keep the source, candidates, receipts, and decisions in the work directory. Repeat on the part that needs a clearer causal link or more precise term.

The bundled profile slots start untrained. Fit the profile to your own pairs, evaluate it on held-out text and record the corpus and conditions for each calibration.
