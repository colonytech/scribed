"""Local logistic cadence surrogate fitted to historical editorial meter readings.

Scores predicted editorial cadence (0..100) in milliseconds with zero external
dependencies so drafts can be screened locally alongside lint, the 9-coordinate
discourse-edit operator, and the proxied cadence meter API.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import config

WORD_RE = re.compile(r"[a-z0-9']+|[.,;:!?()\-]")


def extract_features(text: str) -> set[str]:
    toks = WORD_RE.findall(text.lower())
    f = set(toks)
    f.update(a + " " + b for a, b in zip(toks, toks[1:]))
    sents = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    if sents:
        lens = [len(s.split()) for s in sents]
        mean = sum(lens) / len(lens)
        var = sum((x - mean) ** 2 for x in lens) / len(lens)
        f.add("#mean_len_%d" % min(int(mean // 4), 9))
        f.add("#len_spread_%d" % min(int(math.sqrt(var) // 3), 9))
        f.add("#short_after_long_%d" % min(sum(1 for a, b in zip(lens, lens[1:]) if a >= 20 and b <= 8), 4))
    return f


def load_model(model_path: str | Path | None = None) -> dict:
    p = Path(model_path) if model_path else config.resolve_profile(
        "meter_model.json", "SCRIBE_METER_MODEL", "meter_model_path"
    )
    if not p.is_file():
        raise FileNotFoundError(f"meter surrogate model unavailable at {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def score_text(text: str, model: dict | None = None) -> dict:
    m = model or load_model()
    if m.get("trained") is False:
        return {"available": False, "reason": "supply a local trained meter model"}
    b = float(m["b"])
    w = m["w"]
    feats = extract_features(text)
    z = b + sum(float(w[f]) for f in feats if f in w)
    z = max(-40.0, min(40.0, z))
    p_ed = 1.0 / (1.0 + math.exp(-z))
    return {
        "predicted_cadence_pct": round(p_ed * 100.0, 2),
        "p_editorial": round(p_ed, 4),
        "matched_features": sum(1 for f in feats if f in w),
    }


def score_file(path: str, model_path: str | None = None) -> dict:
    m = load_model(model_path)
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    res = score_text(text, m)
    res["file"] = path
    return res
