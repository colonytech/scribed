"""Sentence-level slop, frame, hedge, brand-case, and corpus overlap checks."""
import os
import re

LINT_RULES = [
    ("ANNOUNCE", "announces what comes next",
     r"^(here'?s (what|why|how|the thing)|let'?s look at|there'?s another (result|example)|next up)\b"),
    ("GRADE", "grades its own prose",
     r"\b(importantly|interestingly|crucially|notably|remarkably|surprisingly|significantly)\b"
     r"|\b(enormously|incredibly|extremely|truly|deeply|fundamentally|genuinely|extraordinar(y|ily)|profound(ly)?) \w+"),
    ("SUM-UP", "repeats or sums up what was just said",
     r"^that'?s (the|what|why|how|where|real|it|a)\b|^(so there'?s|in short|in other words|put simply|put another way|the point is|the upshot)\b"
     r"|\btells us (something|that)\b|\bwhat (this|that|it) (means|shows|tells us)\b"
     r"|^(that|this) (matters|is why|was useful|was the|is the|means)\b"
     r"|\b(comes down to|at the end of the day)\b"),
    ("READER", "addresses the reader",
     r"\b(think about (that|it|this)|imagine (that|a|an|you)|consider (that|this|how)|notice (that|how)|note that|remember that)\b"
     r"|\byou (might|may) (think|wonder|ask|expect)\b|\bas you can see\b|\bif you think about it\b"),
    ("CONTRAST", "staged contrast for effect",
     r"\bnot (because|just|only|merely|simply)\b[^.]*\bbut\b|\bit'?s not (about )?[^.,]*, it'?s\b|\bisn'?t (about|just)\b[^.]*\bit'?s\b"),
    ("FRAME", "frames instead of stating",
     r"^[A-Za-z][A-Za-z'-]*(\s+[A-Za-z'-]+){0,3}:\s"
     r"|^(one|an|another|the) (application|use|lesson|takeaway|upshot|answer|trick|catch|result)\b"),
    ("HEDGE", "hedges",
     r"\b(perhaps|arguably|in some sense|in a sense|in a way|more or less|to some extent)\b"),
    ("VAGUE", "uncheckable filler",
     r"\bsomething (different|deeper|bigger|more|else)\b"
     r"|\b(speaks to|the heart of|at its core|a whole new|the bigger picture)\b"),
    ("EM-DASH", "em-dash cadence",
     r"\u2014"),
    ("SYMMETRICAL-PAIR", "staged symmetrical closing pair",
     r"\b(stayed|remained)\b[^.]{1,40}\.\s+[A-Z][^.]{1,40}\b(changed|moved|shifted)\b"),
    ("INFLATED-ADJ", "inflated descriptive adjective",
     r"\b(seamless|seamlessly|transformative|groundbreaking|revolutionary|paradigm-shifting|unprecedented|staggering|remarkable|compelling|elegant|elegantly|effortless|effortlessly|profound|profoundly|robust|holistic)\b"),
]

PLATE_CAPTION_RE = re.compile(r"^Plate\s+[IVX]+\.")


def prose_sentences(text: str):
    out = []
    in_code = False
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s or s.startswith(("#", "|", "![", "<", "---")) or PLATE_CAPTION_RE.match(s):
            continue
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(\[])", s):
            if len(sent.split()) >= 3:
                out.append((no, sent.strip()))
    return out


def lint_text(text: str, lowercase_brands=None) -> dict:
    brands = lowercase_brands
    if brands is None:
        raw = os.environ.get("SCRIBE_BRAND_LOWERCASE", "").strip()
        brands = [b.strip() for b in raw.split(",") if b.strip()]
    sents = prose_sentences(text)
    hits = []
    for no, sent in sents:
        norm = sent.replace("\u2019", "'")
        found = []
        for tag, _desc, pat in LINT_RULES:
            flags = 0 if tag == "EM-DASH" else re.IGNORECASE
            m = re.search(pat, norm, flags)
            if m:
                found.append(f'{tag} "{m.group(0).strip()}"')
        for b in brands:
            cap = b[0].upper() + b[1:]
            if re.search(rf"(?<![A-Za-z0-9/._-]){re.escape(cap)}\b", norm):
                found.append(f'BRAND-CASE "{cap}"')
        if found:
            hits.append({"line": no, "flags": found, "sentence": sent})
    return {"flagged": len(hits), "total": len(sents), "hits": hits}


def _tokens(text: str):
    return re.findall(r"[a-z0-9']+", text.lower().replace("\u2019", "'"))


def overlap_text(text: str, corpus_paths, n: int = 7) -> dict:
    grams = set()
    for p in corpus_paths:
        if not os.path.exists(p):
            continue
        t = _tokens(open(p, encoding="utf-8", errors="replace").read())
        for i in range(len(t) - n + 1):
            grams.add(hash(tuple(t[i : i + n])))
    t = _tokens(text)
    covered = [False] * len(t)
    for i in range(len(t) - n + 1):
        if hash(tuple(t[i : i + n])) in grams:
            for j in range(i, i + n):
                covered[j] = True
    longest = run = 0
    for c in covered:
        run = run + 1 if c else 0
        longest = max(longest, run)
    share = round(100.0 * sum(covered) / max(1, len(t)), 1)
    return {"lifted_pct": share, "longest_run": longest, "words": len(t), "ngram": n}
