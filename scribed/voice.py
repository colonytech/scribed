"""Local Burrows Delta and sentence-shape voice distance.

Set SCRIBE_VOICE_WORK_DIR to a directory with reference/ and comparison/
subdirectories. Build a profile from your own corpora before scoring.
Short passages below 150 words produce noisy readings.
"""
import glob
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.expanduser(os.environ.get("SCRIBE_VOICE_WORK_DIR", "~/.config/scribed/voice"))
HIS = [os.path.join(WORK, "reference", "*.md"), os.path.join(WORK, "reference", "*.txt")]
MODEL_GLOBS = [os.path.join(WORK, "comparison", "*.md"), os.path.join(WORK, "comparison", "*.txt")]
PROFILE = os.path.expanduser(os.environ.get("SCRIBE_VOICE_PROFILE", os.path.join(WORK, "profile.json")))
MFW = 150
CHUNK = 1000
JOINERS = ["and", "so", "but", "because", "like", "which", "i", "we", "it", "that", "if", "now", "the"]

WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")


def his_text():
    out = []
    for pattern in HIS:
        for p in sorted(glob.glob(pattern)):
            for line in open(p, encoding="utf-8", errors="replace"):
                text = line.strip()
                if text and not text.startswith("#"):
                    out.append(text)
    return "\n".join(out)


def model_texts():
    files = set()
    for g in MODEL_GLOBS:
        files.update(glob.glob(g, recursive=True))
    out = []
    for f in sorted(files):
        t = open(f, encoding="utf-8", errors="replace").read()
        t = "\n".join(l for l in t.split("\n") if l.strip() and not l.lstrip().startswith(("|", "#", "!", "```", "Plate ")))
        out.append(t)
    return "\n".join(out)


def words(t):
    return WORD.findall(t.lower().replace("’", "'"))


def sentences(t):
    # a line break ends a sentence too (his typed messages often carry no full stop)
    out = []
    for line in t.split("\n"):
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            out += [p for p in re.split(r"(?<=[.!?])\s+(?=[A-Za-z0-9\"“(])", line) if len(words(p)) >= 1]
    return out


def chunks(ws, n):
    return [ws[i:i + n] for i in range(0, len(ws) - n + 1, n)]


def freqs(ws, vocab):
    c = {}
    for w in ws:
        c[w] = c.get(w, 0) + 1
    n = max(len(ws), 1)
    return [c.get(v, 0) / n for v in vocab]


def shape_stats(t):
    ss = sentences(t)
    lens = sorted(min(80, len(words(s))) for s in ss) or [0]
    opens = {}
    for s in ss:
        w = words(s)
        if w:
            opens[w[0]] = opens.get(w[0], 0) + 1
    n = max(len(ss), 1)
    return lens, [opens.get(j, 0) / n for j in JOINERS]


def wasserstein(a, b):
    # 1-D Wasserstein distance between two empirical distributions, by quantiles
    q = 50
    def quant(x, p):
        if not x:
            return 0.0
        k = p * (len(x) - 1)
        lo = int(math.floor(k)); hi = min(lo + 1, len(x) - 1)
        return x[lo] + (x[hi] - x[lo]) * (k - lo)
    return sum(abs(quant(a, i / q) - quant(b, i / q)) for i in range(q + 1)) / (q + 1)


def build():
    his = words(his_text())
    mod = words(model_texts())
    counts = {}
    for w in his + mod:
        counts[w] = counts.get(w, 0) + 1
    vocab = [w for w, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:MFW]]
    hc, mc = chunks(his, CHUNK), chunks(mod, CHUNK)
    # hold out every fifth chunk of each side for calibration
    h_tr = [c for i, c in enumerate(hc) if i % 5]; h_te = [c for i, c in enumerate(hc) if not i % 5]
    m_tr = [c for i, c in enumerate(mc) if i % 5]; m_te = [c for i, c in enumerate(mc) if not i % 5]
    rows = [freqs(c, vocab) for c in h_tr + m_tr]
    mean = [sum(r[j] for r in rows) / len(rows) for j in range(MFW)]
    sd = [max(1e-9, math.sqrt(sum((r[j] - mean[j]) ** 2 for r in rows) / len(rows))) for j in range(MFW)]
    his_z = [sum((freqs(c, vocab)[j] - mean[j]) / sd[j] for c in h_tr) / len(h_tr) for j in range(MFW)]
    ht = his_text()
    his_lens, his_opens = shape_stats(ht)
    prof = {"vocab": vocab, "mean": mean, "sd": sd, "his_z": his_z, "his_lens": his_lens[::max(1, len(his_lens) // 4000)],
            "his_opens": his_opens, "his_words": len(his), "model_words": len(mod)}
    os.makedirs(os.path.dirname(PROFILE), exist_ok=True)
    json.dump(prof, open(PROFILE, "w"))
    # calibration on held-out chunks
    dh = sorted(delta(" ".join(c), prof) for c in h_te)
    dm = sorted(delta(" ".join(c), prof) for c in m_te)
    sep = sum(1 for a in dh for b in dm if a < b) / max(1, len(dh) * len(dm))
    print("profile: %d of his words (%d chunks), %d model words (%d chunks), %d most frequent words" % (len(his), len(hc), len(mod), len(mc), MFW))
    print("held-out delta, his chunks: median %.3f (n=%d); model chunks: median %.3f (n=%d)" % (dh[len(dh) // 2], len(dh), dm[len(dm) // 2], len(dm)))
    print("a held-out chunk of his is closer than a model chunk in %.1f %% of pairs" % (100 * sep))


def delta(t, prof):
    f = freqs(words(t), prof["vocab"])
    z = [(f[j] - prof["mean"][j]) / prof["sd"][j] for j in range(MFW)]
    return sum(abs(z[j] - prof["his_z"][j]) for j in range(MFW)) / MFW


def shape(t, prof):
    lens, opens = shape_stats(t)
    w = wasserstein(lens, sorted(prof["his_lens"]))
    o = sum(abs(a - b) for a, b in zip(opens, prof["his_opens"]))
    return w / 10.0 + o


def score(t, prof):
    d, s = delta(t, prof), shape(t, prof)
    return d, s, d + s, len(words(t))


def load():
    if not os.path.exists(PROFILE):
        raise SystemExit("no profile yet: python3 voice.py build")
    return json.load(open(PROFILE))


def files_of(args):
    out = []
    for a in args:
        if os.path.isdir(a):
            out += sorted(glob.glob(os.path.join(a, "*.txt")) + glob.glob(os.path.join(a, "*.md")))
        else:
            out.append(a)
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__); return
    cmd = sys.argv[1]
    if cmd == "build":
        build(); return
    prof = load()
    rows = []
    for f in files_of(sys.argv[2:]):
        t = open(f, encoding="utf-8", errors="replace").read()
        rows.append(score(t, prof) + (f,))
    if cmd == "rank":
        rows.sort(key=lambda r: r[2])
    for d, s, c, n, f in rows:
        warn = "  (under 150 words: noisy)" if n < 150 else ""
        print("delta %.3f  shape %.3f  combined %.3f  %5d words  %s%s" % (d, s, c, n, f, warn))


if __name__ == "__main__":
    main()
