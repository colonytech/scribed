"""Keep editorial revisions, their reasons, and the protected source text."""
import argparse
import difflib
import json
import os
import pathlib
import sys
from datetime import datetime, timezone

from . import lint


def put(p, s):
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(s, encoding="utf-8")
    os.replace(tmp, p)


def read(p):
    return pathlib.Path(p).read_text(encoding="utf-8")


def load(d):
    return json.loads(read(d / "edit-state.json"))


def save(d, s):
    put(d / "edit-state.json", json.dumps(s, indent=2, ensure_ascii=False) + "\n")


def log(d, s, action, **kw):
    with (d / "edit-history.jsonl").open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                dict(time=datetime.now(timezone.utc).isoformat(), action=action, revision=s["revision"], **kw),
                ensure_ascii=False,
            )
            + "\n"
        )


def check(text, manifest):
    missing = [x for x in manifest["required_literals"] if x not in text]
    fixed = [x for x in manifest["protected_passages"] if x not in text]
    return {"missing_literals": missing, "changed_protected_passages": fixed}


def manifest_of(path):
    m = json.loads(read(path))
    for key in ("required_literals", "protected_passages"):
        if (
            key not in m
            or not isinstance(m[key], list)
            or any(not isinstance(x, str) or not x.strip() for x in m[key])
        ):
            raise SystemExit("manifest requires lists of nonempty strings: " + key)
    if not isinstance(m.get("source"), str) or not m["source"].strip():
        raise SystemExit("manifest requires source")
    return m


def run_revise(argv=None):
    p = argparse.ArgumentParser(prog="scribed revise", description=__doc__)
    sp = p.add_subparsers(dest="op", required=True)
    a = sp.add_parser("start")
    a.add_argument("dir")
    a.add_argument("draft")
    a.add_argument("manifest")

    a = sp.add_parser("review")
    a.add_argument("dir")
    a.add_argument("candidate")

    a = sp.add_parser("keep")
    a.add_argument("dir")
    a.add_argument("candidate")
    a.add_argument("--reason", required=True)
    a.add_argument("--facts-reviewed", action="store_true", required=True)

    a = sp.add_parser("finish")
    a.add_argument("dir")
    a.add_argument("--reason", required=True)
    a.add_argument("--facts-reviewed", action="store_true", required=True)

    a = sp.add_parser("status")
    a.add_argument("dir")

    a = p.parse_args(argv)
    d = pathlib.Path(a.dir)

    if a.op == "start":
        draft = read(a.draft)
        m = manifest_of(a.manifest)
        if not draft.strip():
            raise SystemExit("empty draft")
        d.mkdir(parents=True, exist_ok=True)
        if (d / "edit-state.json").exists():
            raise SystemExit("existing edit job: use status")
        put(d / "original.md", draft)
        put(d / "editorial-kept.md", draft)
        put(d / "editorial-facts.json", json.dumps(m, ensure_ascii=False, indent=2) + "\n")
        s = {"revision": 0, "status": "editing"}
        save(d, s)
        log(d, s, "start", source=m["source"])
        print("Revision 0 saved. Source and draft preserved.")
        return 0

    s = load(d)
    m = manifest_of(d / "editorial-facts.json")
    kept = read(d / "editorial-kept.md")

    if a.op == "status":
        print(json.dumps(dict(s, **check(kept, m)), ensure_ascii=False, indent=2))
        return 0

    if s["status"] != "editing":
        raise SystemExit("job already finished")

    if a.op in ("review", "keep"):
        candidate = read(a.candidate)
        if not candidate.strip():
            raise SystemExit("empty candidate")
        issues = check(candidate, m)
        if a.op == "review":
            print(
                "".join(
                    difflib.unified_diff(
                        kept.splitlines(True),
                        candidate.splitlines(True),
                        fromfile="kept",
                        tofile="candidate",
                    )
                )
            )
            print(json.dumps(issues, ensure_ascii=False))
            lres = lint.lint_text(candidate)
            for h in lres["hits"]:
                print(f"{os.path.basename(a.candidate)}:{h['line']}: {'; '.join(h['flags'])}\n    {h['sentence']}")
            print(f"{lres['flagged']} of {lres['total']} sentences flagged  {os.path.basename(a.candidate)}")
            return 0
        if any(issues.values()):
            log(d, s, "rejected", **issues)
            raise SystemExit(json.dumps(issues, ensure_ascii=False))
        if not a.reason.strip():
            raise SystemExit("give an editorial reason")
        if candidate == kept:
            raise SystemExit("candidate unchanged")
        n = s["revision"] + 1
        put(d / ("revision-%04d.md" % n), candidate)
        put(d / "editorial-kept.md", candidate)
        s["revision"] = n
        save(d, s)
        log(d, s, "keep", reason=a.reason, facts_reviewed=True)
        print("Kept revision %d: %s" % (n, a.reason))
        return 0

    issues = check(kept, m)
    if any(issues.values()):
        raise SystemExit(json.dumps(issues, ensure_ascii=False))
    if not a.reason.strip():
        raise SystemExit("give an editorial reason")
    put(d / "editorial-final.md", kept)
    s["status"] = "ready-for-author"
    save(d, s)
    log(d, s, "finish", reason=a.reason, facts_reviewed=True)
    print("Ready for author review: " + str(d / "editorial-final.md"))
    return 0


def main():
    raise SystemExit(run_revise())


if __name__ == "__main__":
    main()
