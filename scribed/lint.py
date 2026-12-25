"""Sentence-level slop, frame, hedge, first-person, brand-case, airblender, and corpus overlap checks."""
import hashlib
import json
import os
import re
from pathlib import Path

from . import config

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
     r"^(one|an|another|the) (application|use|lesson|takeaway|upshot|answer|trick|catch|result)\b"),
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
COLON_FRAME_RE = re.compile(r"^[A-Za-z][A-Za-z'-]*(\s+[A-Za-z'-]+){0,3}:\s")
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
QUALIFIED_IDENTIFIER_RE = re.compile(r"[A-Za-z_]\w*(?:(?:\.|::)[A-Za-z_]\w*)+")
BUILTIN_PROPER_NAMES = ("Age of Aquarius",)

FENCE_RE = re.compile(r"^(?:```|~~~)")
TABLE_SEP_RE = re.compile(r"^\|?[\s:-]+(?:\|[\s:-]+)+\|?$")
RULE_LINE_RE = re.compile(r"^(?:---+|\*\*\*+|___+)$")
MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((?:[^()\s]+|\([^)]*\))*\)")
MARKDOWN_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\((?:[^()\s]+|\([^)]*\))*\)")
URL_OR_DOI_RE = re.compile(
    r"(?:https?://|ftp://|mailto:)[^\s)>\]\"']+|(?:doi:\s*)?10\.\d{4,9}/[^\s)>\]\"']+",
    re.IGNORECASE,
)
QUOTED_CITATION_RE = re.compile(r'"[^"\n]{2,}"|\u201c[^\u201d\n]{2,}\u201d')
FIRST_PERSON_RE = re.compile(r"\b(we(?:'(?:re|ve|ll|d))?|ourselves|ours|our|us)\b", re.IGNORECASE)
BADGE_HOST_RE = re.compile(
    r"(?:img\.shields\.io|badgen\.net|badge\.fury\.io|"
    r"codecov\.io/[^\s)\"']+/badge|coveralls\.io/repos/[^\s)\"']+/badge|"
    r"github\.com/[^/\s]+/[^/\s]+/(?:actions/)?workflows/[^\s)\"']+/badge\.svg|"
    r"travis-ci\.(?:org|com)/[^\s)\"']+\.svg|circleci\.com/[^\s)\"']+\.svg|"
    r"zenodo\.org/badge/)",
    re.IGNORECASE,
)
MULTI_BADGE_LINE_RE = re.compile(r"(?:\[?!\[[^\]]*\]\([^)]+\)\]?(?:\([^)]+\))?\s*){2,}")
# Pictographic emoji ranges; explicitly excludes Alchemical Symbols (U+1F700-U+1F77F),
# box-drawing (U+2500-U+257F), arrows, and math symbols.
EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001F64F\U0001F680-\U0001F6FF\U0001F900-\U0001FAFF\U0001F1E6-\U0001F1FF"
    r"\u2600-\u2604\u260E\u2611\u2614-\u2615\u261D\u2620\u2622-\u2623\u2626\u262A\u262E-\u262F"
    r"\u2638-\u263A\u2668\u267B\u267F\u2692-\u2697\u2699\u269B-\u269C\u26A0-\u26A1\u26AA-\u26AB"
    r"\u26B0-\u26B1\u26BD-\u26BE\u26C4-\u26C5\u26CE-\u26CF\u26D1\u26D3-\u26D4\u26E9-\u26EA"
    r"\u26F0-\u26F5\u26F7-\u26FA\u26FD\u2702\u2705\u2708-\u270D\u270F\u2728\u2733-\u2734"
    r"\u2744\u2747\u274C\u274E\u2753-\u2755\u2757\u2763-\u2764\u27A1\u27B0\u27BF\u2B50\u2B55\uFE0F]"
)
AGENT_SURFACE_RE = re.compile(
    r"^(?:#{1,6}\s+)?(?:\*\*|__)?(?:agent\s+note|reviewer\s+note|"
    r"note\s+(?:for|to)\s+(?:ai\s+)?(?:agents|reviewers|llms?)|"
    r"for\s+(?:ai\s+)?(?:agents|llms?|automated\s+reviewers))\b",
    re.IGNORECASE,
)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
SENT_SPLIT_RE = re.compile(
    r"(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\bcf)(?<!\betc)(?<!\bfig)(?<!\beq)(?<!\bsec)"
    r"(?<!\bno)(?<!\bdr)(?<!\bmr)(?<!\bms)(?<!\bprof)(?<!\bal)(?<!\bst)"
    r"(?<=[.!?])\s+(?=[A-Za-z0-9\"“(\[])",
    re.IGNORECASE,
)
TITLE_WORD_RE = re.compile(r"\b([A-Z][a-z]+)\b")
SHOUT_WORD_RE = re.compile(r"\b([A-Z]{4,})\b")
LEAD_STRIP_RE = re.compile(r"^(?:[-*+]\s+|\d+\.\s+|>\s+)*(?:\*\*|__|\[|\()*")
LEAD_TITLE_RE = re.compile(r"^(?:([A-Z][a-z]+)\b|(A)(?=\s+[a-z]))")
TECHNICAL_ACRONYMS = frozenset({
    "API", "CLI", "CPU", "GPU", "NPU", "TPU", "DSP", "SDK", "ABI", "ISA",
    "CUDA", "WASM", "WGSL", "LLVM", "SIMD", "AVX2", "AVX512", "NEON", "IEEE",
    "HTTP", "HTTPS", "JSON", "HTML", "CSS", "SVG", "PNG", "JPG", "JPEG", "PDF",
    "DOI", "IETF", "RFC", "MIT", "BSD", "GPL", "AGPL", "LGPL", "APACHE",
    "SHA", "AES", "RSA", "ECC", "UTF", "ASCII", "POSIX", "ISO", "UTC",
    "TCP", "UDP", "TLS", "SSL", "SSH", "DNS", "URL", "URI", "IPFS", "GRPC", "REST",
    "RAM", "ROM", "VRAM", "HBM", "HBM3", "SRAM", "DRAM", "SSD", "HDD", "NVME", "PCIE",
    "BIOS", "UEFI", "EFI", "OS", "IO", "FPS", "SQL", "CSV", "TSV", "YAML", "TOML", "XML",
    "FP16", "FP32", "FP64", "BF16", "INT4", "INT8", "UINT", "BLAS", "GEMM", "MCT21", "HVCP",
    "RTX", "A100", "H100", "H200", "B200", "L40S", "V100", "M1", "M2", "M3", "M4", "ARM64", "X86",
    "US", "EOF", "HTML5", "WEBGPU", "OPENGL", "VULKAN", "METAL", "DIRECTX",
})
REPO_FILENAME_RE = re.compile(
    r"\b(?:README|AGENTS|CLAUDE|LICENSE|COPYING|NOTICE|CHANGELOG|SECURITY|CONTRIBUTING|"
    r"Makefile|GNUmakefile|CMakeLists\.txt|Dockerfile|CITATION\.cff|AUTHORS|INSTALL)(?:\.[A-Za-z0-9]+)?\b"
)


def _strip_non_prose(text: str, names=(), code_identifiers=(), *, strip_quotes: bool = True) -> str:
    s = text.replace("\u2019", "'")
    s = MARKDOWN_IMAGE_RE.sub(" ", s)
    s = MARKDOWN_LINK_RE.sub(r"\1", s)
    s = INLINE_CODE_RE.sub(" ", s)
    s = URL_OR_DOI_RE.sub(" ", s)
    if strip_quotes:
        s = QUOTED_CITATION_RE.sub(" ", s)
    for name in names:
        if name:
            s = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", s)
    for ident in code_identifiers:
        if ident:
            s = re.sub(rf"(?<!\w){re.escape(ident)}(?!\w)", " ", s)
    return s


def first_person_hits(text: str) -> list[str]:
    """Flag first-person plural corporate/royal pronouns outside code, URLs, and quoted citations."""
    s = text.strip()
    if not s or s.startswith((">", "<!--")) or RULE_LINE_RE.match(s) or TABLE_SEP_RE.match(s):
        return []
    if s.startswith("<") and s.endswith(">") and not re.search(r">[^<]+<", s):
        return []
    cleaned = _strip_non_prose(s, strip_quotes=True)
    hits = []
    for m in FIRST_PERSON_RE.finditer(cleaned):
        word = m.group(1)
        low = word.lower()
        prev_ch = cleaned[m.start() - 1] if m.start() > 0 else ""
        next_ch = cleaned[m.end()] if m.end() < len(cleaned) else ""
        if prev_ch in {"/", "_", ".", "-"} or next_ch in {"/", "_", "-"}:
            continue
        if low == "us":
            if word == "US":
                continue
            prefix = cleaned[:m.start()]
            suffix = cleaned[m.end():]
            if re.search(r"(?:\d|[~<>≤≥±])\s*$", prefix):
                continue
            if prefix.endswith("(") and suffix.startswith(")"):
                continue
            if re.match(r"\s*/", suffix):
                continue
        if word == "We" and re.match(r"\s*[=<>≤≥]", cleaned[m.end():]):
            continue
        hits.append(f'FIRST-PERSON "{word}"')
    return list(dict.fromkeys(hits))


def badge_wall_hits(line: str) -> list[str]:
    """Flag shield/badge image walls."""
    s = line.strip()
    if not s or s.startswith("<!--"):
        return []
    hits = []
    m = BADGE_HOST_RE.search(s)
    if m:
        hits.append(f'BADGE-WALL "{m.group(0)}"')
    elif MULTI_BADGE_LINE_RE.search(s):
        hits.append('BADGE-WALL "multiple inline badges"')
    return hits


def emoji_hits(line: str) -> list[str]:
    """Flag pictographic emojis in technical prose (preserving alchemical/box/math glyphs)."""
    cleaned = INLINE_CODE_RE.sub(" ", line)
    hits = []
    for m in EMOJI_RE.finditer(cleaned):
        ch = m.group(0)
        if ch == "\uFE0F":
            continue
        hits.append(f'EMOJI "{ch}"')
    return list(dict.fromkeys(hits))


def _repo_case_heading_hits(line: str, names, code_identifiers) -> list[str]:
    m = HEADING_RE.match(line.strip())
    if not m:
        return []
    body = _strip_non_prose(m.group(2), names=names, code_identifiers=code_identifiers, strip_quotes=True)
    body = REPO_FILENAME_RE.sub(" ", body)
    hits = []
    for wm in TITLE_WORD_RE.finditer(body):
        tok = wm.group(1)
        prev_ch = body[wm.start() - 1] if wm.start() > 0 else ""
        next_ch = body[wm.end()] if wm.end() < len(body) else ""
        if prev_ch in {"_", "."} or next_ch in {"_", "."}:
            continue
        if next_ch and next_ch.isupper():
            continue
        hits.append(f'REPO-CASE-HEADING "{tok}"')
    for wm in SHOUT_WORD_RE.finditer(body):
        tok = wm.group(1)
        if tok in TECHNICAL_ACRONYMS:
            continue
        prev_ch = body[wm.start() - 1] if wm.start() > 0 else ""
        next_ch = body[wm.end()] if wm.end() < len(body) else ""
        if prev_ch in {"_", "."} or next_ch in {"_", "."}:
            continue
        hits.append(f'REPO-CASE-HEADING "{tok}"')
    return list(dict.fromkeys(hits))


def _repo_case_lead_hits(line: str, names, code_identifiers) -> list[str]:
    s = line.strip()
    if (
        not s
        or s.startswith(("#", "|", "![", "<", "---", ">", "<!--"))
        or RULE_LINE_RE.match(s)
        or PLATE_CAPTION_RE.match(s)
    ):
        return []
    cleaned = _strip_non_prose(s, names=names, code_identifiers=code_identifiers, strip_quotes=True)
    cleaned = REPO_FILENAME_RE.sub(" ", cleaned)
    hits = []
    for seg in SENT_SPLIT_RE.split(cleaned):
        seg = LEAD_STRIP_RE.sub("", seg.strip())
        if not seg:
            continue
        lm = LEAD_TITLE_RE.match(seg)
        if not lm:
            continue
        tok = lm.group(1) or lm.group(2)
        end_pos = lm.end()
        next_ch = seg[end_pos] if end_pos < len(seg) else ""
        # Preserve camelCase/PascalCase/path/qualified code symbols (e.g. AirBlender_Cam_###, PassH, Distinguish.lean)
        if next_ch in {"_", ".", "/", ":"} or (next_ch and next_ch.isupper()):
            continue
        if tok in TECHNICAL_ACRONYMS:
            continue
        hits.append(f'REPO-CASE-LEAD "{tok}"')
    return list(dict.fromkeys(hits))


def _sentences(text: str):
    in_code = False
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if FENCE_RE.match(s):
            in_code = not in_code
            continue
        if in_code or not s or s.startswith(("![", "<", "---")) or RULE_LINE_RE.match(s):
            continue
        prose = not (s.startswith(("#", "|", ">")) or PLATE_CAPTION_RE.match(s))
        for sent in SENT_SPLIT_RE.split(s):
            yield no, sent.strip(), prose and len(sent.split()) >= 3


def prose_sentences(text: str):
    return [(no, sent) for no, sent, prose in _sentences(text) if prose]


def _configured_literals(profile, key):
    values = profile.get(key, [])
    return tuple(value for value in values if isinstance(value, str) and value) if isinstance(values, list) else ()


def _case_policy(lowercase_brands):
    if lowercase_brands is None:
        lowercase_brands = config.colony_lowercase_brands()
    profile = config.brand_profile()
    names = (*BUILTIN_PROPER_NAMES, *_configured_literals(profile, "proper_names"))
    return tuple(dict.fromkeys(lowercase_brands)), names, _configured_literals(profile, "code_identifiers")


def _brand_case_hits(text, brands, names, code_identifiers):
    def preserve_code(match):
        code = match[1]
        return " " if code in code_identifiers or QUALIFIED_IDENTIFIER_RE.fullmatch(code) else match[0]

    for name in names:
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text)
    text = INLINE_CODE_RE.sub(preserve_code, text)
    hits = []
    for name in brands:
        for match in re.finditer(rf"(?<![\w/._-]){re.escape(name)}\b", text, re.IGNORECASE):
            if match[0] != name:
                hits.append(f'BRAND-CASE "{match[0]}"')
    return list(dict.fromkeys(hits))


def brand_case_hits(text, lowercase_brands=None):
    return _brand_case_hits(text, *_case_policy(lowercase_brands))


def load_title_fields(path, data: bytes):
    """Check an exact title-field manifest against the bytes being linted."""
    raw = Path(path).read_bytes()
    fields = json.loads(raw)
    if not isinstance(fields, dict) or fields.get("sha256") != hashlib.sha256(data).hexdigest():
        raise ValueError("title fields do not match the draft sha256")
    lines = data.decode("utf-8").splitlines()
    entries = fields.get("titles")
    if not isinstance(entries, list) or not entries:
        raise ValueError("title fields require a nonempty titles array")
    titles = set()
    for entry in entries:
        if not isinstance(entry, dict) or type(entry.get("line")) is not int:
            raise ValueError("each title field requires an integer line")
        line = entry["line"]
        if (line in titles or not 1 <= line <= len(lines)
                or not lines[line - 1].strip() or entry.get("text") != lines[line - 1]):
            raise ValueError(f"title field does not match the exact draft line {line}")
        titles.add(line)
    return frozenset(titles), hashlib.sha256(raw).hexdigest()


def resolve_surface(path: str | Path | None, surface: str = "auto") -> str:
    """Resolve publishing surface ('readme', 'agent', 'description', 'doc') from explicit mode or filename."""
    if surface and surface != "auto":
        return surface
    if path is None:
        return "doc"
    name = Path(path).name.lower()
    if name in ("readme.md", "index.html", "index.htm"):
        return "readme"
    if name in ("agents.md", "claude.md", "llms.txt", "llms-full.txt"):
        return "agent"
    return "doc"


def lint_text(
    text: str,
    lowercase_brands=None,
    *,
    title_lines=(),
    check_first_person: bool = True,
    airblender: bool = False,
    surface: str = "doc",
) -> dict:
    policy = _case_policy(lowercase_brands)
    _brands, names, code_identifiers = policy
    hits = []
    total = 0
    in_code = False

    for no, raw_line in enumerate(text.splitlines(), 1):
        s = raw_line.strip()
        if FENCE_RE.match(s):
            in_code = not in_code
            continue
        if in_code or not s:
            continue

        line_flags = []
        line_flags.extend(badge_wall_hits(raw_line))
        if airblender:
            line_flags.extend(emoji_hits(raw_line))
            line_flags.extend(_repo_case_heading_hits(raw_line, names, code_identifiers))
            line_flags.extend(_repo_case_lead_hits(raw_line, names, code_identifiers))
            if surface == "readme":
                am = AGENT_SURFACE_RE.match(s)
                if am:
                    line_flags.append(f'AGENT-SURFACE "{am.group(0).strip()}"')

        if s.startswith(("![", "<", "---")) or RULE_LINE_RE.match(s):
            if line_flags:
                hits.append({"line": no, "flags": list(dict.fromkeys(line_flags)), "sentence": s})
            continue

        prose_line = not (s.startswith(("#", "|", ">")) or PLATE_CAPTION_RE.match(s))
        line_sents = [part.strip() for part in SENT_SPLIT_RE.split(s) if part.strip()]
        for idx, sent in enumerate(line_sents):
            total += 1
            norm = sent.replace("\u2019", "'")
            found = list(line_flags) if idx == 0 else []
            if prose_line and len(sent.split()) >= 3:
                colon = COLON_FRAME_RE.match(norm) if no not in title_lines else None
                for tag, _desc, pat in LINT_RULES:
                    flags = 0 if tag == "EM-DASH" else re.IGNORECASE
                    m = re.search(pat, norm, flags) or (colon if tag == "FRAME" else None)
                    if m:
                        found.append(f'{tag} "{m.group(0).strip()}"')
            if check_first_person:
                found.extend(first_person_hits(sent))
            found.extend(_brand_case_hits(sent, *policy))
            if found:
                hits.append({"line": no, "flags": list(dict.fromkeys(found)), "sentence": sent})

    return {"flagged": len(hits), "total": total, "hits": hits}


def audit_airblender(
    text: str,
    *,
    lowercase_brands=None,
    title_lines=(),
    surface: str = "readme",
) -> dict:
    """Audit repository README, doc, or About description against The-Last-AirBlender canon."""
    return lint_text(
        text,
        lowercase_brands=lowercase_brands,
        title_lines=title_lines,
        check_first_person=True,
        airblender=True,
        surface=surface,
    )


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
