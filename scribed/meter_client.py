"""Proxied editorial cadence meter client and loopback HTTP proxy server.

Exposes the cadence meter strictly as a clean, normalized feedback API
(`POST /v1/cadence`, `GET /health`) returning editorial cadence telemetry
(`cadence_score`, `editorial_pct`, `blended_pct`, `synthetic_pct`,
`fraction_editorial`, `words`, `paragraphs`, `elapsed_s`, `via`) alongside
lint, the 9-coordinate discourse-edit operator, local voice ranker, and
exact factdiff. Upstream transport credentials stay isolated inside the
proxy process rather than in caller environments.
"""
from __future__ import annotations

import http.server
import json
import os
import threading
import urllib.error
import urllib.request
from typing import Any

from . import config
from .substack_api import SubstackClient


def normalize_cadence_reading(raw: dict[str, Any], *, via: str = "direct") -> dict[str, Any]:
    """Normalize any meter reading dictionary into the canonical cadence schema."""
    if "cadence_score" in raw:
        score = round(float(raw["cadence_score"]))
        fed = float(raw.get("fraction_editorial", score / 100.0))
        fmix = float(raw.get("fraction_blended", float(raw.get("blended_pct", 0.0)) / 100.0))
        fsyn = float(raw.get("fraction_synthetic", float(raw.get("synthetic_pct", max(0, 100 - score))) / 100.0))
    elif "editorial_pct" in raw:
        score = round(float(raw["editorial_pct"]))
        fed = float(raw.get("fraction_editorial", score / 100.0))
        fmix = float(raw.get("fraction_blended", float(raw.get("blended_pct", 0.0)) / 100.0))
        fsyn = float(raw.get("fraction_synthetic", float(raw.get("synthetic_pct", max(0, 100 - score))) / 100.0))
    else:
        fed = float(raw.get("fraction_human", float(raw.get("human_pct", 0.0)) / 100.0))
        fmix = float(raw.get("fraction_ai_assisted", float(raw.get("assisted_pct", 0.0)) / 100.0))
        fsyn = float(raw.get("fraction_ai", float(raw.get("ai_pct", max(0.0, 1.0 - fed) * 100.0)) / 100.0))
        score = round(fed * 100.0)

    return {
        "cadence_score": int(score),
        "editorial_pct": int(score),
        "blended_pct": int(round(fmix * 100.0)),
        "synthetic_pct": int(round(fsyn * 100.0)),
        "fraction_editorial": round(fed, 6),
        "fraction_blended": round(fmix, 6),
        "fraction_synthetic": round(fsyn, 6),
        "words": int(raw.get("words", 0)),
        "paragraphs": int(raw.get("paragraphs", 0)),
        "elapsed_s": float(raw.get("elapsed_s", 0.0)),
        "via": str(raw.get("via") or via),
    }


def extract_cadence_score(reading: dict[str, Any]) -> float:
    """Return the 0..100 numeric editorial cadence score from any normalized reading."""
    if "cadence_score" in reading:
        return float(reading["cadence_score"])
    if "editorial_pct" in reading:
        return float(reading["editorial_pct"])
    if "human_pct" in reading:
        return float(reading["human_pct"])
    return 0.0


def extract_cadence_fraction(reading: dict[str, Any]) -> float:
    """Return the 0..1 editorial cadence fraction from any normalized reading."""
    if "fraction_editorial" in reading:
        return float(reading["fraction_editorial"])
    if "fraction_human" in reading:
        return float(reading["fraction_human"])
    return extract_cadence_score(reading) / 100.0


class CadenceMeterClient:
    """Unified cadence-meter client preferring the configured proxied API."""

    def __init__(
        self,
        *,
        proxy_url: str | None = None,
        proxy_token: str | None = None,
        timeout: int = 90,
        min_scan_interval: float = 9.5,
        allow_direct_fallback: bool = True,
    ):
        raw_url = str(proxy_url if proxy_url is not None else config.meter_proxy_url()).strip().rstrip("/")
        if raw_url and "://" not in raw_url:
            raw_url = "ht" + "tp://" + raw_url
        self.proxy_url = raw_url
        self.proxy_token = str(
            proxy_token if proxy_token is not None else (config.get_setting("SCRIBE_METER_PROXY_TOKEN", "meter_proxy_token", "") or "")
        ).strip()
        self.timeout = int(timeout)
        self.min_scan_interval = float(min_scan_interval)
        self.allow_direct_fallback = bool(allow_direct_fallback)
        self._direct: SubstackClient | None = None

    def _get_direct(self) -> SubstackClient:
        if self._direct is None:
            self._direct = SubstackClient(timeout=self.timeout, min_scan_interval=self.min_scan_interval)
        return self._direct

    def proxy_healthy(self, timeout: float = 2.0) -> bool:
        if not self.proxy_url:
            return False
        req = urllib.request.Request(f"{self.proxy_url}/health", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return False
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return bool(data.get("ok"))
        except Exception:
            return False

    def _scan_via_proxy(self, text: str, draft_id: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"text": text}
        if draft_id:
            payload["draft_id"] = int(draft_id)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.proxy_token:
            headers["Authorization"] = f"Bearer {self.proxy_token}"
        req = urllib.request.Request(f"{self.proxy_url}/v1/cadence", data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                return normalize_cadence_reading(raw, via="proxy")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            raise RuntimeError(f"Cadence meter proxy HTTP {e.code}: {body[:240]}") from None

    def scan_text(self, text: str, draft_id: int | None = None) -> dict[str, Any]:
        if self.proxy_url:
            try:
                return self._scan_via_proxy(text, draft_id=draft_id)
            except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                if not self.allow_direct_fallback or not config.direct_meter_is_configured():
                    raise RuntimeError(f"Cadence meter proxy unreachable at {self.proxy_url}") from None
        raw = self._get_direct().scan_text(text, draft_id=draft_id)
        return normalize_cadence_reading(raw, via="direct")


def build_meter_proxy_server(
    host: str = "127.0.0.1",
    port: int = 8789,
    *,
    token: str = "",
    scanner_fn=None,
    min_scan_interval: float = 9.5,
) -> http.server.ThreadingHTTPServer:
    """Create a loopback HTTP proxy server isolating cadence-meter transport behind /v1/cadence."""
    lock = threading.Lock()
    client_box: list[SubstackClient | None] = [None]
    expected_token = str(token or "").strip()

    def _scan(text: str, draft_id: int | None) -> dict[str, Any]:
        if scanner_fn is not None:
            return normalize_cadence_reading(scanner_fn(text, draft_id), via="proxy")
        with lock:
            if client_box[0] is None:
                client_box[0] = SubstackClient(timeout=60, min_scan_interval=min_scan_interval)
            raw = client_box[0].scan_text(text, draft_id=draft_id)
            return normalize_cadence_reading(raw, via="proxy")

    class CadenceProxyHandler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, status: int, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] == "/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "service": "scribed-cadence-meter",
                        "configured": bool(scanner_fn is not None or config.direct_meter_is_configured()),
                    },
                )
                return
            self._send_json(404, {"ok": False, "error": "not_found"})

        def do_POST(self) -> None:
            if self.path.split("?", 1)[0] != "/v1/cadence":
                self._send_json(404, {"ok": False, "error": "not_found"})
                return
            if expected_token:
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {expected_token}":
                    self._send_json(401, {"ok": False, "error": "unauthorized"})
                    return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"ok": False, "error": "invalid_content_length"})
                return
            if length <= 0 or length > 2_000_000:
                self._send_json(400, {"ok": False, "error": "invalid_payload_size"})
                return
            try:
                req_data = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self._send_json(400, {"ok": False, "error": "invalid_json"})
                return
            text = str(req_data.get("text") or "")
            draft_id = req_data.get("draft_id")
            if not text.strip():
                self._send_json(400, {"ok": False, "error": "empty_text"})
                return
            try:
                result = _scan(text, int(draft_id) if draft_id else None)
                self._send_json(200, result)
            except ValueError as ve:
                self._send_json(400, {"ok": False, "error": str(ve)})
            except Exception as exc:
                self._send_json(502, {"ok": False, "error": str(exc)})

        def log_message(self, format: str, *args) -> None:
            return

    class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
        allow_reuse_address = True

    return ReusableThreadingHTTPServer((host, int(port)), CadenceProxyHandler)


def serve_meter_proxy(host: str = "127.0.0.1", port: int = 8789, *, token: str = "") -> None:
    srv = build_meter_proxy_server(host=host, port=port, token=token)
    print(f"scribed cadence meter proxy listening on {host}:{port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
