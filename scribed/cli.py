"""Unified CLI entrypoint for scribed."""
import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

from . import (
    __version__,
    config,
    edit_operator,
    factdiff,
    gate,
    lint,
    local_ranker,
    meter_client,
    revise,
    spaceship_ratchet,
    stage_article,
)
from .meter_client import CadenceMeterClient


def cmd_doctor(_args):
    py_ok = sys.version_info >= (3, 10)
    gen_cmd = os.environ.get("SCRIBE_GENERATOR_CMD", "agy")
    gen_path = shutil.which(gen_cmd)
    has_sklearn = importlib.util.find_spec("sklearn") is not None
    rk_path = config.get_setting("SCRIBE_RANKER_MODEL", "ranker_model_path", None)
    op_path = config.get_setting("SCRIBE_OPERATOR_PROFILE", "operator_profile_path", None)
    proxy_url = config.meter_proxy_url()
    direct_ok = config.direct_meter_is_configured()
    sess = config.get_setting("SCRIBE_SESSION_PATH", "session_path", None)

    print(f"scribed {__version__}")
    print("writing method      local editorial process")
    print("──────────────────────────────────────────────────────────────")
    print(f"python              {sys.version.split()[0]} ({'ok' if py_ok else 'upgrade to 3.10+'})")
    print(f"generator cli       {gen_path or f'optional / not found ({gen_cmd})'}")
    print(
        f"local ml ranker     {'available (sklearn)' if has_sklearn else 'heuristic mode'}"
        + (f" · model={os.path.basename(str(rk_path))}" if rk_path and os.path.isfile(str(rk_path)) else "")
    )
    print(f"edit operator       {'profile loaded' if op_path and os.path.isfile(str(op_path)) else 'builtin defaults'}")
    if proxy_url:
        healthy = CadenceMeterClient(proxy_url=proxy_url).proxy_healthy(timeout=1.5)
        meter_status = f"proxied ({'ready' if healthy else 'offline'})"
    elif direct_ok:
        meter_status = f"configured · session={'cached' if sess and os.path.isfile(str(sess)) else 'login-needed'}"
    else:
        meter_status = "unset"
    print(f"feedback       {meter_status}")
    return 0 if py_ok else 1


def cmd_gate(args):
    """Mandatory company pre-publish gate (`scribed.gate.v1`) via `scribed.gate.evaluate_gate`."""
    try:
        passed, receipt = gate.evaluate_gate(
            args.file,
            source_path=args.source,
            fixed_path=args.fixed,
            title_fields_path=args.title_fields,
            model_path=args.model,
            max_residual=args.max_residual,
            bar=args.bar,
            draft_id=args.draft_id,
            airblender=args.airblender,
            surface=args.surface,
        )
    except (OSError, ValueError) as exc:
        print(f"scribed gate: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(receipt, indent=2, ensure_ascii=False))
    else:
        checks = receipt["checks"]
        lint_c = checks["lint"]
        op_c = checks["operator"]
        rk_c = checks["ranker"]
        fd_c = checks["factdiff"]
        m_c = checks["meter"]
        print(f"scribed gate: {receipt['status']}  {receipt['file']}  sha256={receipt['sha256'][:16]}...")
        print(f"  lint      {'PASS' if lint_c['ok'] else 'FAIL'} ({lint_c['flagged']}/{lint_c['total']} flagged)")
        print(
            f"  operator  {'PASS' if op_c['ok'] else 'FAIL'} "
            f"(dist={op_c['dist']} slop={op_c['slop_load']:.2f} sab={op_c['self_sabotage']:.2f})"
        )
        print(f"  ranker    {'PASS' if rk_c['ok'] else 'FAIL'} (score={rk_c['score']})")
        if fd_c["checked"]:
            print(f"  factdiff  {'PASS' if fd_c['ok'] else 'FAIL'}")
        m_res = m_c["result"]
        if m_c["checked"] and m_res:
            if "error" in m_res:
                print(f"  meter     FAIL (error={m_res['error']})")
            else:
                print(
                    f"  meter     {'PASS' if m_c['ok'] else 'FAIL'} "
                    f"(cadence={m_res.get('cadence_score')}% blended={m_res.get('blended_pct')}% "
                    f"synthetic={m_res.get('synthetic_pct')}% via={m_res.get('via', 'direct')} bar={m_c['bar']}%)"
                )
        elif m_c["skipped_reason"]:
            print(f"  meter     SKIP ({m_c['skipped_reason']})")
    return 0 if passed else 1

def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "revise":
        sys.exit(revise.run_revise(raw_argv[1:]))
    if raw_argv and raw_argv[0] == "operator":
        sys.exit(edit_operator.main(raw_argv[1:]) or 0)
    if raw_argv and raw_argv[0] == "audit":
        sys.exit(edit_operator.main(["audit"] + raw_argv[1:]) or 0)

    ap = argparse.ArgumentParser(prog="scribed", description="recursive editorial engine and publication gate")
    ap.add_argument("--version", action="version", version=f"scribed {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="check environment readiness")
    sub.add_parser("revise", help="keep and review editorial revisions with protected passages")
    sub.add_parser("operator", help="9-coordinate discourse-edit operator (learn | score | diff | audit)")
    sub.add_parser("audit", help="audit publishing surfaces for slop, self-doubt, and residual")

    p_gate = sub.add_parser("gate", help="pre-publish check")
    p_gate.add_argument("file")
    p_gate.add_argument("--source", default=None, help="source facts file for exact factdiff audit")
    p_gate.add_argument("--fixed", default=None, help="newline-separated protected lines")
    p_gate.add_argument("--title-fields", help="json manifest of exact publication title lines")
    p_gate.add_argument("--model", default=None, help="override ranker_model.pkl path")
    p_gate.add_argument("--max-residual", type=float, default=None, help="optional max operator distance threshold")
    p_gate.add_argument("--meter", action="store_true", help="compatibility flag")
    p_gate.add_argument("--draft-id", type=int, default=None)
    p_gate.add_argument("--bar", type=int, default=config.default_meter_bar(), help="score threshold")
    p_gate.add_argument("--airblender", action="store_true", help="enforce the-last-airblender lowercase heading/lead, emoji, and surface checks")
    p_gate.add_argument("--surface", choices=("auto", "readme", "doc", "description", "agent"), default="auto", help="publishing surface for airblender checks")
    p_gate.add_argument("--json", action="store_true", help="emit machine-readable SHA-256 gate receipt")

    p_lint = sub.add_parser("lint", help="flag slop, frames, hedges, em-dashes, first-person, badge walls, brand case, and airblender drift")
    p_lint.add_argument("files", nargs="*")
    p_lint.add_argument("--title-fields", help="json manifest of exact title lines for one file")
    p_lint.add_argument("--airblender", action="store_true", help="enforce the-last-airblender lowercase heading/lead, emoji, and surface checks")
    p_lint.add_argument("--surface", choices=("auto", "readme", "doc", "description", "agent"), default="auto", help="publishing surface for airblender checks")
    p_lint.add_argument("--description", default=None, help="lint a repository about description string directly")
    p_lint.add_argument("--json", action="store_true", help="emit JSON lint output")

    p_ov = sub.add_parser("overlap", help="measure lifted word runs against reference corpus")
    p_ov.add_argument("file")
    p_ov.add_argument("--corpus", nargs="+", required=True)
    p_ov.add_argument("--ngram", type=int, default=7)

    p_fd = sub.add_parser("factdiff", help="verify every number in source survives in candidate")
    p_fd.add_argument("source")
    p_fd.add_argument("candidate")

    p_rk = sub.add_parser("rank", help="score draft voice proximity and hard gates")
    p_rk.add_argument("file")
    p_rk.add_argument("--source", default=None)
    p_rk.add_argument("--fixed", default=None)
    p_rk.add_argument("--model", default=None)

    p_tr = sub.add_parser("train", help="train local TF-IDF + stylometric ranker")
    p_tr.add_argument("--human-dir", required=True)
    p_tr.add_argument("--model-dir", required=True)
    p_tr.add_argument("--out", required=True)

    p_sc = sub.add_parser("scan", help="scan a file")
    p_sc.add_argument("files", nargs="+")
    p_sc.add_argument("--draft-id", type=int, default=None)
    p_sc.add_argument("--json", action="store_true", help="emit JSON reading")

    p_px = sub.add_parser("proxy", help="serve the local loopback cadence meter proxy API")
    p_px.add_argument("--host", default=os.environ.get("SCRIBE_METER_PROXY_HOST", "127.0.0.1"))
    p_px.add_argument("--port", type=int, default=int(os.environ.get("SCRIBE_METER_PROXY_PORT", "8789")))
    p_px.add_argument("--token", default=os.environ.get("SCRIBE_METER_PROXY_TOKEN", ""))

    p_run = sub.add_parser("run", help="run unified Spaceship recursive refinement loop until the piece clears target bar")
    p_run.add_argument("--source", required=True)
    p_run.add_argument("--fixed", default=None)
    p_run.add_argument("--work-dir", required=True)
    p_run.add_argument("--model", default=None)
    p_run.add_argument("--rescue-model", default=None)
    p_run.add_argument("--ranker-model", default=None)
    p_run.add_argument("--bar", type=int, default=94)
    p_run.add_argument("--floor", type=int, default=85)
    p_run.add_argument("--top-k", type=int, default=2)
    p_run.add_argument("--max-rounds", type=int, default=3)
    p_run.add_argument("--scan-interval", type=float, default=9.5)
    p_run.add_argument("--block-mode", action="store_true")
    p_run.add_argument("--short-mode", action="store_true", help="whole-document recursive hill-climb (auto for <450 words)")
    p_run.add_argument("--reset", action="store_true")
    p_run.add_argument("--evidence", help="JSON map of source IDs to verified excerpts")
    p_run.add_argument("--reviewer-model", default=None)
    p_run.add_argument("--voice", help="author-approved paired voice examples")

    p_st = sub.add_parser("stage", help="upload plates and stage unpublished draft")
    p_st.add_argument("--md", required=True)
    p_st.add_argument("--draft-id", type=int, default=0)
    p_st.add_argument("--title", required=True)
    p_st.add_argument("--subtitle", default="")
    p_st.add_argument("--manifest", default=None)
    p_st.add_argument("--dry-run", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "doctor":
        sys.exit(cmd_doctor(args))

    if args.cmd == "gate":
        sys.exit(cmd_gate(args))

    if args.cmd == "lint":
        if not args.files and args.description is None:
            p_lint.error("pass one or more files or --description TEXT")
        if args.title_fields and (len(args.files) != 1 or args.description is not None):
            p_lint.error("--title-fields takes one draft file")
        rc = 0
        json_results = []
        if args.description is not None:
            surf = "description" if args.surface == "auto" else args.surface
            res = lint.lint_text(
                args.description,
                airblender=args.airblender,
                surface=surf,
            )
            if args.json:
                json_results.append({"target": "<description>", **res})
            else:
                for h in res["hits"]:
                    print(f"<description>:{h['line']}: {'; '.join(h['flags'])}\n    {h['sentence']}")
                print(f"{res['flagged']} of {res['total']} sentences flagged  <description>")
            if res["flagged"] > 0:
                rc = 1
        for f in args.files:
            try:
                data = Path(f).read_bytes()
                titles, _ = lint.load_title_fields(args.title_fields, data) if args.title_fields else ((), None)
                surf = lint.resolve_surface(f, args.surface)
                res = lint.lint_text(
                    data.decode("utf-8"),
                    title_lines=titles,
                    airblender=args.airblender,
                    surface=surf,
                )
            except (OSError, ValueError) as exc:
                p_lint.error(str(exc))
            if args.json:
                json_results.append({"target": f, **res})
            else:
                for h in res["hits"]:
                    print(f"{os.path.basename(f)}:{h['line']}: {'; '.join(h['flags'])}\n    {h['sentence']}")
                print(f"{res['flagged']} of {res['total']} sentences flagged  {os.path.basename(f)}")
            if res["flagged"] > 0:
                rc = 1
        if args.json:
            print(json.dumps(json_results[0] if len(json_results) == 1 else json_results, indent=2, ensure_ascii=False))
        sys.exit(rc)

    if args.cmd == "overlap":
        res = lint.overlap_text(open(args.file, encoding="utf-8").read(), args.corpus, n=args.ngram)
        print(f"lifted {res['lifted_pct']}%  longest run {res['longest_run']} words   ({res['words']} words, runs of {res['ngram']}+)")
        sys.exit(0)

    if args.cmd == "factdiff":
        res = factdiff.diff_texts(open(args.source, encoding="utf-8").read(), open(args.candidate, encoding="utf-8").read())
        print(factdiff.format_diff(res))
        sys.exit(0 if res["ok"] else 1)

    if args.cmd == "rank":
        src = open(args.source, encoding="utf-8").read() if args.source else None
        fxd = open(args.fixed, encoding="utf-8").read().splitlines() if args.fixed else None
        mpath = args.model or config.get_setting("SCRIBE_RANKER_MODEL", "ranker_model_path", None)
        mb = local_ranker.load_model(str(mpath)) if mpath and os.path.isfile(str(mpath)) else None
        res = local_ranker.score_candidate(open(args.file, encoding="utf-8").read(), model_bundle=mb, source_text=src, fixed_lines=fxd)
        print(json.dumps(res, indent=2))
        sys.exit(0 if res["hard_pass"] else 1)

    if args.cmd == "train":
        res = local_ranker.train_from_dirs(args.human_dir, args.model_dir, args.out)
        print(json.dumps(res, indent=2))
        sys.exit(0)

    if args.cmd == "scan":
        cli = CadenceMeterClient()
        for f in args.files:
            res = cli.scan_text(open(f, encoding="utf-8").read(), draft_id=args.draft_id)
            if getattr(args, "json", False):
                print(json.dumps({**res, "file": os.path.basename(f)}, indent=2, ensure_ascii=False))
            else:
                print(
                    f"cadence {res['cadence_score']}  blended {res['blended_pct']}  synthetic {res['synthetic_pct']}   "
                    f"({res['words']} words, {res['paragraphs']} paragraphs, {res['elapsed_s']}s, via={res.get('via', 'direct')})  {os.path.basename(f)}"
                )
        sys.exit(0)

    if args.cmd == "proxy":
        meter_client.serve_meter_proxy(host=args.host, port=args.port, token=args.token)
        sys.exit(0)

    if args.cmd == "run":
        src_words = len(open(args.source, encoding="utf-8").read().split())
        use_short = args.short_mode or (not args.block_mode and src_words < 450)
        test_offline = (
            os.environ.get("SCRIBED_TEST_OFFLINE_METER", "").strip() == "1"
            or os.environ.get("COLONY_SCRIBE_TEST_OFFLINE_METER", "").strip() == "1"
        )
        try:
            res = spaceship_ratchet.run_ratchet(
                source_path=args.source,
                work_dir=args.work_dir,
                fixed_path=args.fixed,
                model=args.model,
                rescue_model=args.rescue_model,
                ranker_model_path=args.ranker_model,
                bar=args.bar,
                floor=args.floor,
                top_k=args.top_k,
                max_rounds=args.max_rounds,
                scan_interval=args.scan_interval,
                block_mode=args.block_mode,
                short_mode=use_short,
                use_meter=not test_offline,
                reset=args.reset,
            )
        except Exception as exc:
            os.makedirs(args.work_dir, exist_ok=True)
            done_p = Path(args.work_dir) / "DONE"
            if done_p.exists():
                done_p.unlink()
            (Path(args.work_dir) / "HOLD").write_text(
                f"FAIL | error={exc}\n", encoding="utf-8"
            )
            print(f"scribed run: FAIL ({exc})", file=sys.stderr)
            sys.exit(1)
        ok = bool(res.get("ok")) if isinstance(res, dict) else True
        sys.exit(0 if ok else 1)

    if args.cmd == "stage":
        rcpt = stage_article.stage_draft(
            md_path=args.md,
            title=args.title,
            draft_id=args.draft_id,
            subtitle=args.subtitle,
            manifest_path=args.manifest,
            dry_run=args.dry_run,
        )
        print(json.dumps(rcpt, indent=2))
        sys.exit(0)


if __name__ == "__main__":
    main()
