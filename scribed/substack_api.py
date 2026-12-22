"""Zero-dependency stdlib Substack draft, image upload, and silent cadence meter client."""
import base64
import http.cookiejar
import json
import mimetypes
import os
import re
import time
import urllib.error
import urllib.request

from . import config

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def default_session_path() -> str:
    base = os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache"))
    return os.path.join(base, "scribed", "substack_session.json")


def text_to_prosemirror_json(text: str):
    paras = []
    for block in re.split(r"\n\s*\n", text.strip()):
        b = block.strip()
        if not b:
            continue
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if all(ln.startswith(("|", "![", "<")) for ln in lines):
            continue
        for ln in lines:
            if ln.startswith(("|", "![", "<")):
                continue
            paras.append(ln)
    content = [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paras if p]
    words = sum(len(p.split()) for p in paras)
    return json.dumps({"type": "doc", "content": content}, ensure_ascii=False), words, len(paras)


class SubstackClient:
    def __init__(self, pub=None, email=None, password=None, session_path=None, timeout=60, min_scan_interval=9.5):
        self.pub = str(pub or config.get_setting("SCRIBE_SUBSTACK_PUB", "substack_pub", "")).strip()
        cfg = config.load_local_config()
        c_emails = cfg.get("candidate_emails") or []
        self.email = str(
            email
            or os.environ.get("SCRIBE_SUBSTACK_EMAIL", "")
            or os.environ.get("SUBSTACK_EMAIL", "")
            or (c_emails[0] if c_emails else "")
        ).strip()
        self.password = password or os.environ.get("SCRIBE_SUBSTACK_PASSWORD") or os.environ.get("SUBSTACK_PASSWORD", "")
        self.session_path = str(session_path or config.get_setting("SCRIBE_SESSION_PATH", "session_path", default_session_path()))
        self.default_draft_id = int(config.get_setting("SCRIBE_SCAN_DRAFT_ID", "scan_draft_id", 0) or 0)
        self.timeout = timeout
        self.min_scan_interval = min_scan_interval
        self._last_scan_ts = 0.0
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self._logged_in = False
        self._load_cached_session()

    @property
    def pub_host(self) -> str:
        if not self.pub:
            raise RuntimeError("SCRIBE_SUBSTACK_PUB is not set")
        if self.pub.startswith("http://") or self.pub.startswith("https://"):
            return self.pub.rstrip("/")
        return f"https://{self.pub}.substack.com"

    def _set_cookie(self, name: str, value: str):
        c = http.cookiejar.Cookie(
            version=0, name=name, value=value, port=None, port_specified=False,
            domain=".substack.com", domain_specified=True, domain_initial_dot=True,
            path="/", path_specified=True, secure=True, expires=None, discard=True,
            comment=None, comment_url=None, rest={}, rfc2109=False,
        )
        self.jar.set_cookie(c)

    def _cookies_dict(self) -> dict:
        return {c.name: c.value for c in self.jar}

    def _load_cached_session(self):
        if not os.path.exists(self.session_path):
            return
        try:
            data = json.load(open(self.session_path, encoding="utf-8"))
            cookies = data.get("cookies") or {}
            if "substack.sid" in cookies:
                for k, v in cookies.items():
                    self._set_cookie(k, v)
                self._logged_in = True
        except Exception:
            pass

    def _save_session(self):
        os.makedirs(os.path.dirname(self.session_path), exist_ok=True)
        fd = os.open(self.session_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"cookies": self._cookies_dict(), "saved_at": time.time()}, fh)

    def _raw_request(self, method: str, url: str, payload=None, timeout=None, net_retries: int = 3):
        headers = {"User-Agent": UA, "Accept": "application/json"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        last_exc = None
        for attempt in range(net_retries):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with self.opener.open(req, timeout=timeout or self.timeout) as resp:
                    return resp.status, resp.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace") if e.fp else ""
                return e.code, body
            except (TimeoutError, urllib.error.URLError, OSError) as e:
                last_exc = e
                if attempt + 1 < net_retries:
                    time.sleep(4 * (attempt + 1))
                    continue
                raise last_exc

    def login(self, force: bool = False):
        if self._logged_in and not force:
            return
        if not self.email or not self.password:
            raise RuntimeError("Set SCRIBE_SUBSTACK_EMAIL and SCRIBE_SUBSTACK_PASSWORD via your secret loader")
        st, _body = self._raw_request(
            "POST",
            "https://substack.com/api/v1/login",
            payload={"email": self.email, "password": self.password, "for_pub": self.pub, "redirect": "/"},
        )
        if st == 200 and "substack.sid" in self._cookies_dict():
            self._logged_in = True
            self._save_session()
            return
        raise RuntimeError(f"Substack login failed (HTTP {st})")

    def _req_json(self, method: str, url: str, payload=None, timeout=None):
        self.login()
        st, body = self._raw_request(method, url, payload=payload, timeout=timeout)
        if st in (401, 403):
            self.login(force=True)
            st, body = self._raw_request(method, url, payload=payload, timeout=timeout)
        if st >= 400:
            raise RuntimeError(f"HTTP {st} {method} {url}: {body[:240]}")
        return json.loads(body) if body else {}

    def get_draft(self, draft_id: int) -> dict:
        return self._req_json("GET", f"{self.pub_host}/api/v1/drafts/{draft_id}")

    def create_draft(self, title: str, draft_body_json: str, subtitle: str = "") -> dict:
        payload = {
            "draft_title": title,
            "draft_subtitle": subtitle,
            "draft_body": draft_body_json,
            "draft_bylines": [],
            "type": "newsletter",
        }
        return self._req_json("POST", f"{self.pub_host}/api/v1/drafts", payload=payload)

    def update_draft_body(self, draft_id: int, draft_body_json: str, title=None, subtitle=None) -> dict:
        payload = {"draft_body": draft_body_json}
        if title is not None:
            payload["draft_title"] = title
        if subtitle is not None:
            payload["draft_subtitle"] = subtitle
        return self._req_json("PUT", f"{self.pub_host}/api/v1/drafts/{draft_id}", payload=payload)

    def delete_draft(self, draft_id: int) -> dict:
        return self._req_json("DELETE", f"{self.pub_host}/api/v1/drafts/{draft_id}")

    def upload_image(self, image_path: str, post_id=None) -> dict:
        mime = mimetypes.guess_type(image_path)[0] or "image/png"
        raw = open(image_path, "rb").read()
        b64 = base64.b64encode(raw).decode("ascii")
        payload = {"image": f"data:{mime};base64,{b64}"}
        if post_id is not None:
            payload["postId"] = int(post_id)
        return self._req_json("POST", f"{self.pub_host}/api/v1/image", payload=payload, timeout=60)

    def run_cadence_meter(self, draft_id: int, max_wait: int = 45, max_retries: int = 4) -> dict:
        url = f"{self.pub_host}/api/v1/drafts/{draft_id}/pangram_detection"
        self.login()
        for attempt in range(max_retries + 1):
            gap = time.time() - self._last_scan_ts
            if self._last_scan_ts > 0 and gap < self.min_scan_interval:
                time.sleep(self.min_scan_interval - gap)
            self._last_scan_ts = time.time()
            st, body = self._raw_request("GET", url)
            if st == 405:
                st, body = self._raw_request("POST", url, payload={})
            if st in (401, 403):
                self.login(force=True)
                st, body = self._raw_request("GET", url)
            if st == 429 and attempt < max_retries:
                time.sleep(20 * (attempt + 1))
                continue
            if st >= 400:
                raise RuntimeError(f"Cadence meter HTTP {st}: {body[:240]}")
            data = json.loads(body)
            t0 = time.time()
            while data.get("type") not in ("success", "error") and (time.time() - t0) < max_wait:
                task_id = data.get("task_id") or data.get("taskId")
                time.sleep(0.8)
                q_url = f"{url}?task_id={task_id}" if task_id else url
                st2, body2 = self._raw_request("GET", q_url)
                if st2 == 429:
                    time.sleep(15)
                    continue
                if st2 >= 400:
                    raise RuntimeError(f"Cadence meter poll HTTP {st2}: {body2[:240]}")
                data = json.loads(body2)
            return data
        raise RuntimeError("Cadence meter failed after max 429 retries")

    run_pangram = run_cadence_meter

    def scan_text(self, text: str, draft_id=None) -> dict:
        did = int(draft_id or self.default_draft_id or 0)
        if not did:
            raise RuntimeError("Set --draft-id or SCRIBE_SCAN_DRAFT_ID for the private meter scratchpad")
        t0 = time.time()
        body_json, words, n_paras = text_to_prosemirror_json(text)
        if words < 110:
            raise ValueError(f"{words} words: editorial cadence meter requires at least 110 words")
        self.update_draft_body(did, body_json, title="scan a")
        res = self.run_cadence_meter(did)
        dt = round(time.time() - t0, 2)
        if res.get("type") != "success":
            raise RuntimeError(f"Cadence meter scan did not succeed: {json.dumps(res)[:300]}")
        fsyn = float(res.get("fraction_ai", 0.0))
        fmix = float(res.get("fraction_ai_assisted", 0.0))
        fed = float(res.get("fraction_human", 0.0))
        score = round(fed * 100)
        return {
            "cadence_score": score,
            "editorial_pct": score,
            "blended_pct": round(fmix * 100),
            "synthetic_pct": round(fsyn * 100),
            "fraction_editorial": fed,
            "fraction_blended": fmix,
            "fraction_synthetic": fsyn,
            "words": words,
            "paragraphs": n_paras,
            "elapsed_s": dt,
        }
