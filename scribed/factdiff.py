"""Exact numeric and identifier preservation check between a source draft and a steered draft."""
from collections import Counter
import re

NUM_TOKEN = re.compile(r"\b\d[\d,]*(?:\.\d+)?\b|0x[0-9a-fA-F]+|\b[0-9A-F]{8,16}\b")


def extract_numbers(text: str) -> Counter:
    return Counter(tok.replace(",", "") for tok in NUM_TOKEN.findall(text))


def diff_texts(source_text: str, candidate_text: str) -> dict:
    src = extract_numbers(source_text)
    cand = extract_numbers(candidate_text)
    dropped = {k: src[k] - cand[k] for k in src if src[k] > cand[k]}
    added = {k: cand[k] - src[k] for k in cand if cand[k] > src[k]}
    return {
        "ok": not dropped and not added,
        "dropped": dropped,
        "added": added,
    }


def format_diff(res: dict) -> str:
    if res["ok"]:
        return "facts unchanged"
    lines = []
    if res["dropped"]:
        lines.append(f"dropped numbers ({len(res['dropped'])}):")
        for k, v in sorted(res["dropped"].items()):
            lines.append(f"  {k}" + (f"  x{v}" if v > 1 else ""))
    if res["added"]:
        lines.append(f"added numbers ({len(res['added'])}):")
        for k, v in sorted(res["added"].items()):
            lines.append(f"  {k}" + (f"  x{v}" if v > 1 else ""))
    return "\n".join(lines)
