"""Portable local TF-IDF + stylometric candidate pre-ranker.

Supports zero-dependency pure-JSON inference (`profiles/ranker_model.json`) with
exact floating-point parity to scikit-learn's FeatureUnion(word+char_wb) +
LogisticRegression, as well as optional sklearn retraining via `train_from_dirs`.
"""
from __future__ import annotations

import glob
import json
import math
import os
import pickle
import re
import statistics
from pathlib import Path

from . import config, factdiff, lint

SKLEARN_TOKEN_RE = re.compile(r"(?u)\b\w\w+\b")


def stylometry(text: str) -> dict:
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.split()) >= 2]
    lens = [len(s.split()) for s in sents] or [15]
    mean_l = statistics.mean(lens)
    sd_l = statistics.stdev(lens) if len(lens) > 1 else 0.0
    cv = sd_l / max(mean_l, 1.0)
    short_r = sum(1 for x in lens if x <= 12) / len(lens)
    long_r = sum(1 for x in lens if x >= 26) / len(lens)
    words = re.findall(r"[a-z']+", text.lower().replace("\u2019", "'"))
    nw = max(len(words), 1)
    participle_rate = len(re.findall(r",\s+[a-z]+ing\b", text.lower())) / max(len(sents), 1)
    contraction_rate = len(re.findall(r"\b[a-z]+'(?:t|s|re|ve|ll|d|m)\b", text.lower().replace("\u2019", "'"))) / nw
    first_person_rate = sum(1 for w in words if w in ("i", "we", "our", "my", "us")) / nw
    spoken_join = sum(1 for s in sents if re.search(r",\s+(and|but|so|because)\b", s, re.I)) / max(len(sents), 1)
    monotone_runs = sum(1 for i in range(max(0, len(lens) - 2)) if max(lens[i : i + 3]) - min(lens[i : i + 3]) <= 3)
    return {
        "words": len(words),
        "sentences": len(sents),
        "mean_sent_words": round(mean_l, 1),
        "burstiness_cv": round(cv, 3),
        "short_sent_pct": round(100 * short_r, 1),
        "long_sent_pct": round(100 * long_r, 1),
        "spoken_join_pct": round(100 * spoken_join, 1),
        "participle_rate": round(participle_rate, 3),
        "contraction_rate": round(contraction_rate, 4),
        "first_person_rate": round(first_person_rate, 4),
        "monotone_3runs": monotone_runs,
    }


def _sty_vector(st: dict) -> list[float]:
    return [
        st["mean_sent_words"] / 30.0,
        st["burstiness_cv"],
        st["short_sent_pct"] / 100.0,
        st["long_sent_pct"] / 100.0,
        st["participle_rate"],
        st["contraction_rate"] * 20.0,
        st["first_person_rate"] * 10.0,
        st["spoken_join_pct"] / 100.0,
    ]


def _score_tfidf_block(counts: dict[str, int], table: dict[str, list[float]], sublinear: bool) -> float:
    sq_sum = 0.0
    dot = 0.0
    for term, tf in counts.items():
        entry = table.get(term)
        if entry is None:
            continue
        idf, coef = entry[0], entry[1]
        val = (1.0 + math.log(tf)) * idf if sublinear else float(tf) * idf
        sq_sum += val * val
        dot += val * coef
    if sq_sum <= 0.0:
        return 0.0
    return dot / math.sqrt(sq_sum)


def _predict_json_model(text: str, model: dict, st: dict) -> float:
    low = text.lower()
    # 1. Word n-grams (matching sklearn TfidfVectorizer default tokenizer)
    w_min, w_max = model.get("word_ngram_range", [1, 3])
    wtoks = SKLEARN_TOKEN_RE.findall(low)
    w_counts: dict[str, int] = {}
    n_w = len(wtoks)
    for n in range(w_min, w_max + 1):
        for i in range(n_w - n + 1):
            g = " ".join(wtoks[i : i + n])
            w_counts[g] = w_counts.get(g, 0) + 1
    w_dot = _score_tfidf_block(w_counts, model["word"], bool(model.get("word_sublinear_tf", True)))

    # 2. char_wb n-grams (matching sklearn TfidfVectorizer(analyzer="char_wb"))
    c_min, c_max = model.get("char_ngram_range", [3, 5])
    c_counts: dict[str, int] = {}
    for tok in re.split(r"\s+", low.strip()):
        if not tok:
            continue
        padded = f" {tok} "
        plen = len(padded)
        for n in range(c_min, c_max + 1):
            if plen < n:
                continue
            for i in range(plen - n + 1):
                g = padded[i : i + n]
                c_counts[g] = c_counts.get(g, 0) + 1
    c_dot = _score_tfidf_block(c_counts, model["char"], bool(model.get("char_sublinear_tf", True)))

    # 3. Stylometry block
    sty = _sty_vector(st)
    sty_coef = model.get("sty_coef", [])
    s_dot = sum(sty[i] * sty_coef[i] for i in range(min(len(sty), len(sty_coef))))

    z = float(model["intercept"]) + w_dot + c_dot + s_dot
    z = max(-40.0, min(40.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def heuristic_score(text: str, source_text=None, fixed_lines=None, lowercase_brands=None, *, lint_result=None) -> dict:
    lres = lint_result if lint_result is not None else lint.lint_text(text, lowercase_brands=lowercase_brands)
    st = stylometry(text)
    fok = True
    fdetail = "skipped"
    if source_text is not None:
        fd = factdiff.diff_texts(source_text, text)
        fok = fd["ok"]
        fdetail = "ok" if fok else f"dropped={fd['dropped']}"
    missing_fixed = []
    if fixed_lines:
        missing_fixed = [ln for ln in fixed_lines if ln and ln not in text]

    score = 100.0
    score -= min(40.0, lres["flagged"] * 6.0)
    if st["burstiness_cv"] < 0.42:
        score -= 12.0
    if st["participle_rate"] > 0.25:
        score -= 8.0
    if st["monotone_3runs"] > max(3, st["sentences"] // 10):
        score -= 6.0
    if not fok:
        score -= 35.0
    if missing_fixed:
        score -= 25.0
    return {
        "rank_score": round(max(0.0, score), 2),
        "hard_pass": lres["flagged"] == 0 and fok and not missing_fixed,
        "lint_flagged": lres["flagged"],
        "fact_ok": fok,
        "fact_detail": fdetail,
        "missing_fixed": missing_fixed,
        "stylometry": st,
    }


def load_model(model_path: str | Path | None = None):
    p = Path(model_path) if model_path else config.resolve_profile(
        "ranker_model.json", "SCRIBE_RANKER_MODEL", "ranker_model_path"
    )
    if not p.is_file():
        return None
    if p.suffix == ".json":
        model = json.loads(p.read_text(encoding="utf-8"))
        return None if model.get("trained") is False else model
    try:
        with open(p, "rb") as fh:
            return pickle.load(fh)
    except (ImportError, ModuleNotFoundError):
        bundled_json = config.ASSETS_DIR / "ranker_model.json"
        if bundled_json.is_file():
            return json.loads(bundled_json.read_text(encoding="utf-8"))
        return None


def score_candidate(text: str, model_bundle=None, source_text=None, fixed_lines=None, lowercase_brands=None, *, lint_result=None) -> dict:
    base = heuristic_score(
        text,
        source_text=source_text,
        fixed_lines=fixed_lines,
        lowercase_brands=lowercase_brands,
        lint_result=lint_result,
    )
    bundle = model_bundle if model_bundle is not None else load_model()
    if bundle is None:
        return base
    try:
        if isinstance(bundle, dict) and bundle.get("schema") == "scribed.ranker.v1":
            p_hum = _predict_json_model(text, bundle, base["stylometry"])
        else:
            import numpy as np
            from scipy.sparse import csr_matrix, hstack

            X_txt = bundle["vec"].transform([text])
            sty = list(_sty_vector(base["stylometry"]))
            expected = getattr(bundle["clf"], "n_features_in_", None)
            if expected is not None:
                need = int(expected) - int(X_txt.shape[1])
                if need > len(sty):
                    sty.extend([0.0] * (need - len(sty)))
                elif 0 <= need < len(sty):
                    sty = sty[:need]
            X = hstack([X_txt, csr_matrix(np.array([sty], dtype=np.float64))])
            p_hum = float(bundle["clf"].predict_proba(X)[0, 1])
        base["p_human_local"] = round(p_hum, 4)
        base["rank_score"] = round(0.65 * (p_hum * 100.0) + 0.35 * base["rank_score"], 2)
    except Exception:
        pass
    return base


def train_from_dirs(human_dir: str, model_dir: str, out_path: str) -> dict:
    import numpy as np
    from scipy.sparse import csr_matrix, hstack
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from sklearn.pipeline import FeatureUnion

    texts, labels = [], []
    for folder, lbl in ((human_dir, 1), (model_dir, 0)):
        for fp in sorted(glob.glob(os.path.join(folder, "*.txt")) + glob.glob(os.path.join(folder, "*.md"))):
            t = open(fp, encoding="utf-8", errors="replace").read().strip()
            if len(t.split()) >= 40:
                texts.append(t)
                labels.append(lbl)
    y = np.array(labels)
    if int((y == 1).sum()) < 5 or int((y == 0).sum()) < 5:
        raise RuntimeError("Need at least 5 human files and 5 model files to train")

    vec = FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 3), min_df=2, max_features=6000, sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, max_features=8000, sublinear_tf=True)),
    ])
    X_txt = vec.fit_transform(texts)
    X_sty = np.vstack([_sty_vector(stylometry(t)) for t in texts])
    X = hstack([X_txt, csr_matrix(X_sty)])

    clf = LogisticRegression(C=1.5, max_iter=1000, class_weight="balanced")
    splits = min(5, int((y == 1).sum()), int((y == 0).sum()))
    oof = cross_val_predict(clf, X, y, cv=StratifiedKFold(n_splits=splits, shuffle=True, random_state=42), method="predict_proba")[:, 1]
    auc = float(roc_auc_score(y, oof))
    clf.fit(X, y)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if out_path.endswith(".json"):
        coef = clf.coef_[0]
        word_vec = dict(vec.transformer_list)["word"]
        char_vec = dict(vec.transformer_list)["char"]
        n_word = len(word_vec.vocabulary_)
        n_char = len(char_vec.vocabulary_)
        exported = {
            "schema": "scribed.ranker.v1",
            "auc": round(auc, 4),
            "n_pos": int((y == 1).sum()),
            "n_neg": int((y == 0).sum()),
            "intercept": round(float(clf.intercept_[0]), 6),
            "word_ngram_range": list(word_vec.ngram_range),
            "char_ngram_range": list(char_vec.ngram_range),
            "word_sublinear_tf": bool(word_vec.sublinear_tf),
            "char_sublinear_tf": bool(char_vec.sublinear_tf),
            "n_word_features": n_word,
            "n_char_features": n_char,
            "sty_coef": [round(float(x), 6) for x in coef[n_word + n_char :]],
            "word": {t: [round(float(word_vec.idf_[i]), 6), round(float(coef[i]), 6)] for t, i in word_vec.vocabulary_.items() if abs(float(coef[i])) > 1e-12},
            "char": {t: [round(float(char_vec.idf_[i]), 6), round(float(coef[n_word + i]), 6)] for t, i in char_vec.vocabulary_.items() if abs(float(coef[n_word + i])) > 1e-12},
        }
        Path(out_path).write_text(json.dumps(exported, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    else:
        with open(out_path, "wb") as fh:
            pickle.dump({"vec": vec, "clf": clf, "auc": auc, "n_pos": int((y == 1).sum()), "n_neg": int((y == 0).sum())}, fh)
    return {"auc": round(auc, 4), "n_pos": int((y == 1).sum()), "n_neg": int((y == 0).sum()), "model_path": out_path}
