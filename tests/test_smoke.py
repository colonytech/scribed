#!/usr/bin/env python3
"""Zero-dependency smoke test verifying all scribed core algorithms, proxied cadence meter API, and mandatory gate."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = str(ROOT / "bin/scribed")
ENV = os.environ.copy()
ENV["PYTHONPATH"] = str(ROOT)


def run_cli(*args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = ENV.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run([BIN, *args], capture_output=True, text=True, env=env, timeout=30)


def main() -> None:
    # 1. doctor
    r = run_cli("doctor")
    assert r.returncode == 0, f"doctor failed: {r.stdout}\n{r.stderr}"
    assert "scribed" in r.stdout and "profile loaded" in r.stdout, r.stdout
    print("PASS doctor")

    # 2. All modules import cleanly (including meter_client, Spaceship, semantic, substack_api, voice)
    sys.path.insert(0, str(ROOT))
    import scribed.cli
    import scribed.config
    import scribed.edit_operator
    import scribed.factdiff
    import scribed.gate
    import scribed.lint
    import scribed.local_ranker
    import scribed.meter_client
    import scribed.meter_model
    import scribed.revise
    import scribed.semantic
    import scribed.spaceship_ratchet
    import scribed.stage_article
    import scribed.substack_api
    import scribed.voice_meter
    print("PASS imports (15 modules)")

    with tempfile.TemporaryDirectory(prefix="scribed-test-") as td:
        src = Path(td) / "source.md"
        clean = Path(td) / "clean.md"
        clean_long = Path(td) / "clean_long.md"
        sloppy = Path(td) / "sloppy.md"

        src.write_text(
            "On Apple M1 Metal, softspace executes 4,194,304 cavities in 2.27 ms with 0 inversion errors.\n",
            encoding="utf-8",
        )
        clean.write_text(
            "On Apple M1 Metal, softspace executes 4,194,304 cavities in 2.27 ms with 0 inversion errors.\n"
            "Because every interior step stays bijective, read/write/memory share one coordinate slab with no erasure.\n",
            encoding="utf-8",
        )
        clean_long.write_text(
            "On Apple M1 Metal, softspace executes 4,194,304 cavities in 2.27 ms with 0 inversion errors. "
            "Because every interior step stays bijective, read, write, and memory share one coordinate slab with no erasure. "
            "We ran the same build on our bench machine and checked every boundary record after rewinding the cavity back to its initial state. "
            "Every coordinate returned bit-exact with no drift and no leftover scratch buffers on disk. "
            "When an engineer inspects a trace on a local desk, the timing holds steady because the hot path never blocks on remote storage or external locks. "
            "That keeps the loop direct, repeatable, and small enough to audit from source without extra tooling.\n",
            encoding="utf-8",
        )
        sloppy.write_text(
            "Imagine that you are delving into a game-changing paradigm shift! "
            "It is worth noting that SoftSpace is revolutionary — truly amazing.\n",
            encoding="utf-8",
        )

        # 3. lint positive & negative control
        r_clean = run_cli("lint", str(clean))
        assert r_clean.returncode == 0, f"clean lint failed: {r_clean.stdout}"
        r_slop = run_cli("lint", str(sloppy))
        assert r_slop.returncode != 0, f"sloppy lint should fail: {r_slop.stdout}"
        print("PASS lint (positive + negative control)")

        # 4. factdiff
        r_fd = run_cli("factdiff", str(src), str(clean))
        assert r_fd.returncode == 0, f"factdiff failed: {r_fd.stdout}"
        print("PASS factdiff")

        # 5. operator score
        r_op = run_cli("operator", "score", str(clean))
        assert r_op.returncode == 0 and "op_dist" in r_op.stdout, r_op.stdout + r_op.stderr
        print("PASS operator score")

        # 6. mandatory gate PASS on clean draft & FAIL on sloppy draft (test-only offline env flag)
        offline_env = {"SCRIBED_TEST_OFFLINE_METER": "1"}
        r_gate_ok = run_cli("gate", str(clean), "--source", str(src), "--json", extra_env=offline_env)
        assert r_gate_ok.returncode == 0, f"gate clean failed: {r_gate_ok.stdout}\n{r_gate_ok.stderr}"
        rec = json.loads(r_gate_ok.stdout)
        assert rec["schema"] == "scribed.gate.v1" and rec["status"] == "PASS"
        r_gate_bad = run_cli("gate", str(sloppy), "--source", str(src), "--json", extra_env=offline_env)
        assert r_gate_bad.returncode != 0, "gate should fail on sloppy draft"
        rec_bad = json.loads(r_gate_bad.stdout)
        assert rec_bad["status"] == "FAIL"
        # Negative controls: removed bypass flags must be rejected by CLI
        assert run_cli("gate", str(clean), "--no-meter").returncode != 0, "--no-meter must be rejected on gate"
        assert run_cli("run", "--source", str(src), "--work-dir", str(Path(td) / "w"), "--no-meter").returncode != 0, "--no-meter must be rejected on run"
        assert run_cli("run", "--source", str(src), "--work-dir", str(Path(td) / "w"), "--semantic-only").returncode != 0, "--semantic-only must be rejected on run"
        # Unified scribed.gate.run_gate must return scribed.gate.v1
        old_env = os.environ.get("SCRIBED_TEST_OFFLINE_METER")
        os.environ["SCRIBED_TEST_OFFLINE_METER"] = "1"
        try:
            ok_py, rec_py = scribed.gate.run_gate(str(clean), source_path=str(src))
            assert ok_py is True and rec_py["schema"] == "scribed.gate.v1", rec_py
        finally:
            if old_env is None:
                os.environ.pop("SCRIBED_TEST_OFFLINE_METER", None)
            else:
                os.environ["SCRIBED_TEST_OFFLINE_METER"] = old_env
        print("PASS gate (unified schema + offline test env + bypass flags rejected)")

        # 7. Proxied cadence meter loopback API (health, auth, scan, gate PASS & FAIL)
        def fake_scanner(text: str, draft_id: int | None) -> dict:
            score = 97 if "softspace" in text else 42
            return {
                "cadence_score": score,
                "editorial_pct": score,
                "blended_pct": 0,
                "synthetic_pct": 100 - score,
                "fraction_editorial": score / 100.0,
                "fraction_blended": 0.0,
                "fraction_synthetic": (100 - score) / 100.0,
                "words": len(text.split()),
                "paragraphs": 1,
                "elapsed_s": 0.01,
            }

        srv = scribed.meter_client.build_meter_proxy_server(
            host="127.0.0.1", port=0, token="smoke-tok", scanner_fn=fake_scanner
        )
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            proxy_addr = f"127.0.0.1:{port}"
            p_env = {"SCRIBE_METER_PROXY_URL": proxy_addr, "SCRIBE_METER_PROXY_TOKEN": "smoke-tok"}

            r_scan = run_cli("scan", str(clean_long), "--json", extra_env=p_env)
            assert r_scan.returncode == 0, f"proxied scan failed: {r_scan.stdout}\n{r_scan.stderr}"
            sc = json.loads(r_scan.stdout)
            assert sc["cadence_score"] == 97 and sc["via"] == "proxy", sc

            r_pgate_ok = run_cli("gate", str(clean_long), "--source", str(src), "--meter", "--bar", "94", "--json", extra_env=p_env)
            assert r_pgate_ok.returncode == 0, f"proxied gate PASS failed: {r_pgate_ok.stdout}\n{r_pgate_ok.stderr}"
            g_ok = json.loads(r_pgate_ok.stdout)
            assert g_ok["status"] == "PASS" and g_ok["checks"]["meter"]["result"]["cadence_score"] == 97
            assert g_ok["checks"]["meter"]["result"]["via"] == "proxy"

            r_pgate_ref = run_cli("gate", str(clean_long), "--source", str(src), "--meter", "--bar", "99", "--json", extra_env=p_env)
            assert r_pgate_ref.returncode == 0, f"proxied gate should PASS with meter recorded as reference signal when 1-4 pass: {r_pgate_ref.stdout}"
            g_ref = json.loads(r_pgate_ref.stdout)
            assert g_ref["status"] == "PASS" and g_ref["checks"]["meter"]["mode"] == "reference"
            assert g_ref["checks"]["meter"]["ok"] is False and g_ref["checks"]["meter"]["available"] is True
            assert g_ref["checks"]["meter"]["result"]["cadence_score"] == 97

            # Negative control: wrong bearer token fails closed
            r_unauth = run_cli(
                "gate", str(clean_long), "--meter", "--json",
                extra_env={"SCRIBE_METER_PROXY_URL": proxy_addr, "SCRIBE_METER_PROXY_TOKEN": "wrong-tok"},
            )
            assert r_unauth.returncode != 0, "wrong proxy token must fail closed"
        finally:
            srv.shutdown()
            srv.server_close()
        print("PASS proxied cadence meter API (scan, gate PASS/FAIL, auth fail-closed)")

    print("ALL SCRIBED SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
