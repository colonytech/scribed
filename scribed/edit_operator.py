#!/usr/bin/env python3
"""edit_operator.py: discourse-edit operator learned from local before/after pairs.

Models what the owner's hand actually does to a model draft as a computable vector operator
T: v(D_before) -> v(D_after) across 9 orthogonal structural & linguistic coordinates:

  1. pack_density       sentences per visual block (model walls-of-text -> breath-paced units)
  2. causal_density     explicit causal/mechanistic hinges per 100 words
  3. primitive_density  exact domain primitives & symbolic contractions (A/B, &) per 100 words
  4. slop_load          numbered wrappers, theatrical beats, emphatic fluff & hedges per 100 words
  5. self_sabotage      defensive self-undercutting, doubt-casting & claim retraction per 100 words
  6. anchor_index       concrete physical/cultural mental-model anchors per 100 words
  7. receipt_density    concrete quantitative receipts (numbers, ratios, orders, URLs) per 100 words
  8. cadence_var        sentence/unit length standard deviation (rhythmic contrast vs flat cadence)
  9. joiner_flow        natural joiner/bullet/relaxed-case openings fraction

Commands:
  python3 edit_operator.py learn                 parse all pairs, compute Δv_k & target v*, write operator-profile.json
  python3 edit_operator.py score FILE [FILE ...] score file(s) against learned operator target & emit rewrite plan
  python3 edit_operator.py diff BEFORE AFTER     compute exact vector transform Δv and token alignment between two files
  python3 edit_operator.py audit PATH [PATH ...] audit publishing surfaces (.md/.txt/.html/.json) for slop, self-doubt & residual
"""
from __future__ import annotations

import difflib
import json
import math
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_DIR = Path(os.environ.get("SCRIBE_CONFIG_DIR", str(Path.home() / ".config/scribed")))
KODAK_PAIR = Path(os.environ.get("SCRIBE_KODAK_PAIR", str(CONFIG_DIR / "pairs/before-after-p1.md")))
PAIRS_DIR = Path(os.environ.get("SCRIBE_PAIRS_DIR", str(CONFIG_DIR / "pairs")))
PROFILE_PATH = Path(os.environ.get("SCRIBE_OPERATOR_PROFILE", str(CONFIG_DIR / "operator-profile.json")))

WORD_RX = re.compile(r"[A-Za-z0-9]+(?:[/'’.-][A-Za-z0-9]+)*")
PLAIN_WORD_RX = re.compile(r"[a-z0-9']+")

CAUSAL_PATTERNS = [
    r"\bbecause\b",
    r"\bso\b",
    r"\bhowever\b",
    r"\bhowver\b",
    r"\bworks by\b",
    r"\bdepends on\b",
    r"\bachieved\b",
    r"\bcapped at\b",
    r"\bevaded\b",
    r"\bconverge\b",
    r"\bflattens\b",
    r"\bdiminishing returns\b",
    r"\bwithout erasure\b",
    r"\bno erasure\b",
    r"\bsplits\b",
    r"\bsince\b",
    r"\btherefore\b",
    r"\bturns\b",
]

PRIMITIVE_PATTERNS = [
    r"\b[A-Za-z0-9]+/[A-Za-z0-9]+(?:/[A-Za-z0-9]+)*\b",  # CPU/GPU, read/write/memory
    r"\s&\s",
    r"\bexact state contraction\w*\b",
    r"\binertia plane\b",
    r"\bload vector\b",
    r"\blandauer'?s limit\b",
    r"\breference frame\b",
    r"\bprimitive\b",
    r"\bdiminishing returns\b",
    r"\bnarrow optimization\w*\b",
    r"\bexponential ceiling\b",
    r"\bheat gradient\b",
    r"\bjoule\w*\b",
    r"\b[a-z0-9-]+\.[a-z0-9.-]+\.(?:org|com|io|dev|ai)\b",
    r"\b[a-z0-9-]+\.(?:org|com|io|dev|ai)\b",
]

SLOP_PATTERNS = [
    r"^\s*\d+\.\s+",  # numbered prose wrappers (1. ..., 2. ...)
    r"\bof course you would\b",
    r"\bthat'?s the part i find interesting\b",
    r"\bthe thing we were trying to\b",
    r"\bitself\b",
    r"\bliterally\b",
    r"\bright now\b",
    r"\bbuilt straight from\b",
    r"\bappreciate you\b",
    r"\bplain-english version\b",
    r"\bincredibly\b",
    r"\bfundamentally\b",
    r"\bremarkably\b",
    r"\bhere'?s (?:the|what|why|how)\b",
    r"\blet'?s\b",
    r"\bnot (?:just|only|merely)\b[^.!?\n]*\bbut\b",
]

SELF_SABOTAGE_PATTERNS = [
    r"\bshows? no gain\b",
    r"\bdoes not beat\b",
    r"\bdoes not prove\b",
    r"\bno fixed speed\b",
    r"\bonly in simulation\b",
    r"\bmerely\b",
    r"\bnothing more than\b",
    r"\bwe cannot claim\b",
    r"\bnot a claim\b",
    r"\bfalls? short of\b",
    r"\bremains to be seen\b",
    r"\bstrictly speaking\b",
    r"\bto be fair\b",
    r"\bcaveat\b",
    r"\bwe should be careful not to\b",
    r"\bimportant to note that\b",
    r"\bnot yet proven\b",
    r"\bcannot substitute for\b",
    r"\bstill below\b",
    r"\bon its own does not\b",
]

ANCHOR_PATTERNS = [
    r"\bthink of it as\b",
    r"\bwardrobe\b",
    r"\bnarnia\b",
    r"\bcloset\b",
    r"\bkodak\b",
    r"\b1926\b",
    r"\biphone\b",
    r"\bphotos\b",
    r"\byoung kid\b",
    r"\bamber center\b",
    r"\bblue outer shell\b",
    r"\bbright ring\b",
]

RECEIPT_PATTERNS = [
    r"\b\d+(?:\.\d+)?\s*[×xX]\b",
    r"\b10\s*\^\s*\d+\b",
    r"\b\d+(?:,\d{3})+\b",
    r"\b\d+(?:\.\d+)?\s*(?:%|kT|zJ|fJ|pJ|nJ|µJ|uJ|mW|W|MHz|GHz|Hz|nm|µm|um|mm|orders of magnitude|times)\b",
    r"\b(?:hundreds|thousands|millions|billions|trillions|orders of magnitude)\b",
    r"\b(?:19|20)\d{2}\b",
    r"\b[a-z0-9.-]+\.(?:org|com|io)\b",
]

JOINER_OPENERS = {"so", "and", "but", "however", "howver", "now", "if", "it's", "it", "this", "think", "in", "type", "run"}

FEATURES = [
    "pack_density",
    "causal_density",
    "primitive_density",
    "slop_load",
    "self_sabotage",
    "anchor_index",
    "receipt_density",
    "cadence_var",
    "joiner_flow",
]

# Weights normalizing scale differences across the 9 coordinates
WEIGHTS = {
    "pack_density": 1.2,
    "causal_density": 0.45,
    "primitive_density": 0.45,
    "slop_load": 1.5,
    "self_sabotage": 2.0,
    "anchor_index": 0.8,
    "receipt_density": 0.45,
    "cadence_var": 0.15,
    "joiner_flow": 2.0,
}


def clean_prose(text: str) -> str:
    lines = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        s = raw.strip()
        if s.startswith(">"):
            s = s[1:].strip()
        lines.append(s)
    return "\n".join(lines).strip()


def split_blocks(text: str) -> list[str]:
    blocks = []
    cur: list[str] = []
    for line in text.split("\n"):
        if line.strip():
            cur.append(line.strip())
        elif cur:
            blocks.append("\n".join(cur))
            cur = []
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def split_units(text: str) -> list[str]:
    units = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        # Remove leading bullet marker for unit length counting
        s_clean = re.sub(r"^[-*•]\s*", "", s)
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Za-z0-9\"“(])", s_clean)
        for p in parts:
            p = p.strip()
            if p:
                units.append(p)
    return units


def count_patterns(text: str, patterns: list[str], multiline: bool = False) -> int:
    flags = re.IGNORECASE | (re.MULTILINE if multiline else 0)
    total = 0
    for pat in patterns:
        total += len(re.findall(pat, text, flags))
    return total


def extract_vector(text: str) -> dict[str, float]:
    cleaned = clean_prose(text)
    words = WORD_RX.findall(cleaned)
    n_words = max(1, len(words))
    scale = 100.0 / n_words

    blocks = split_blocks(cleaned)
    units = split_units(cleaned)
    n_blocks = max(1, len(blocks))
    n_units = max(1, len(units))

    # 1. Clause-to-block packing density (sentences/units per visual block)
    pack_density = n_units / n_blocks

    # 2. Causal chain density per 100 words
    causal_density = count_patterns(cleaned, CAUSAL_PATTERNS) * scale

    # 3. Domain primitive & symbolic contraction density per 100 words
    primitive_density = count_patterns(cleaned, PRIMITIVE_PATTERNS) * scale

    # 4. Model slop / beat / numbered-wrapper load per 100 words
    slop_load = count_patterns(cleaned, SLOP_PATTERNS, multiline=True) * scale

    # 5. Defensive self-sabotage / claim-retraction / doubt-casting load per 100 words
    self_sabotage = count_patterns(cleaned, SELF_SABOTAGE_PATTERNS, multiline=True) * scale

    # 6. Concrete mental-model / physical world anchor index per 100 words
    anchor_index = count_patterns(cleaned, ANCHOR_PATTERNS) * scale

    # 7. Verified quantitative receipt density per 100 words
    receipt_density = count_patterns(cleaned, RECEIPT_PATTERNS) * scale

    # 8. Cadence variance (std dev of unit word lengths)
    unit_lens = [len(WORD_RX.findall(u)) for u in units] or [0]
    mean_len = sum(unit_lens) / len(unit_lens)
    cadence_var = math.sqrt(sum((l - mean_len) ** 2 for l in unit_lens) / len(unit_lens))

    # 9. Joiner & relaxed-flow ratio (joiner openers + flat bullet lines + lowercase openings)
    non_empty_lines = [l.strip() for l in cleaned.split("\n") if l.strip()]
    n_lines = max(1, len(non_empty_lines))
    flow_hits = 0
    for l in non_empty_lines:
        if re.match(r"^-\s*\S", l):
            flow_hits += 1
            continue
        first_tok = (WORD_RX.findall(l) or [""])[0]
        if first_tok.lower() in JOINER_OPENERS or (first_tok and first_tok[0].islower()):
            flow_hits += 1
    joiner_flow = flow_hits / n_lines

    return {
        "pack_density": round(pack_density, 3),
        "causal_density": round(causal_density, 3),
        "primitive_density": round(primitive_density, 3),
        "slop_load": round(slop_load, 3),
        "self_sabotage": round(self_sabotage, 3),
        "anchor_index": round(anchor_index, 3),
        "receipt_density": round(receipt_density, 3),
        "cadence_var": round(cadence_var, 3),
        "joiner_flow": round(joiner_flow, 3),
        "_words": len(words),
        "_blocks": len(blocks),
        "_units": len(units),
    }


def extract_before_after_from_md(path: Path) -> tuple[str, str] | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    m_before = re.search(r"^##\s+Before[^\n]*\n+(.*?)(?=^##\s+)", text, re.MULTILINE | re.DOTALL)
    m_after = re.search(r"^##\s+After[^\n]*\n+(.*?)(?=^##\s+|\Z)", text, re.MULTILINE | re.DOTALL)
    if not m_before or not m_after:
        return None

    def quoted_only(section: str) -> str:
        qs = [ln for ln in section.splitlines() if ln.strip().startswith(">")]
        return clean_prose("\n".join(qs)) if qs else clean_prose(section)

    before_raw = quoted_only(m_before.group(1))
    after_raw = quoted_only(m_after.group(1))
    # For Kodak pair, compare the first paragraph of Before against After (since After covers paragraph 1)
    if "Kodak" in path.name or "before-after-p1" in path.name:
        first_para = split_blocks(before_raw)[0] if split_blocks(before_raw) else before_raw
        before_raw = first_para
    return before_raw, after_raw


def token_alignment(before: str, after: str) -> dict[str, float]:
    tb = PLAIN_WORD_RX.findall(before.lower().replace("’", "'"))
    ta = PLAIN_WORD_RX.findall(after.lower().replace("’", "'"))
    sm = difflib.SequenceMatcher(None, tb, ta)
    matched = sum(b.size for b in sm.get_matching_blocks())
    return {
        "before_words": len(tb),
        "after_words": len(ta),
        "expansion_ratio": round(len(ta) / max(1, len(tb)), 3),
        "retention_of_before": round(matched / max(1, len(tb)), 3),
        "novel_share_in_after": round(1.0 - matched / max(1, len(ta)), 3),
    }


def diff_vectors(vb: dict[str, float], va: dict[str, float]) -> dict[str, float]:
    return {k: round(va[k] - vb[k], 3) for k in FEATURES}


def discover_pairs() -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    if KODAK_PAIR.is_file():
        found.append(("pair-01-kodak", KODAK_PAIR))
    if PAIRS_DIR.is_dir():
        for p in sorted(PAIRS_DIR.glob("*.md")):
            found.append((p.stem, p))
    return found


def cmd_learn() -> None:
    records = []
    for name, path in discover_pairs():
        ba = extract_before_after_from_md(path)
        if not ba:
            continue
        before, after = ba
        vb = extract_vector(before)
        va = extract_vector(after)
        dv = diff_vectors(vb, va)
        align = token_alignment(before, after)
        records.append({
            "name": name,
            "path": str(path),
            "before": vb,
            "after": va,
            "delta": dv,
            "alignment": align,
        })

    if not records:
        raise SystemExit("No before/after pairs found.")

    n = len(records)
    centroid_before = {k: round(sum(r["before"][k] for r in records) / n, 3) for k in FEATURES}
    centroid_after = {k: round(sum(r["after"][k] for r in records) / n, 3) for k in FEATURES}
    centroid_delta = {k: round(sum(r["delta"][k] for r in records) / n, 3) for k in FEATURES}

    # Target operating bounds: directional target from learned after-states + strict 0.0 ceilings
    target = dict(centroid_after)
    target["slop_load"] = 0.0
    target["self_sabotage"] = 0.0
    target["pack_density"] = min(2.0, centroid_after["pack_density"])
    target["receipt_density"] = max(2.0, centroid_after["receipt_density"])

    profile = {
        "schema": "scribed.operator.v2",
        "pair_count": n,
        "features": FEATURES,
        "weights": WEIGHTS,
        "centroid_before": centroid_before,
        "centroid_after": centroid_after,
        "centroid_delta": centroid_delta,
        "target": target,
        "pairs": records,
    }
    PROFILE_PATH.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Learned discourse-edit operator from {n} pair(s) -> {PROFILE_PATH}")
    print("\nMean transformation operator Δv = v(owner) - v(model):")
    for k in FEATURES:
        print(f"  {k:18s}  model {centroid_before[k]:6.3f}  ->  owner {centroid_after[k]:6.3f}  (Δ {centroid_delta[k]:+6.3f})")
    print("\nPairwise token alignment:")
    for r in records:
        al = r["alignment"]
        print(
            f"  {r['name']:32s}  {al['before_words']} -> {al['after_words']} words "
            f"(×{al['expansion_ratio']:.2f}, kept {al['retention_of_before']*100:.0f}% of model skeleton, "
            f"{al['novel_share_in_after']*100:.0f}% new mechanism/voice)"
        )


def load_profile() -> dict:
    if not PROFILE_PATH.is_file():
        return load_profile_safe()
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def evaluate_residual(vec: dict[str, float], prof: dict) -> tuple[float, list[tuple[str, str, float]]]:
    """Compute directional distance to the owner manifold (penalizing deficit on positive axes
    and excess on negative axes like slop_load and pack_density)."""
    target = prof["target"]
    weights = prof["weights"]
    actions: list[tuple[str, str, float]] = []
    sq_sum = 0.0

    # Directional deficits (0 if already at or past target in the owner's direction)
    checks = [
        ("self_sabotage", "max", target.get("self_sabotage", 0.0), "ELIMINATE_SELF_SABOTAGE",
         "Remove defensive self-undercutting, doubt-casting, and claim-retraction phrasing; state verified gains affirmatively."),
        ("slop_load", "max", target["slop_load"], "STRIP_SLOP_AND_WRAPPERS",
         "Remove numbered prose wrappers (1./2./3.), theatrical beats, hedges, and emphatic filler."),
        ("pack_density", "max", target["pack_density"], "UNPACK_STANZAS",
         "Break dense multi-sentence paragraphs into breath-paced single-thought lines or flat '-' visual points."),
        ("causal_density", "min", target["causal_density"], "UNFOLD_CAUSAL_CHAIN",
         "Unfold the hidden mechanism (because / works by / depends on / capped at / no erasure) instead of stating bare results."),
        ("primitive_density", "min", target["primitive_density"], "CONTRACT_TO_PRIMITIVES",
         "Swap vague lay paraphrases for exact domain primitives and slash/ampersand contractions (e.g., read/write/memory, CPU/GPU, inertia plane)."),
        ("anchor_index", "min", target["anchor_index"], "ANCHOR_CONCRETE_ISOMORPHISM",
         "Anchor the abstract bound in one concrete physical/human-world mental model right after the causal payoff."),
        ("receipt_density", "min", target["receipt_density"], "INJECT_VERIFIED_RECEIPTS",
         "Attach exact verified numbers, orders of magnitude, or live URLs directly at the payoff line."),
        ("cadence_var", "min", target["cadence_var"], "VARY_CADENCE",
         "Alternate short punch lines with longer cascading causal chains instead of uniform sentence lengths."),
        ("joiner_flow", "min", target["joiner_flow"], "RELAX_JOINER_FLOW",
         "Let thoughts flow with natural joiners (so / however / and) and relaxed rhythm instead of stiff standalone transitions."),
    ]

    for feat, mode, bound, op_name, guidance in checks:
        val = vec.get(feat, 0.0)
        deficit = max(0.0, val - bound) if mode == "max" else max(0.0, bound - val)
        w_def = deficit * weights.get(feat, 1.0)
        sq_sum += w_def * w_def
        if deficit > 0.05:
            actions.append((op_name, f"{feat}={val:.2f} (target {'<=' if mode == 'max' else '>='} {bound:.2f}): {guidance}", round(w_def, 3)))

    actions.sort(key=lambda x: -x[2])
    return round(math.sqrt(sq_sum), 3), actions


def extract_surface_prose(path: Path) -> str:
    """Extract human-readable copy from Markdown, plain text, HTML, or JSON publishing surfaces."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    suf = path.suffix.lower()
    if suf == ".json":
        try:
            obj = json.loads(raw)
        except ValueError:
            return raw
        parts: list[str] = []
        def walk(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if k.lower() in ("summary", "description", "lede", "subtitle", "text", "body", "note", "tagline", "copy") and isinstance(v, str):
                        parts.append(v)
                    else:
                        walk(v)
            elif isinstance(x, list):
                for item in x:
                    walk(item)
        walk(obj)
        return "\n\n".join(parts) if parts else raw
    if suf in (".html", ".htm"):
        stripped = re.sub(r"<(script|style|svg|noscript|head|nav)\b[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
        stripped = re.sub(r"<(?:/p|/div|/li|/h[1-6]|/section|/article|/tr|/blockquote)\b[^>]*>", "\n\n", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"<br\s*/?>", "\n", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        stripped = re.sub(r"&nbsp;", " ", stripped)
        stripped = re.sub(r"&amp;", "&", stripped)
        stripped = re.sub(r"&mdash;|&ndash;", " — ", stripped)
        blocks = []
        for chunk in re.split(r"\n{2,}", stripped):
            clean_lines = [" ".join(l.split()) for l in chunk.splitlines()]
            clean_lines = [l for l in clean_lines if len(l.split()) >= 3]
            if clean_lines:
                blocks.append("\n".join(clean_lines))
        return "\n\n".join(blocks)
    # Markdown / text: drop fenced code blocks and tables
    out = []
    in_code = False
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or s.startswith("|") or s.startswith("<!--"):
            continue
        out.append(line)
    return "\n".join(out)


def find_pattern_hits(text: str, patterns: list[str]) -> list[str]:
    hits = []
    for pat in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE | re.MULTILINE):
            snippet = m.group(0).strip()
            if snippet and snippet not in hits:
                hits.append(snippet)
    return hits


def cmd_score(files: list[str]) -> None:
    prof = load_profile()
    for f in files:
        text = extract_surface_prose(Path(f))
        vec = extract_vector(text)
        dist, actions = evaluate_residual(vec, prof)
        print(
            f"op_dist {dist:5.3f}  "
            f"sab {vec['self_sabotage']:.2f}  slop {vec['slop_load']:.2f}  "
            f"pack {vec['pack_density']:.2f}  cause {vec['causal_density']:.2f}  "
            f"prim {vec['primitive_density']:.2f}  anch {vec['anchor_index']:.2f}  "
            f"rcpt {vec['receipt_density']:.2f}  flow {vec['joiner_flow']:.2f}  "
            f"({vec['_words']}w)  {os.path.basename(f)}"
        )
        for op_name, detail, penalty in actions:
            print(f"  [{penalty:5.2f}] {op_name}: {detail}")


def cmd_audit(paths: list[str]) -> None:
    prof = load_profile()
    targets: list[Path] = []
    for raw in paths:
        p = Path(os.path.expanduser(raw))
        if p.is_file():
            targets.append(p)
        elif p.is_dir():
            for ext in ("*.md", "*.txt", "*.html", "*.json"):
                for f in sorted(p.rglob(ext)):
                    if any(skip in f.parts for skip in ("node_modules", ".git", ".wrangler", "dist", "__pycache__")):
                        continue
                    targets.append(f)
    if not targets:
        raise SystemExit("No publishing surface files found.")
    rows = []
    for f in targets:
        prose = extract_surface_prose(f)
        vec = extract_vector(prose)
        if vec["_words"] < 20:
            continue
        dist, actions = evaluate_residual(vec, prof)
        sab_hits = find_pattern_hits(prose, SELF_SABOTAGE_PATTERNS)
        slop_hits = find_pattern_hits(prose, SLOP_PATTERNS)
        rows.append((vec["self_sabotage"], vec["slop_load"], dist, f, vec, sab_hits, slop_hits, actions))

    rows.sort(key=lambda r: (-r[0], -r[1], -r[2]))
    print(f"SCRIBED SURFACE AUDIT ({len(rows)} surfaces) — ranked by self_sabotage, slop_load, op_dist:")
    print(f"{'SAB':>5s}  {'SLOP':>5s}  {'DIST':>6s}  {'PACK':>5s}  {'CAUSE':>5s}  {'RCPT':>5s}  {'WORDS':>5s}  SURFACE")
    for sab, slop, dist, f, vec, sab_hits, slop_hits, actions in rows:
        print(f"{sab:5.2f}  {slop:5.2f}  {dist:6.2f}  {vec['pack_density']:5.2f}  {vec['causal_density']:5.2f}  {vec['receipt_density']:5.2f}  {vec['_words']:5d}  {f}")
        if sab_hits:
            print(f"       SELF-DOUBT hits: {', '.join(sab_hits[:8])}")
        if slop_hits:
            print(f"       SLOP hits      : {', '.join(slop_hits[:8])}")
        elif actions:
            top_op, top_detail, _ = actions[0]
            print(f"       TOP TRANSFORM  : {top_op} ({top_detail.split(':')[0]})")


def cmd_diff(before_path: str, after_path: str) -> None:
    tb = Path(before_path).read_text(encoding="utf-8", errors="replace")
    ta = Path(after_path).read_text(encoding="utf-8", errors="replace")
    vb = extract_vector(tb)
    va = extract_vector(ta)
    dv = diff_vectors(vb, va)
    al = token_alignment(tb, ta)
    prof = load_profile()
    db, _ = evaluate_residual(vb, prof)
    da, _ = evaluate_residual(va, prof)
    print(f"Operator diff: {os.path.basename(before_path)} -> {os.path.basename(after_path)}")
    print(f"  op_dist: {db:.3f} -> {da:.3f} (Δ {da - db:+.3f})")
    print(
        f"  tokens : {al['before_words']} -> {al['after_words']} "
        f"(×{al['expansion_ratio']:.2f}, retained {al['retention_of_before']*100:.0f}%, novel {al['novel_share_in_after']*100:.0f}%)"
    )
    for k in FEATURES:
        print(f"  {k:18s}  {vb[k]:6.3f} -> {va[k]:6.3f}  (Δ {dv[k]:+6.3f})")


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    cmd = argv[0]
    if cmd in ("learn", "build", "calibrate"):
        cmd_learn()
        return 0
    if cmd in ("score", "diagnose") and len(argv) >= 2:
        cmd_score(argv[1:])
        return 0
    if cmd == "audit" and len(argv) >= 2:
        cmd_audit(argv[1:])
        return 0
    if cmd in ("diff", "diff-op") and len(argv) == 3:
        cmd_diff(argv[1], argv[2])
        return 0
    if os.path.isfile(cmd):
        cmd_score(argv)
        return 0
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))


DEFAULT_OPERATOR_PROFILE = {
    "schema": "scribed.operator.v2",
    "features": [
        "pack_density", "causal_density", "primitive_density",
        "slop_load", "self_sabotage", "anchor_index",
        "receipt_density", "cadence_var", "joiner_flow",
    ],
    "weights": {
        "pack_density": 1.2, "causal_density": 0.45, "primitive_density": 0.45,
        "slop_load": 1.5, "self_sabotage": 2.0, "anchor_index": 0.8,
        "receipt_density": 0.45, "cadence_var": 0.15, "joiner_flow": 2.0,
    },
    "target": {
        "pack_density": 2.0, "causal_density": 0.0, "primitive_density": 0.0,
        "slop_load": 0.0, "self_sabotage": 0.0, "anchor_index": 0.0,
        "receipt_density": 0.0, "cadence_var": 0.0, "joiner_flow": 0.0,
    },
}


def load_profile_safe(profile_path=None):
    p = Path(profile_path) if profile_path else PROFILE_PATH
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return DEFAULT_OPERATOR_PROFILE


def score_text_residual(text: str, profile=None) -> dict:
    prof = profile or load_profile_safe()
    feats = extract_vector(text)
    target = prof.get("target", DEFAULT_OPERATOR_PROFILE["target"])
    weights = prof.get("weights", DEFAULT_OPERATOR_PROFILE["weights"])
    dist_sq = 0.0
    deltas = {}
    for k, w in weights.items():
        val = float(feats.get(k, 0.0))
        tgt = float(target.get(k, 0.0))
        # One-sided penalty for "higher is better" coordinates so strong receipts/anchors are rewarded
        if k in ("causal_density", "primitive_density", "anchor_index", "receipt_density", "joiner_flow"):
            diff = max(0.0, tgt - val)
        elif k in ("slop_load", "self_sabotage"):
            diff = max(0.0, val - tgt)
        elif k == "pack_density":
            diff = max(0.0, val - tgt)
        else:
            diff = abs(val - tgt) * 0.25
        deltas[k] = round(diff, 3)
        dist_sq += w * (diff ** 2)
    dist = math.sqrt(dist_sq)
    return {
        "distance": round(dist, 3),
        "slop_load": round(float(feats.get("slop_load", 0.0)), 3),
        "self_sabotage": round(float(feats.get("self_sabotage", 0.0)), 3),
        "pack_density": round(float(feats.get("pack_density", 0.0)), 3),
        "deltas": deltas,
    }


def plain_editorial_cue(text: str, profile=None) -> str:
    """Return a pure editorial refinement cue without mentioning detectors, scores, or tool names."""
    sc = score_text_residual(text, profile=profile)
    cues = []
    if sc["slop_load"] > 0.0 or sc["self_sabotage"] > 0.0:
        cues.append("remove framing, filler adjectives, hedges, and restating closers")
    if sc["pack_density"] > 2.4:
        cues.append("keep blocks short and direct (1 to 3 sentences per paragraph)")
    if sc["deltas"].get("causal_density", 0.0) > 1.0:
        cues.append("state the direct physical cause and effect in plain everyday verbs")
    if not cues:
        cues.append("use shorter plain bench sentences and ordinary spoken verbs")
    return "Focus on this pass: " + "; ".join(cues) + "."
