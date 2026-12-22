"""Unified recursive writing engine: single-axis candidate steering, integrity gates,
mathematical discourse-edit operator, local ranker, and closed-loop feedback refinement.
"""
import json
import os
import re
import subprocess
import time

from . import config, edit_operator, factdiff, lint, local_ranker
from .meter_client import CadenceMeterClient, extract_cadence_fraction, extract_cadence_score, normalize_cadence_reading

PLATE_CAPTION_RE = re.compile(r"^Plate\s+[IVX]+\.")
MIN_SCAN_WORDS = 115

DEFAULT_PRIMER = """Write directly as the author in first person. Stay inside the thought.

Writing rules:
- Use plain, ordinary bench verbs ("we ran", "we checked", "we counted", "we found", "it took", "it holds", "it stays") rather than essayist metaphors or press-release phrasing.
- Unpack compressed noun stacks into plain spoken clauses and lead with the act, the measurement, or the direct consequence.
- Vary naturally between longer flowing spoken thoughts joined with ordinary commas, "and", "so", "but", or "because", and crisp short landings. Use ordinary contractions ("it's", "doesn't", "we've") where you would say them aloud.
- Zero em-dashes, zero inflated adjectives, zero theatrical framing, zero restating closers, zero symmetrical closing pairs, zero fake typos.
- Preserve every number, unit, hex digest, URL, DOI, date, quotation inside "...", CLI command inside backticks, theorem name, and proper name exactly."""


def quotes_of(text: str):
    return re.findall(r'"([^"]{4,})"', text)


def _split_raw_blocks(md_text: str):
    """Split markdown into blank-line blocks while keeping fenced code blocks intact."""
    blocks = []
    cur = []
    in_code = False
    for raw_line in md_text.strip().splitlines():
        s = raw_line.strip()
        if s.startswith("```"):
            if not in_code:
                if cur:
                    blocks.append("\n".join(cur).strip())
                    cur = []
                in_code = True
                cur.append(raw_line)
            else:
                cur.append(raw_line)
                blocks.append("\n".join(cur).strip())
                cur = []
                in_code = False
            continue
        if in_code:
            cur.append(raw_line)
            continue
        if not s:
            if cur:
                blocks.append("\n".join(cur).strip())
                cur = []
        else:
            cur.append(raw_line)
    if cur:
        blocks.append("\n".join(cur).strip())
    return [b for b in blocks if b]


def split_blocks(md_text: str, fixed_lines):
    fixed_set = {ln.strip() for ln in fixed_lines if ln.strip()}
    blocks = []
    for raw in _split_raw_blocks(md_text):
        b = raw.strip()
        if not b:
            continue
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        is_table = (
            all(ln.startswith(("|", "![", "<")) for ln in lines)
            or b.startswith("```")
            or any(ch in b for ch in ("├─", "└─", "──►", "────"))
        )
        is_fixed = (
            (len(lines) == 1 and (lines[0] in fixed_set or bool(PLATE_CAPTION_RE.match(lines[0]))))
            or all(ln in fixed_set for ln in lines)
        )
        if is_table or is_fixed:
            blocks.append({"kind": "fixed", "text": b, "is_table": is_table})
        else:
            joined = " ".join(lines)
            sents, buf, in_q = [], [], False
            tokens = re.split(r"(\s+)", joined)
            for i, tok in enumerate(tokens):
                buf.append(tok)
                if '"' in tok and tok.count('"') % 2 == 1:
                    in_q = not in_q
                if not in_q and re.search(r'[.!?]["”]?$', tok):
                    nxt = tokens[i + 2] if i + 2 < len(tokens) else ""
                    if nxt and re.match(r'^[A-Za-z0-9"“(\[]', nxt):
                        s = "".join(buf).strip()
                        if s:
                            sents.append(s)
                        buf = []
            rem = "".join(buf).strip()
            if rem:
                sents.append(rem)
            blocks.append({"kind": "prose", "sentences": sents})
    return blocks


def valid_candidate(cand: str, orig: str, lowercase_brands=None) -> bool:
    if not cand:
        return False
    if factdiff.extract_numbers(cand) != factdiff.extract_numbers(orig):
        return False
    for q in quotes_of(orig):
        if q not in cand:
            return False
    for cmd in re.findall(r"`([^`]+)`", orig):
        if f"`{cmd}`" not in cand:
            return False
    for url in re.findall(r"(?:https?://|doi:|doi\.org/)[^\s,;)\]>\"']+", orig):
        clean_u = url.rstrip(".")
        if clean_u and clean_u not in cand:
            return False
    if "\u2014" in cand:
        return False
    brands = lowercase_brands or [b.strip() for b in os.environ.get("SCRIBE_BRAND_LOWERCASE", "").split(",") if b.strip()]
    for b in brands:
        cap = b[0].upper() + b[1:]
        if re.search(rf"(?<![A-Za-z0-9/._-]){re.escape(cap)}\b", cand):
            return False
    return True


def _extract_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise RuntimeError(f"No JSON found in generator output: {text[:240]}")
    raw = m.group(0)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Handle unescaped LaTeX backslashes (e.g. \ln, \mathrm, \mathcal, \underline) inside JSON strings
        # Preserve already-valid escape pairs (\\, \", \/, \b, \f, \n, \r, \t, \uXXXX) as atomic tokens
        repaired = re.sub(
            r'\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})|\\',
            lambda m: m.group(0) if len(m.group(0)) > 1 else '\\\\',
            raw,
        )
        return json.loads(repaired)


_PROMPT_META_RE = re.compile(
    r"\b(pangram|detector|detectors|classification|classifier|metre|meter|score|scores|percent|percentage|scribe)\b|%",
    re.I,
)


def _load_voice_cadence_examples(voice_path=None, max_pairs: int = 3) -> str:
    """Load concise Before/After cadence pairs from voice.md with zero meta-chatter."""
    vpath = voice_path or config.get_setting("SCRIBE_VOICE_PATH", "voice_path", str(config.config_dir() / "voice.md"))
    if not vpath or not os.path.isfile(str(vpath)):
        return ""
    try:
        lines = open(str(vpath), encoding="utf-8").read().splitlines()
    except Exception:
        return ""
    pairs = []
    i = 0
    while i < len(lines) and len(pairs) < max_pairs:
        cur = lines[i].strip()
        if cur.startswith("Before:"):
            before_txt = cur[len("Before:"):].strip()
            after_txt = ""
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j].strip().startswith("After:"):
                after_txt = lines[j].strip()[len("After:"):].strip()
            if (
                before_txt
                and after_txt
                and len(before_txt) <= 260
                and len(after_txt) <= 260
                and not _PROMPT_META_RE.search(before_txt)
                and not _PROMPT_META_RE.search(after_txt)
            ):
                pairs.append((before_txt, after_txt))
                i = j + 1
                continue
        i += 1
    if not pairs:
        return ""
    block = [
        "Reference cadence edits (study the rhythm and directness; never copy phrases or unrelated topics):"
    ]
    for b_txt, a_txt in pairs:
        block.append(f"- Before: {b_txt}\n  After: {a_txt}")
    return "\n".join(block)


def _load_clean_primer(custom_primer=None, voice_path=None) -> str:
    base = custom_primer if custom_primer else DEFAULT_PRIMER
    voice_block = _load_voice_cadence_examples(voice_path=voice_path)
    if voice_block:
        return f"{base}\n\n{voice_block}"
    return base


def call_cli_generator(sentences, prev_context: str, model: str, generator_cmd=None, primer=None, rescue_note: str = "", timeout: int = 120) -> dict:
    """Generate 4 clean linguistic rewrites per sentence with zero meta-pollution."""
    cli_bin = generator_cmd or os.environ.get("SCRIBE_GENERATOR_CMD", "agy")
    note_block = f"{rescue_note.strip()}\n\n" if rescue_note and rescue_note.strip() else ""
    prompt = (
        f"{_load_clean_primer(primer)}\n\n"
        f"Immediate context:\n\"\"\"\n{prev_context[-1200:]}\n\"\"\"\n\n"
        f"{note_block}"
        "For each numbered sentence below, write 4 distinct rewrites moving one axis at a time:\n"
        "  a = clause rhythm (join choppy beats with ordinary commas, and, so, or but into natural spoken flow, or split an overloaded clause cleanly)\n"
        "  b = order (put the concrete action, observation, or physical result first)\n"
        "  c = tight cut (unpack compressed noun stacks, drop setup words, and state only the concrete claim)\n"
        "  d = plain speech (how you say it aloud across a workbench in first person with ordinary verbs and natural contractions)\n\n"
        "Output ONLY valid JSON:\n"
        "{\"items\": [{\"idx\": 0, \"a\": \"...\", \"b\": \"...\", \"c\": \"...\", \"d\": \"...\"}, ...]}\n\n"
        "Sentences:\n"
        + "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences))
    )
    cmd = [cli_bin, "--model", model, "--dangerously-skip-permissions", "-p", prompt]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"{cli_bin}({model}) rc={r.returncode}: {(r.stderr or r.stdout)[:240]}")
    parsed = _extract_json(r.stdout)
    out = {}
    for it in parsed.get("items", []):
        idx = int(it["idx"])
        out[idx] = {k: str(it.get(k, "")).strip() for k in ("a", "b", "c", "d") if it.get(k)}
    return out


def render_document(state: dict, include_tables: bool = True, upto_block=None, extra_block_idx=None, extra_sentences=None) -> str:
    parts = []
    limit = len(state["blocks"]) if upto_block is None else min(len(state["blocks"]), upto_block + 1)
    for bi in range(limit):
        blk = state["blocks"][bi]
        if blk["kind"] == "fixed":
            if include_tables or not blk.get("is_table"):
                parts.append(blk["text"])
        else:
            sents = list(blk["kept"])
            if extra_block_idx == bi and extra_sentences:
                sents.extend(extra_sentences)
            if sents:
                parts.append(" ".join(sents))
    return "\n\n".join(parts) + "\n"


def render_full_with_override(state: dict, include_tables: bool = True, replace_pos=None, replace_text=None) -> str:
    parts = []
    for bi, blk in enumerate(state["blocks"]):
        if blk["kind"] == "fixed":
            if include_tables or not blk.get("is_table"):
                parts.append(blk["text"])
        else:
            sents = list(blk["kept"]) if blk.get("kept") else list(blk["source_sentences"])
            if replace_pos is not None and replace_pos[0] == bi:
                si = replace_pos[1]
                if 0 <= si < len(sents):
                    sents[si] = replace_text
            if sents:
                parts.append(" ".join(sents))
    return "\n\n".join(parts) + "\n"


def save_state(work_dir: str, state: dict):
    tmp = os.path.join(work_dir, "kept.json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, os.path.join(work_dir, "kept.json"))
    if state.get("short_mode"):
        rendered = render_full_with_override(state, include_tables=True)
    else:
        upto = len(state["blocks"]) - 1 if state.get("completed") else min(state["cursor_block"], len(state["blocks"]) - 1)
        rendered = render_document(state, include_tables=True, upto_block=upto)
    with open(os.path.join(work_dir, "kept.md"), "w", encoding="utf-8") as fh:
        fh.write(rendered)


def _combined_local_score(doc_text: str, rb, op_profile) -> float:
    base = local_ranker.score_candidate(doc_text, model_bundle=rb)["rank_score"]
    op = edit_operator.score_text_residual(doc_text, profile=op_profile)
    # Penalize slop, self-sabotage, and operator residual cleanly without dominating ML ranker
    penalty = op["slop_load"] * 8.0 + op["self_sabotage"] * 12.0 + op["distance"] * 2.5
    return round(base - penalty, 3)


def _snapshot_kept(state: dict) -> dict:
    return {bi: list(blk["kept"]) for bi, blk in enumerate(state["blocks"]) if blk["kind"] == "prose"}


def _restore_kept(state: dict, snap: dict):
    for bi, klist in snap.items():
        state["blocks"][bi]["kept"] = list(klist)


def _apply_assignment(state: dict, assignment: dict):
    for (bi, si), text in assignment.items():
        state["blocks"][bi]["kept"][si] = text


def run_ratchet(
    source_path: str,
    work_dir: str,
    fixed_path=None,
    model=None,
    rescue_model=None,
    escalation_model=None,
    ranker_model_path=None,
    bar: int = 94,
    floor: int = 85,
    top_k: int = 2,
    scan_interval: float = 9.5,
    block_mode: bool = False,
    short_mode: bool = False,
    use_meter: bool = True,
    max_rounds: int = 3,
    reset: bool = False,
    generator_fn=None,
    scanner_fn=None,
):
    os.makedirs(work_dir, exist_ok=True)
    state_path = os.path.join(work_dir, "kept.json")
    fixed_lines = open(fixed_path, encoding="utf-8").read().splitlines() if fixed_path else []
    fixed_set = {ln.strip() for ln in fixed_lines if ln.strip()}
    src_text = open(source_path, encoding="utf-8").read()

    primary_model = model or config.get_setting("SCRIBE_MODEL", "default_model", "gemini-4-hydrogen-low")
    sec_model = rescue_model or config.get_setting("SCRIBE_RESCUE_MODEL", "rescue_model", "gemini-4-carbon-low")
    esc_model = escalation_model if escalation_model is not None else config.get_setting("SCRIBE_ESCALATION_MODEL", "escalation_model", "claude-opus-5-5-low")
    gen_fn = generator_fn or call_cli_generator

    if ranker_model_path is None:
        auto_rk = config.get_setting("SCRIBE_RANKER_MODEL", "ranker_model_path", None)
        if auto_rk and os.path.isfile(str(auto_rk)):
            ranker_model_path = str(auto_rk)
    op_profile = edit_operator.load_profile_safe(config.get_setting("SCRIBE_OPERATOR_PROFILE", "operator_profile_path", None))

    if os.path.exists(state_path) and not reset:
        state = json.load(open(state_path, encoding="utf-8"))
        print(f"resuming {work_dir}: block={state['cursor_block']} sent={state['cursor_sent']} tries={state['tries']}", flush=True)
    else:
        parsed = split_blocks(src_text, fixed_lines)
        blocks = [
            b if b["kind"] == "fixed" else {
                "kind": "prose",
                "source_sentences": b["sentences"],
                "kept": list(b["sentences"]) if short_mode else [],
            }
            for b in parsed
        ]
        state = {
            "source": os.path.abspath(source_path),
            "fixed": os.path.abspath(fixed_path) if fixed_path else None,
            "bar": bar,
            "floor": floor,
            "short_mode": short_mode,
            "model": primary_model,
            "rescue_model": sec_model,
            "cursor_block": 0,
            "cursor_sent": 0,
            "tries": 0,
            "completed": False,
            "blocks": blocks,
        }
        save_state(work_dir, state)

    rb = local_ranker.load_model(ranker_model_path) if ranker_model_path else None
    meter_cli = None if (not use_meter or scanner_fn is not None) else CadenceMeterClient(timeout=90, min_scan_interval=scan_interval)
    scan_fn = scanner_fn or (meter_cli.scan_text if meter_cli is not None else None)

    if short_mode:
        editable = []
        for bi, blk in enumerate(state["blocks"]):
            if blk["kind"] != "prose":
                continue
            for si, orig in enumerate(blk["source_sentences"]):
                if orig.strip() not in fixed_set:
                    editable.append((bi, si, orig))

        eval_cache = {}

        def eval_doc(doc_text):
            if doc_text in eval_cache:
                return eval_cache[doc_text]
            if scan_fn is not None:
                state["tries"] += 1
                res = normalize_cadence_reading(scan_fn(doc_text))
                out = (extract_cadence_fraction(res), res)
                eval_cache[doc_text] = out
                return out
            sc = _combined_local_score(doc_text, rb, op_profile)
            pct = max(0, min(100, round(sc)))
            res = normalize_cadence_reading(
                {"cadence_score": pct, "blended_pct": 0, "synthetic_pct": max(0, 100 - pct), "words": len(doc_text.split()), "elapsed_s": 0.0},
                via="local",
            )
            out = (pct / 100.0, res)
            eval_cache[doc_text] = out
            return out

        def _ingest_model_map(mname, raw_map, pool, model_maps):
            valid_map = {}
            for idx, (bi, si, orig) in enumerate(editable):
                axes = {}
                for ax, v in (raw_map.get(idx) or {}).items():
                    if v and valid_candidate(v, orig):
                        axes[ax] = v
                        if v not in pool[(bi, si)]:
                            pool[(bi, si)].append(v)
                valid_map[idx] = axes
            model_maps[mname] = valid_map

        def _rank_positions(pool):
            top1_all, top1_alt, top2_alt = {}, {}, {}
            for bi, si, _orig in editable:
                cur = state["blocks"][bi]["kept"][si]
                scored_all = []
                for cand in pool[(bi, si)]:
                    dtxt = render_full_with_override(state, include_tables=False, replace_pos=(bi, si), replace_text=cand)
                    scored_all.append((_combined_local_score(dtxt, rb, op_profile), cand))
                scored_all.sort(key=lambda x: -x[0])
                top1_all[(bi, si)] = scored_all[0][1]
                alts = [c for _sc, c in scored_all if c != cur]
                top1_alt[(bi, si)] = alts[0] if alts else cur
                top2_alt[(bi, si)] = alts[1] if len(alts) > 1 else top1_alt[(bi, si)]
            # Joint greedy coordinate ascent on local ML ranker + edit operator
            snap0 = _snapshot_kept(state)
            _apply_assignment(state, top1_alt)
            for _pass in range(2):
                for bi, si, _orig in editable:
                    best_c = state["blocks"][bi]["kept"][si]
                    best_sc = _combined_local_score(render_full_with_override(state, include_tables=False), rb, op_profile)
                    for cand in pool[(bi, si)]:
                        if cand == best_c:
                            continue
                        dtxt = render_full_with_override(state, include_tables=False, replace_pos=(bi, si), replace_text=cand)
                        sc = _combined_local_score(dtxt, rb, op_profile)
                        if sc > best_sc + 1e-6:
                            best_sc = sc
                            best_c = cand
                    state["blocks"][bi]["kept"][si] = best_c
            local_greedy = {(bi, si): state["blocks"][bi]["kept"][si] for bi, si, _orig in editable}
            _restore_kept(state, snap0)
            return top1_all, top1_alt, top2_alt, local_greedy

        def _build_whole_doc_beams(pool, model_maps, top1_all, top1_alt, top2_alt, local_greedy, full_sweep: bool):
            beams = []
            if full_sweep:
                beams.append(("local-greedy", local_greedy))
                beams.append(("local-top1-alt", top1_alt))
                beams.append(("local-top1", top1_all))
                beams.append(("local-top2-alt", top2_alt))
                for mname, mmap in model_maps.items():
                    for ax in ("d", "c", "a", "b"):
                        assign = {}
                        hits = 0
                        for idx, (bi, si, _orig) in enumerate(editable):
                            cand = (mmap.get(idx) or {}).get(ax)
                            if cand:
                                assign[(bi, si)] = cand
                                hits += 1
                            else:
                                assign[(bi, si)] = top1_alt[(bi, si)]
                        if hits > 0:
                            beams.append((f"{mname}:axis-{ax}", assign))
                if len(model_maps) > 1:
                    for ax in ("d", "c", "a", "b"):
                        assign = {}
                        for idx, (bi, si, _orig) in enumerate(editable):
                            ax_cands = []
                            for mmap in model_maps.values():
                                c = (mmap.get(idx) or {}).get(ax)
                                if c and c not in ax_cands:
                                    ax_cands.append(c)
                            if not ax_cands:
                                assign[(bi, si)] = top1_alt[(bi, si)]
                            elif len(ax_cands) == 1:
                                assign[(bi, si)] = ax_cands[0]
                            else:
                                best_c = max(
                                    ax_cands,
                                    key=lambda c: _combined_local_score(
                                        render_full_with_override(state, include_tables=False, replace_pos=(bi, si), replace_text=c),
                                        rb,
                                        op_profile,
                                    ),
                                )
                                assign[(bi, si)] = best_c
                        beams.append((f"merged:axis-{ax}", assign))
            else:
                beams.append(("local-greedy", local_greedy))
                beams.append(("local-top1", top1_all))
                beams.append(("local-top1-alt", top1_alt))
            return beams

        full_seed = render_full_with_override(state, include_tables=False)
        best_val, best_res = eval_doc(full_seed)
        base_local_score = _combined_local_score(full_seed, rb, op_profile)
        best_local_tie = (base_local_score, None)
        print(f"short-mode baseline: cadence={best_res['cadence_score']}% local={base_local_score:.1f} ({len(editable)} editable sentences)", flush=True)

        rounds = max(1, int(max_rounds))
        working_seed_snap = None
        for rnd in range(1, rounds + 1):
            if not editable or best_val * 100.0 >= bar:
                break
            saved_best_snap = _snapshot_kept(state)
            if working_seed_snap is not None and best_val * 100.0 < 10.0:
                _restore_kept(state, working_seed_snap)
            cur_doc = render_full_with_override(state, include_tables=False)
            cur_sents = [state["blocks"][bi]["kept"][si] for bi, si, _ in editable]
            _restore_kept(state, saved_best_snap)

            cue = "" if rnd == 1 else edit_operator.plain_editorial_cue(cur_doc, profile=op_profile)
            pool = {(bi, si): [state["blocks"][bi]["kept"][si]] for bi, si, _ in editable}
            model_maps = {}

            try:
                var_map = gen_fn(cur_sents, cur_doc, model=primary_model, rescue_note=cue) if cue else gen_fn(cur_sents, cur_doc, model=primary_model)
                _ingest_model_map(primary_model, var_map, pool, model_maps)
            except Exception as e:
                print(f"  round {rnd} primary err: {e}", flush=True)

            if sec_model and best_val * 100.0 < bar:
                try:
                    sec_cue = edit_operator.plain_editorial_cue(cur_doc, profile=op_profile)
                    rmap = gen_fn(cur_sents, cur_doc, model=sec_model, rescue_note=sec_cue)
                    _ingest_model_map(sec_model, rmap, pool, model_maps)
                except Exception as e:
                    print(f"  round {rnd} rescue err: {e}", flush=True)

            round_improved = False
            tried_beam_docs = {render_full_with_override(state, include_tables=False)}

            def _try_beams(beam_list, max_scans=None):
                nonlocal best_val, best_res, round_improved, best_local_tie
                ranked_beams = []
                seen_batch = set()
                for lbl, assign in beam_list:
                    snap = _snapshot_kept(state)
                    _apply_assignment(state, assign)
                    cand_doc = render_full_with_override(state, include_tables=False)
                    _restore_kept(state, snap)
                    if cand_doc in tried_beam_docs or cand_doc in seen_batch:
                        continue
                    seen_batch.add(cand_doc)
                    lsc = _combined_local_score(cand_doc, rb, op_profile)
                    ranked_beams.append((lsc, lbl, assign, cand_doc))
                ranked_beams.sort(key=lambda x: -x[0])
                selected = ranked_beams[:max_scans] if max_scans is not None else ranked_beams
                for lsc, lbl, assign, cand_doc in selected:
                    if best_val * 100.0 >= bar:
                        break
                    snap = _snapshot_kept(state)
                    _apply_assignment(state, assign)
                    tried_beam_docs.add(cand_doc)
                    val, res = eval_doc(cand_doc)
                    print(f"  round {rnd} beam[{lbl}]: cadence={res['cadence_score']}% (local={lsc:.1f})", flush=True)
                    if val <= 0.001 and lsc > best_local_tie[0] + 0.1 and lint.lint_text(cand_doc)["flagged"] == 0:
                        best_local_tie = (lsc, _snapshot_kept(state))
                    if val > best_val + 0.001:
                        best_val, best_res = val, res
                        round_improved = True
                        save_state(work_dir, state)
                    else:
                        _restore_kept(state, snap)

            # Multi-sentence whole-document beam jumps (full sweep pre-ranked locally when below floor)
            top1_all, top1_alt, top2_alt, local_greedy = _rank_positions(pool)
            beams = _build_whole_doc_beams(pool, model_maps, top1_all, top1_alt, top2_alt, local_greedy, full_sweep=(best_val * 100.0 < floor))
            _try_beams(beams, max_scans=5 if best_val * 100.0 < floor else 2)

            # Escalate to 3rd model if still below floor after primary + rescue beams
            if best_val * 100.0 < floor and esc_model and esc_model not in model_maps:
                try:
                    esc_cue = (
                        "Rewrite each sentence freshly in direct plain bench speech with ordinary verbs and natural spoken joins; unpack dense noun stacks into plain clauses. "
                        + edit_operator.plain_editorial_cue(cur_doc, profile=op_profile)
                    )
                    emap = gen_fn(cur_sents, cur_doc, model=esc_model, rescue_note=esc_cue)
                    _ingest_model_map(esc_model, emap, pool, model_maps)
                    top1_all, top1_alt, top2_alt, local_greedy = _rank_positions(pool)
                    esc_beams = [("esc-local-greedy", local_greedy)]
                    for ax in ("d", "c", "a", "b"):
                        assign = {}
                        hits = 0
                        for idx, (bi, si, _orig) in enumerate(editable):
                            cand = (model_maps[esc_model].get(idx) or {}).get(ax)
                            if cand:
                                assign[(bi, si)] = cand
                                hits += 1
                            else:
                                assign[(bi, si)] = top1_alt[(bi, si)]
                        if hits > 0:
                            esc_beams.append((f"{esc_model}:axis-{ax}", assign))
                    esc_beams.extend([("esc-top1-alt", top1_alt), ("esc-top2-alt", top2_alt)])
                    _try_beams(esc_beams, max_scans=4)
                except Exception as e:
                    print(f"  round {rnd} escalation({esc_model}) err: {e}", flush=True)

            # Paragraph-group multi-sentence beam jumps if still below floor
            if best_val * 100.0 < floor:
                para_groups = {}
                for idx, (bi, si, _orig) in enumerate(editable):
                    para_groups.setdefault(bi, []).append((idx, bi, si))
                group_slices = [grp for grp in para_groups.values() if len(grp) >= 2]
                if not group_slices and len(editable) >= 4:
                    mid = len(editable) // 2
                    group_slices = [
                        [(i, editable[i][0], editable[i][1]) for i in range(mid)],
                        [(i, editable[i][0], editable[i][1]) for i in range(mid, len(editable))],
                    ]
                grp_beams = []
                for gi, grp in enumerate(group_slices):
                    for lbl_prefix, src_assign in (("greedy", local_greedy), ("top1-alt", top1_alt)):
                        grp_beams.append((f"grp{gi}:{lbl_prefix}", {(bi, si): src_assign[(bi, si)] for _idx, bi, si in grp}))
                    for mname, mmap in model_maps.items():
                        for ax in ("d", "c"):
                            g_assign = {}
                            hits = 0
                            for idx, bi, si in grp:
                                c = (mmap.get(idx) or {}).get(ax)
                                if c:
                                    g_assign[(bi, si)] = c
                                    hits += 1
                                else:
                                    g_assign[(bi, si)] = top1_alt[(bi, si)]
                            if hits > 0:
                                grp_beams.append((f"grp{gi}:{mname}:axis-{ax}", g_assign))
                _try_beams(grp_beams, max_scans=2)

            # If still stuck on a near-zero plateau with many sentences, carry best local-greedy seed forward to next round instead of burning 1-sentence scans
            if best_val * 100.0 < 10.0 and len(editable) > 4:
                if rnd < rounds:
                    snap_seed = _snapshot_kept(state)
                    _apply_assignment(state, local_greedy)
                    working_seed_snap = _snapshot_kept(state)
                    _restore_kept(state, snap_seed)
                    print(f"  round {rnd} at {best_res['cadence_score']}% plateau; advancing local-greedy seed to round {rnd + 1}", flush=True)
                    continue
                if best_val * 100.0 < 5.0 and len(editable) > 8:
                    print(f"  round {rnd} still at {best_res['cadence_score']}% plateau across {len(editable)} sentences; skipping 1-sentence hill-climb", flush=True)
                    break

            # Recursive sentence-by-sentence hill-climb across the whole piece
            for bi, si, orig in editable:
                if best_val * 100.0 >= bar:
                    break
                cur = state["blocks"][bi]["kept"][si]
                alts = [c for c in pool[(bi, si)] if c != cur]
                scored = []
                for cand in alts:
                    dtxt = render_full_with_override(state, include_tables=False, replace_pos=(bi, si), replace_text=cand)
                    scored.append((_combined_local_score(dtxt, rb, op_profile), cand))
                scored.sort(key=lambda x: -x[0])
                for rsc, cand in scored[:top_k]:
                    dtxt = render_full_with_override(state, include_tables=False, replace_pos=(bi, si), replace_text=cand)
                    val, res = eval_doc(dtxt)
                    if val > best_val + 0.001:
                        state["blocks"][bi]["kept"][si] = cand
                        best_val, best_res = val, res
                        round_improved = True
                        state["cursor_block"] = bi
                        state["cursor_sent"] = si + 1
                        save_state(work_dir, state)
                        print(f"  [r{rnd} b{bi}:s{si}] KEEP cadence={res['cadence_score']}% (local={rsc:.1f})", flush=True)
                        if best_val * 100.0 >= bar:
                            break
            if not round_improved and rnd >= 2:
                break

        if best_val <= 0.001 and best_local_tie[1] is not None:
            _restore_kept(state, best_local_tie[1])
            best_val, best_res = eval_doc(render_full_with_override(state, include_tables=False))
            print(f"  kept best local-ranked clean rewrite on 0% meter tie (local={best_local_tie[0]:.1f}, cadence={best_res['cadence_score']}%)", flush=True)

        kept_md = os.path.join(work_dir, "kept.md")
        kept_txt = open(kept_md, encoding="utf-8").read()
        fd = factdiff.diff_texts(src_text, kept_txt)
        missing_fixed = [ln for ln in fixed_set if ln not in kept_txt]
        meter_ok = (not use_meter) or (extract_cadence_score(best_res) >= float(bar))
        fd_ok = bool(fd.get("ok"))
        fixed_ok = len(missing_fixed) == 0
        passed = meter_ok and fd_ok and fixed_ok
        status = "DONE" if passed else "HOLD"
        reasons = []
        if not meter_ok:
            reasons.append(f"cadence={best_res['cadence_score']}<bar={bar}")
        if not fd_ok:
            reasons.append("factdiff_failed")
        if not fixed_ok:
            reasons.append(f"missing_fixed={len(missing_fixed)}")

        state["completed"] = passed
        state["status"] = status
        state["hold_reasons"] = reasons
        save_state(work_dir, state)

        meter_line = (
            f"cadence {best_res['cadence_score']}  blended {best_res['blended_pct']}  synthetic {best_res['synthetic_pct']} ({best_res['words']} words, {best_res['elapsed_s']}s, via={best_res.get('via', 'direct')})"
            if scan_fn is not None
            else "skipped (test_offline_meter_env)"
        )
        summary = (
            f"{status} | {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
            f"mode: short\n"
            f"model: {primary_model} (rescue: {sec_model})\n"
            f"kept_md: {kept_md}\n"
            f"tries: {state['tries']}\n"
            f"cadence_meter: {meter_line}\n"
            f"factdiff: {factdiff.format_diff(fd)}\n"
            f"fixed_text: {'OK' if fixed_ok else f'MISSING {len(missing_fixed)}'}\n"
            + (f"reasons: {', '.join(reasons)}\n" if reasons else "")
        )
        done_path = os.path.join(work_dir, "DONE")
        hold_path = os.path.join(work_dir, "HOLD")
        if passed:
            if os.path.exists(hold_path):
                os.remove(hold_path)
            open(done_path, "w", encoding="utf-8").write(summary)
        else:
            if os.path.exists(done_path):
                os.remove(done_path)
            open(hold_path, "w", encoding="utf-8").write(summary)
        print("\n" + summary, flush=True)
        return {"ok": passed, "status": status, "reasons": reasons, "cadence_score": best_res.get("cadence_score"), "summary": summary}

    def rank_for_sentence(orig, dials, bi):
        cands = [("orig", orig)] + [(k, v) for k, v in dials.items() if v and v != orig]
        ranked, seen = [], set()
        for lbl, cand in cands:
            if cand in seen or not valid_candidate(cand, orig):
                continue
            seen.add(cand)
            sdoc = render_document(state, include_tables=False, upto_block=bi, extra_block_idx=bi, extra_sentences=[cand])
            tail_w = " ".join(sdoc.split()[-220:])
            sc = _combined_local_score(tail_w, rb, op_profile)
            ranked.append((sc, lbl, cand))
        if not ranked:
            ranked = [(0.0, "orig", orig)]
        ranked.sort(key=lambda x: -x[0])
        return ranked

    gen_errors = []
    for bi in range(state["cursor_block"], len(state["blocks"])):
        blk = state["blocks"][bi]
        if blk["kind"] == "fixed":
            state["cursor_block"] = bi + 1
            state["cursor_sent"] = 0
            save_state(work_dir, state)
            continue

        start_si = state["cursor_sent"] if bi == state["cursor_block"] else 0
        rem = blk["source_sentences"][start_si:]
        if not rem:
            state["cursor_block"] = bi + 1
            state["cursor_sent"] = 0
            save_state(work_dir, state)
            continue

        prev_ctx = render_document(state, include_tables=False, upto_block=bi)
        print(f"\nblock {bi} ({len(rem)} sentences) -> {primary_model}", flush=True)
        var_map = gen_fn(rem, prev_ctx, model=primary_model)

        top_para, top_labels = [], []
        for rel_i, orig in enumerate(rem):
            if orig.strip() in fixed_set:
                top_para.append(orig)
                top_labels.append("fixed")
            else:
                rk = rank_for_sentence(orig, var_map.get(rel_i, {}), bi)
                top_para.append(rk[0][2])
                top_labels.append(rk[0][1])

        para_doc = render_document(state, include_tables=False, upto_block=bi, extra_block_idx=bi, extra_sentences=top_para)
        if not use_meter or len(para_doc.split()) < MIN_SCAN_WORDS:
            blk["kept"].extend(top_para)
            state["cursor_block"] = bi + 1
            state["cursor_sent"] = 0
            save_state(work_dir, state)
            print(f"  kept locally axes={top_labels}", flush=True)
            continue

        state["tries"] += 1
        para_res = normalize_cadence_reading(scan_fn(para_doc))
        para_hum = extract_cadence_score(para_res)
        print(f"  pass-1 cadence={para_hum:.0f}% ({para_res['elapsed_s']}s) axes={top_labels}", flush=True)
        if para_hum >= bar:
            blk["kept"].extend(top_para)
            state["cursor_block"] = bi + 1
            state["cursor_sent"] = 0
            save_state(work_dir, state)
            continue

        merged_map = {i: dict(var_map.get(i, {})) for i in range(len(rem))}
        best_hum, best_para = para_hum, top_para
        if sec_model:
            try:
                sec_cue = edit_operator.plain_editorial_cue(para_doc, profile=op_profile)
                rmap = gen_fn(rem, prev_ctx, model=sec_model, rescue_note=sec_cue)
                for i in range(len(rem)):
                    for k, v in rmap.get(i, {}).items():
                        merged_map[i][f"r_{k}"] = v
                r_para = [orig if orig.strip() in fixed_set else rank_for_sentence(orig, {f"r_{k}": v for k, v in rmap.get(i, {}).items()}, bi)[0][2] for i, orig in enumerate(rem)]
                r_doc = render_document(state, include_tables=False, upto_block=bi, extra_block_idx=bi, extra_sentences=r_para)
                state["tries"] += 1
                r_res = normalize_cadence_reading(scan_fn(r_doc))
                r_hum = extract_cadence_score(r_res)
                print(f"  pass-2 cadence={r_hum:.0f}% ({r_res['elapsed_s']}s)", flush=True)
                if r_hum > best_hum:
                    best_hum, best_para = r_hum, r_para
                if best_hum >= bar:
                    blk["kept"].extend(best_para)
                    state["cursor_block"] = bi + 1
                    state["cursor_sent"] = 0
                    save_state(work_dir, state)
                    continue
            except Exception as e:
                gen_errors.append(f"block {bi} pass-2: {e}")
                print(f"  pass-2 err: {e}", flush=True)

        if block_mode or len(rem) <= 1:
            blk["kept"].extend(best_para)
            state["cursor_block"] = bi + 1
            state["cursor_sent"] = 0
            save_state(work_dir, state)
            continue

        for rel_i, orig in enumerate(rem):
            si = start_si + rel_i
            if orig.strip() in fixed_set:
                blk["kept"].append(orig)
                state["cursor_block"] = bi
                state["cursor_sent"] = si + 1
                save_state(work_dir, state)
                continue
            rk = rank_for_sentence(orig, merged_map.get(rel_i, {}), bi)
            best = None
            for rsc, lbl, cand in rk[:top_k]:
                sdoc = render_document(state, include_tables=False, upto_block=bi, extra_block_idx=bi, extra_sentences=[cand])
                state["tries"] += 1
                res = normalize_cadence_reading(scan_fn(sdoc))
                hum = extract_cadence_score(res)
                if best is None or hum > best[0] or (hum == best[0] and rsc > best[1]):
                    best = (hum, rsc, lbl, cand)
                if hum >= bar:
                    break
            blk["kept"].append(best[3])
            state["cursor_block"] = bi
            state["cursor_sent"] = si + 1
            save_state(work_dir, state)
            print(f"  [b{bi}:s{si}] {best[2]} cadence={best[0]:.0f}%", flush=True)

        state["cursor_block"] = bi + 1
        state["cursor_sent"] = 0
        save_state(work_dir, state)

    kept_md = os.path.join(work_dir, "kept.md")
    kept_txt = open(kept_md, encoding="utf-8").read()
    fd = factdiff.diff_texts(src_text, kept_txt)
    missing_fixed = [ln for ln in fixed_set if ln not in kept_txt]
    fres = None
    meter_line = "skipped (test_offline_meter_env)"
    meter_ok = not use_meter
    if use_meter and scan_fn is not None:
        full_doc = render_document(state, include_tables=False, upto_block=len(state["blocks"]) - 1)
        fres = normalize_cadence_reading(scan_fn(full_doc))
        meter_ok = extract_cadence_score(fres) >= float(bar)
        meter_line = f"cadence {fres['cadence_score']}  blended {fres['blended_pct']}  synthetic {fres['synthetic_pct']} ({fres['words']} words, {fres['elapsed_s']}s, via={fres.get('via', 'direct')})"

    fd_ok = bool(fd.get("ok"))
    fixed_ok = len(missing_fixed) == 0
    errors_ok = len(gen_errors) == 0
    passed = meter_ok and fd_ok and fixed_ok and errors_ok
    status = "DONE" if passed else "HOLD"
    reasons = []
    if not meter_ok:
        cval = fres["cadence_score"] if fres else "unavailable"
        reasons.append(f"cadence={cval}<bar={bar}")
    if not fd_ok:
        reasons.append("factdiff_failed")
    if not fixed_ok:
        reasons.append(f"missing_fixed={len(missing_fixed)}")
    if not errors_ok:
        reasons.append(f"gen_errors={len(gen_errors)}")

    state["completed"] = passed
    state["status"] = status
    state["hold_reasons"] = reasons
    save_state(work_dir, state)

    summary = (
        f"{status} | {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
        f"model: {primary_model} (rescue: {sec_model})\n"
        f"kept_md: {kept_md}\n"
        f"tries: {state['tries']}\n"
        f"cadence_meter: {meter_line}\n"
        f"factdiff: {factdiff.format_diff(fd)}\n"
        f"fixed_text: {'OK' if fixed_ok else f'MISSING {len(missing_fixed)}'}\n"
        + (f"reasons: {', '.join(reasons)}\n" if reasons else "")
    )
    done_path = os.path.join(work_dir, "DONE")
    hold_path = os.path.join(work_dir, "HOLD")
    if passed:
        if os.path.exists(hold_path):
            os.remove(hold_path)
        open(done_path, "w", encoding="utf-8").write(summary)
    else:
        if os.path.exists(done_path):
            os.remove(done_path)
        open(hold_path, "w", encoding="utf-8").write(summary)
    print("\n" + summary, flush=True)
    return {"ok": passed, "status": status, "reasons": reasons, "cadence_score": (fres.get("cadence_score") if fres else None), "summary": summary}
    return summary
