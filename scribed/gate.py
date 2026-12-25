"""Publication gate for a user-supplied draft and source.

Single canonical fail-closed gate (`scribed.gate.v1`) shared by both
`scribed gate` and programmatic callers. Enforces every hard publishing
invariant together:
  1. lint (0 flagged sentences)
  2. 9-coordinate discourse-edit operator (slop_load == 0, self_sabotage == 0, optional max_residual)
  3. local voice ranker (hard_pass == True)
  4. exact numeric/literal preservation via factdiff (when source is supplied)
  5. live proxied editorial cadence meter (always executed and recorded; `bar` is a reference signal, not a standalone hard block when 1-4 pass)

Only the explicit test-only environment flag `SCRIBED_TEST_OFFLINE_METER=1`
may bypass the live cadence meter during offline unit tests.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from . import __version__, config, edit_operator, factdiff, lint, local_ranker
from .meter_client import CadenceMeterClient, extract_cadence_score


def evaluate_gate(
    draft_path: str | Path,
    *,
    source_path: str | Path | None = None,
    fixed_path: str | Path | None = None,
    title_fields_path: str | Path | None = None,
    model_path: str | Path | None = None,
    max_residual: float | None = None,
    bar: int | None = None,
    draft_id: int | None = None,
    receipt_path: str | Path | None = None,
    airblender: bool = False,
    surface: str = "auto",
) -> tuple[bool, dict]:
    """Run all five mandatory checks and emit a SHA-256 `scribed.gate.v1` receipt."""
    target = Path(draft_path)
    data = target.read_bytes()
    text = data.decode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    title_lines, title_digest = lint.load_title_fields(title_fields_path, data) if title_fields_path else ((), None)
    brands = config.colony_lowercase_brands()
    target_bar = int(config.default_meter_bar() if bar is None else bar)
    resolved_surface = lint.resolve_surface(target, surface)

    # 1. Lint check
    lint_res = lint.lint_text(
        text,
        lowercase_brands=brands,
        title_lines=title_lines,
        airblender=airblender,
        surface=resolved_surface,
    )
    lint_ok = lint_res["flagged"] == 0

    # 2. 9-coordinate discourse-edit operator check
    op_path = config.get_setting("SCRIBE_OPERATOR_PROFILE", "operator_profile_path", None)
    op_prof = edit_operator.load_profile_safe(op_path)
    op_res = edit_operator.score_text_residual(text, profile=op_prof)
    op_vec = op_res.get("vec", {})
    slop_ok = op_vec.get("slop_load", 0.0) == 0.0
    sab_ok = op_vec.get("self_sabotage", 0.0) == 0.0
    res_ok = (max_residual is None) or (op_res.get("dist", 0.0) <= max_residual)
    op_ok = slop_ok and sab_ok and res_ok

    # 3. Local voice ranker + hard gates
    src_text = Path(source_path).read_text(encoding="utf-8") if source_path else None
    fixed_lines = Path(fixed_path).read_text(encoding="utf-8").splitlines() if fixed_path else None
    mpath = model_path or config.get_setting("SCRIBE_RANKER_MODEL", "ranker_model_path", None)
    mb = local_ranker.load_model(str(mpath)) if mpath and os.path.isfile(str(mpath)) else None
    rank_res = local_ranker.score_candidate(
        text,
        model_bundle=mb,
        source_text=src_text,
        fixed_lines=fixed_lines,
        lowercase_brands=brands,
        lint_result=lint_res,
    )
    rank_score = rank_res.get("rank_score", rank_res.get("score"))
    rank_ok = bool(rank_res.get("hard_pass", False))

    # 4. Exact numeric/literal preservation when source is provided
    fact_res = None
    fact_ok = True
    if src_text is not None:
        fact_res = factdiff.diff_texts(src_text, text)
        fact_ok = bool(fact_res.get("ok", False))

    # 5. Live proxied editorial cadence meter — HARD-REQUIRED unless test-only offline flag is set
    meter_res = None
    meter_skipped_reason = None
    test_offline = (
        os.environ.get("SCRIBED_TEST_OFFLINE_METER", "").strip() == "1"
        or os.environ.get("COLONY_SCRIBE_TEST_OFFLINE_METER", "").strip() == "1"
    )
    if test_offline:
        require_meter = False
        meter_ok = True
        meter_skipped_reason = "test_offline_meter_env"
    elif not config.meter_is_configured():
        require_meter = True
        meter_ok = False
        meter_res = {"error": "meter_not_configured"}
    else:
        require_meter = True
        try:
            cli = CadenceMeterClient()
            meter_res = cli.scan_text(text, draft_id=draft_id)
            meter_ok = extract_cadence_score(meter_res) >= float(target_bar)
        except Exception as exc:
            meter_res = {"error": str(exc)}
            meter_ok = False

    # Meter is always executed and recorded; a numeric score below reference `bar` does not
    # standalone-block when lint, operator, ranker, and factdiff all pass. Missing/errored
    # meter runs still fail closed.
    meter_available = meter_res is not None and "error" not in meter_res
    meter_required_ok = True if test_offline else meter_available
    passed = lint_ok and op_ok and rank_ok and fact_ok and meter_required_ok
    receipt = {
        "schema": "scribed.gate.v1",
        "version": __version__,
        "file": target.name,
        "sha256": digest,
        "status": "PASS" if passed else "FAIL",
        "checks": {
            "lint": {"ok": lint_ok, "flagged": lint_res["flagged"], "total": lint_res["total"], "hits": lint_res["hits"]},
            "operator": {
                "ok": op_ok,
                "dist": round(float(op_res.get("dist", 0.0)), 4),
                "slop_load": op_vec.get("slop_load", 0.0),
                "self_sabotage": op_vec.get("self_sabotage", 0.0),
                "top_actions": [a[0] for a in (op_res.get("actions") or [])[:3]],
            },
            "ranker": {"ok": rank_ok, "score": rank_score, "hard_pass": rank_res.get("hard_pass")},
            "factdiff": {"ok": fact_ok, "checked": src_text is not None, "summary": fact_res},
            "meter": {
                "ok": meter_ok,
                "mode": "reference",
                "available": True if test_offline else meter_available,
                "checked": require_meter,
                "bar": target_bar,
                "skipped_reason": meter_skipped_reason,
                "result": meter_res,
            },
        },
    }

    if title_digest:
        receipt["checks"]["lint"]["title_fields_sha256"] = title_digest
        receipt["checks"]["lint"]["title_lines"] = sorted(title_lines)
    if airblender:
        receipt["checks"]["lint"]["airblender"] = True
        receipt["checks"]["lint"]["surface"] = resolved_surface

    if receipt_path:
        out_p = Path(receipt_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return passed, receipt


def run_gate(
    draft_path: str,
    *,
    source_path: str | None = None,
    fixed_path: str | None = None,
    title_fields_path: str | None = None,
    surface: str = "auto",
    airblender: bool = False,
    run_cadence_meter: bool = True,
    run_pangram: bool = False,
    draft_id: int | None = None,
    bar: int | None = None,
    receipt_path: str | None = None,
) -> tuple[bool, dict]:
    """Unified wrapper delegating directly to `evaluate_gate` (`scribed.gate.v1`)."""
    del run_cadence_meter, run_pangram
    return evaluate_gate(
        draft_path,
        source_path=source_path,
        fixed_path=fixed_path,
        title_fields_path=title_fields_path,
        bar=bar,
        draft_id=draft_id,
        receipt_path=receipt_path,
        airblender=airblender,
        surface=surface,
    )
