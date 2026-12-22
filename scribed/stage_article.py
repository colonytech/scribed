"""Zero-GUI Substack ProseMirror draft assembler + plate uploader. Never publishes."""
import hashlib
import json
import os
import re
import urllib.parse

from .substack_api import SubstackClient


def format_md_table(block: str) -> str:
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in block.splitlines() if ln.strip()]
    rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r if c)]
    rows = [r for r in rows if any(c != "" for c in r)]
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    widths = [max(len(r[i]) for r in rows) for i in range(ncols)]
    return "\n".join("   ".join(r[i].ljust(widths[i]) for i in range(ncols)).rstrip() for r in rows)


def make_image_node(upload_meta: dict, pub_host: str, draft_id: int, caption=None, alt=None, is_cover: bool = False) -> dict:
    src = upload_meta["url"]
    w = int(upload_meta.get("imageWidth") or 1456)
    h = int(upload_meta.get("imageHeight") or 819)
    disp_w = min(w, 1456)
    disp_h = round(h * (disp_w / w)) if w else h
    redirect = f"{pub_host}/i/{draft_id}?img={urllib.parse.quote(src, safe='')}"
    img_node = {
        "type": "image2",
        "attrs": {
            "src": src,
            "srcNoWatermark": None,
            "fullscreen": None,
            "imageSize": None,
            "height": disp_h,
            "width": disp_w,
            "resizeWidth": None,
            "bytes": int(upload_meta.get("bytes") or 0),
            "alt": alt,
            "title": None,
            "type": upload_meta.get("contentType") or "image/png",
            "href": None,
            "belowTheFold": not is_cover,
            "topImage": is_cover,
            "internalRedirect": redirect,
            "isProcessing": False,
            "align": None,
            "offset": False,
        },
    }
    content = [img_node]
    if caption:
        content.append({"type": "caption", "content": [{"type": "text", "text": caption}]})
    return {"type": "captionedImage", "content": content}


def make_paragraph_node(text: str) -> dict:
    return {"type": "paragraph", "attrs": {"textAlign": None}, "content": [{"type": "text", "text": text}]}


def make_code_block_node(text: str) -> dict:
    return {"type": "code_block", "attrs": {"language": None}, "content": [{"type": "text", "marks": [{"type": "code"}], "text": text}]}


def build_prosemirror_doc(md_text: str, title: str, manifest: dict, uploader, pub_host: str, draft_id: int):
    blocks = [b.strip() for b in re.split(r"\n\s*\n", md_text.strip()) if b.strip()]
    if blocks and blocks[0].strip() == title.strip():
        blocks = blocks[1:]

    plates = manifest.get("plates", [])
    eq_rules = manifest.get("equations", [])
    used_plates, used_eqs, nodes = set(), set(), []

    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if all(ln.startswith("|") for ln in lines):
            nodes.append(make_code_block_node(format_md_table(b)))
            continue
        joined = " ".join(lines)
        matched = None
        for idx, pl in enumerate(plates):
            if idx not in used_plates and joined.startswith(pl["caption_prefix"]):
                matched = (idx, pl)
                break
        if matched is not None:
            idx, pl = matched
            used_plates.add(idx)
            meta = uploader(pl["file"])
            nodes.append(make_image_node(meta, pub_host, draft_id, caption=joined, alt=pl.get("alt"), is_cover=bool(pl.get("is_cover", False))))
            continue

        split_done = False
        for eidx, eq in enumerate(eq_rules):
            if eidx not in used_eqs and eq["match_text"] in joined:
                before, after = joined.split(eq["match_text"], 1)
                used_eqs.add(eidx)
                meta = uploader(eq["file"])
                if before.strip():
                    nodes.append(make_paragraph_node(before.strip()))
                nodes.append(make_image_node(meta, pub_host, draft_id, caption=None, alt=eq.get("alt"), is_cover=False))
                if after.strip():
                    nodes.append(make_paragraph_node(after.strip()))
                split_done = True
                break
        if not split_done:
            nodes.append(make_paragraph_node(joined))

    return {"type": "doc", "content": nodes}, len(used_plates), len(used_eqs)


def stage_draft(md_path: str, title: str, draft_id: int = 0, subtitle: str = "", manifest_path=None, dry_run: bool = False) -> dict:
    md_text = open(md_path, encoding="utf-8").read()
    manifest = json.load(open(manifest_path, encoding="utf-8")) if manifest_path else {"plates": [], "equations": []}
    cache_path = os.path.join(os.path.dirname(os.path.abspath(md_path)), "upload_cache.json")
    cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}

    cli = SubstackClient(timeout=60)
    if draft_id == 0 and not dry_run:
        created = cli.create_draft(title, json.dumps({"type": "doc", "content": []}), subtitle=subtitle)
        draft_id = int(created["id"])

    def uploader(image_path: str) -> dict:
        if dry_run:
            return {"url": f"dry-run://{os.path.basename(image_path)}", "imageWidth": 1456, "imageHeight": 819, "bytes": 0, "contentType": "image/png"}
        raw = open(image_path, "rb").read()
        key = f"{draft_id}:{hashlib.sha256(raw).hexdigest()}"
        if key in cache:
            return cache[key]
        meta = cli.upload_image(image_path, post_id=draft_id)
        cache[key] = meta
        with open(cache_path, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, indent=2)
        return meta

    pub_host = "https://example.substack.com" if dry_run else cli.pub_host
    doc, n_plates, n_eqs = build_prosemirror_doc(md_text, title, manifest, uploader, pub_host, draft_id)
    body_json = json.dumps(doc, ensure_ascii=False)
    if dry_run:
        types = {}
        for n in doc["content"]:
            types[n["type"]] = types.get(n["type"], 0) + 1
        return {"dry_run": True, "nodes": types, "plates_placed": n_plates, "equations_placed": n_eqs, "body_chars": len(body_json)}

    cli.update_draft_body(draft_id, body_json, title=title, subtitle=subtitle)
    rb = cli.get_draft(draft_id)
    rb_doc = json.loads(rb["draft_body"])
    rb_types = {}
    for n in rb_doc.get("content", []):
        rb_types[n["type"]] = rb_types.get(n["type"], 0) + 1
    receipt = {
        "draft_id": draft_id,
        "uuid": rb.get("uuid"),
        "title": rb.get("draft_title"),
        "is_published": rb.get("is_published"),
        "draft_updated_at": rb.get("draft_updated_at"),
        "node_counts": rb_types,
        "plates_placed": n_plates,
        "equations_placed": n_eqs,
        "has_data_uri": "data:image" in rb["draft_body"],
        "body_chars": len(rb["draft_body"]),
        "preview_url": f"{cli.pub_host}/p/{rb.get('uuid')}" if rb.get("uuid") else None,
        "edit_url": f"{cli.pub_host}/publish/post/{draft_id}",
    }
    rcpt_path = os.path.join(os.path.dirname(os.path.abspath(md_path)), f"stage-receipt-{draft_id}.json")
    open(rcpt_path, "w", encoding="utf-8").write(json.dumps(receipt, indent=2) + "\n")
    return receipt
