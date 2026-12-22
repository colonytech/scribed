"""Burrows's Delta (2002) and 1-D Wasserstein sentence-shape voice distance meter.

Measures distance from a locally supplied author voice profile in milliseconds
with zero external dependencies:
  - delta: mean absolute z-score difference across the 150 most frequent words
  - shape: 1-D Wasserstein distance of sentence lengths + joiner opening gap
  - combined = delta + shape (lower is closer to the author's voice)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import config

JOINERS = ["and", "so", "but", "because", "like", "which", "i", "we", "it", "that", "if", "now", "the"]
WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")


def _clean_prose(text: str) -> str:
    out = []
    in_code = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s or s.startswith(("|", "#", "!", "<", "---")):
            continue
        out.append(s)
    return "\n".join(out)


def _sentence_lengths(text: str) -> list[int]:
    sents = re.split(r"(?<=[.!?])\s+|\n+", _clean_prose(text))
    return [len(WORD_RE.findall(s.lower())) for s in sents if len(WORD_RE.findall(s.lower())) >= 2]


def _opening_rates(text: str) -> dict[str, float]:
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", _clean_prose(text)) if s.strip()]
    counts = {j: 0 for j in JOINERS}
    total = 0
    for s in sents:
        m = WORD_RE.match(s.lower())
        if not m:
            continue
        total += 1
        w = m.group(0)
        if w in counts:
            counts[w] += 1
    denom = max(total, 1)
    return {j: counts[j] / denom for j in JOINERS}


def _wasserstein_1d(a: list[int], b: list[int]) -> float:
    if not a or not b:
        return 0.0
    sa = sorted(a)
    sb = sorted(b)
    n = 64
    tot = 0.0
    for i in range(n):
        q = (i + 0.5) / n
        va = sa[min(int(q * len(sa)), len(sa) - 1)]
        vb = sb[min(int(q * len(sb)), len(sb) - 1)]
        tot += abs(va - vb)
    return tot / n


def load_profile(profile_path: str | Path | None = None) -> dict:
    p = Path(profile_path) if profile_path else config.resolve_profile(
        "voice_profile.json", "SCRIBE_VOICE_PROFILE", "voice_profile_path"
    )
    if not p.is_file():
        raise FileNotFoundError(f"voice profile unavailable at {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def score_text(text: str, profile: dict | None = None) -> dict:
    prof = profile or load_profile()
    if prof.get("trained") is False:
        return {"available": False, "reason": "supply a local trained voice profile"}
    vocab = prof["vocab"]
    mean = prof["mean"]
    sd = prof["sd"]
    his_z = prof["his_z"]
    his_lens = prof["his_lens"]
    his_opens = prof["his_opens"]

    words = WORD_RE.findall(_clean_prose(text).lower())
    n_words = len(words)
    denom = max(n_words, 1)
    counts: dict[str, int] = {}
    for w in words:
        counts[w] = counts.get(w, 0) + 1

    z_diffs = []
    for i, w in enumerate(vocab):
        freq = counts.get(w, 0) / denom
        z = (freq - mean[i]) / (sd[i] if sd[i] > 1e-12 else 1.0)
        z_diffs.append(abs(z - his_z[i]))
    delta = sum(z_diffs) / max(len(z_diffs), 1)

    lens = _sentence_lengths(text)
    w_dist = _wasserstein_1d(lens, his_lens)
    opens = _opening_rates(text)
    open_gap = sum(abs(opens[j] - his_opens.get(j, 0.0)) for j in JOINERS) / len(JOINERS)
    shape = (w_dist / 10.0) + (open_gap * 5.0)
    combined = delta + shape

    return {
        "words": n_words,
        "delta": round(delta, 4),
        "shape": round(shape, 4),
        "combined": round(combined, 4),
        "wasserstein_words": round(w_dist, 2),
        "open_gap": round(open_gap, 4),
        "short_text_warning": n_words < 150,
    }


def score_file(path: str, profile_path: str | None = None) -> dict:
    prof = load_profile(profile_path)
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    res = score_text(text, prof)
    res["file"] = path
    return res
