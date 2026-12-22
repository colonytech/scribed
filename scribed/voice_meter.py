"""Fast, local unified editorial and Spaceship meter.

Runs every local signal in one pass without any browser round-trip:
  1. lint (slop, frames, hedges, em-dashes, inflated adjectives, configured lowercase brands)
  2. factdiff against --source (zero dropped/altered numbers)
  3. --fixed character-for-character preservation
  4. 9-coordinate discourse-edit operator (`edit_operator`)
  5. local TF-IDF + stylometric ranker (`local_ranker` via pure-JSON ranker_model.json)
  6. Burrows's Delta + 1-D Wasserstein sentence-shape voice distance (`voice_delta`)
  7. local logistic cadence surrogate (`meter_model`)
  8. live proxied editorial cadence meter via CadenceMeterClient
"""
from __future__ import annotations

from pathlib import Path

from . import config, edit_operator, factdiff, lint, local_ranker, meter_model, voice_delta
from .meter_client import CadenceMeterClient


def evaluate_text(
    text: str,
    *,
    source_text: str | None = None,
    fixed_lines: list[str] | None = None,
    run_cadence_meter: bool = False,
    run_pangram: bool = False,
    draft_id: int | None = None,
) -> dict:
    brands = config.colony_lowercase_brands()
    lint_res = lint.lint_text(text, lowercase_brands=brands)
    fact_res = factdiff.diff_texts(source_text, text) if source_text is not None else {"ok": True, "dropped": []}
    missing_fixed = [ln for ln in (fixed_lines or []) if ln and ln not in text]

    op_prof = edit_operator.load_profile()
    op_vec = edit_operator.extract_vector(text)
    op_dist, op_ops = edit_operator.evaluate_residual(op_vec, op_prof)

    rank_res = local_ranker.score_candidate(
        text,
        source_text=source_text,
        fixed_lines=fixed_lines,
        lowercase_brands=brands,
    )

    try:
        v_res = voice_delta.score_text(text)
    except Exception as exc:
        v_res = {"error": str(exc)}

    try:
        m_res = meter_model.score_text(text)
    except Exception as exc:
        m_res = {"error": str(exc)}

    cadence_live = None
    if run_cadence_meter or run_pangram:
        client = CadenceMeterClient()
        cadence_live = client.scan_text(text, draft_id=draft_id)

    hard_pass = (
        lint_res["flagged"] == 0
        and bool(fact_res["ok"])
        and len(missing_fixed) == 0
        and op_vec.get("self_sabotage", 0.0) == 0.0
        and op_vec.get("slop_load", 0.0) == 0.0
    )

    return {
        "schema": "scribed.meter.v1",
        "hard_pass": hard_pass,
        "lint": lint_res,
        "factdiff": fact_res,
        "missing_fixed": missing_fixed,
        "operator": {
            "op_dist": round(op_dist, 4),
            "features": op_vec,
            "transforms": op_ops[:6],
        },
        "local_ranker": rank_res,
        "voice_delta": v_res,
        "meter_surrogate": m_res,
        "cadence_live": cadence_live,
    }


def evaluate_file(
    path: str,
    *,
    source_path: str | None = None,
    fixed_path: str | None = None,
    run_cadence_meter: bool = False,
    run_pangram: bool = False,
    draft_id: int | None = None,
) -> dict:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    src_text = Path(source_path).read_text(encoding="utf-8", errors="replace") if source_path else None
    fixed_lines = (
        [ln.strip() for ln in Path(fixed_path).read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        if fixed_path
        else None
    )
    res = evaluate_text(
        text,
        source_text=src_text,
        fixed_lines=fixed_lines,
        run_cadence_meter=run_cadence_meter or run_pangram,
        draft_id=draft_id,
    )
    res["file"] = path
    return res
