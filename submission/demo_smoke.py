#!/usr/bin/env python3
"""Exercise one real sample upload and decision through the running API."""
from __future__ import annotations

import json
import os
import sys
import time
import uuid
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "frontend" / "public" / "demo" / "invoice-valid.txt"
BASE_URL = os.getenv("TRUSTCHAIN_BASE_URL", "http://localhost:5173").rstrip("/")


def local_password() -> str:
    password = os.getenv("APP_DEMO_PASSWORD")
    if password:
        return password
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line.startswith("APP_DEMO_PASSWORD="):
                value = line.split("=", 1)[1].strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                return value
    return "local-demo-change-me"


def request(path: str, *, token: str = "", body: bytes | None = None,
            content_type: str = "application/json", method: str = "GET"):
    headers = {"Content-Type": content_type}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE_URL + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            payload = response.read()
            return json.loads(payload) if payload else None
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"{method} {path} returned HTTP {error.code}: {detail}") from error


def json_body(value: dict) -> bytes:
    return json.dumps(value).encode("utf-8")


def upload_body(filename: str, content: bytes) -> tuple[bytes, str]:
    boundary = "TrustChainDemoBoundary"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


def main() -> int:
    if not SAMPLE.is_file():
        raise SystemExit(f"Missing synthetic fixture: {SAMPLE}")
    started = time.perf_counter()
    session = request("/api/v1/auth/session", method="POST",
                      body=json_body({"username": "demo-admin", "password": os.getenv("APP_ADMIN_PASSWORD", "demo-admin-change-me")}))
    token = session["access_token"]
    invoice_id = f"INV-DEMO-{uuid.uuid4().hex[:8].upper()}"
    case = request("/api/v1/cases", token=token, method="POST",
                   body=json_body({"title": "Synthetic submission demo"}))
    content = SAMPLE.read_bytes().replace(b"INV-2026-001", invoice_id.encode("ascii"))
    payload, content_type = upload_body(SAMPLE.name, content)
    request(f"/api/v1/cases/{case['id']}/documents", token=token,
            method="POST", body=payload, content_type=content_type)
    initial_report = request(f"/api/v1/cases/{case['id']}/analyze", token=token,
                             method="POST")
    evidence = request(f"/api/v1/cases/{case['id']}/evidence", token=token)
    claims_by_field = {claim["field_name"]: claim for claim in evidence.get("claims", [])}
    expected_fixture = {"invoice_id": invoice_id, "vendor": "Example Office Supplies", "amount": "1250.00"}
    for field, expected_value in expected_fixture.items():
        claim = claims_by_field.get(field)
        if claim is None or str(claim.get("value")) != expected_value:
            raise RuntimeError(f"Synthetic fixture did not extract the expected {field} value")
        request(f"/api/v1/cases/{case['id']}/claims/{claim['claim_id']}/verification", token=token,
                method="POST", body=json_body({
                    "status": "verified",
                    "note": "Automated smoke check matched this claim against the known synthetic fixture.",
                }))
    report = request(f"/api/v1/cases/{case['id']}/analyze", token=token, method="POST")
    if report["decision"] != "APPROVE" or report["trust_score"] <= initial_report["trust_score"]:
        raise RuntimeError("Reviewing the valid synthetic claims did not raise a new approval decision")
    evidence = request(f"/api/v1/cases/{case['id']}/evidence", token=token)
    graph = request(f"/api/v1/cases/{case['id']}/graph", token=token)
    timeline = request(f"/api/v1/cases/{case['id']}/timeline", token=token)
    exported = request(f"/api/v1/decisions/{report['decision_id']}/export", token=token)
    ledger = request("/api/v1/ledger/verify", token=token)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    summary = {
        "status": "passed",
        "synthetic_fixture": SAMPLE.name,
        "case_id": case["id"],
        "decision_id": report["decision_id"],
        "decision": report["decision"],
        "initial_decision": initial_report["decision"],
        "initial_trust_score": initial_report["trust_score"],
        "trust_score": report.get("trust_score"),
        "reviewed_claims": len(expected_fixture),
        "score_components": report.get("score_breakdown", {}).get("components", {}),
        "reasons": report.get("reasons", []),
        "missing_evidence": report.get("missing_evidence", []),
        "contradictions": len(report.get("contradictions", [])),
        "policy_statuses": {item["policy"]: item["status"] for item in report.get("policy_checks", [])},
        "audit_verdict": report.get("audit", {}).get("verdict"),
        "parsed_claims": len(evidence.get("claims", [])),
        "graph_nodes": len(graph.get("nodes", [])),
        "graph_edges": len(graph.get("edges", [])),
        "timeline_events": len(timeline.get("events", [])),
        "export_returned_report": bool(exported),
        "ledger_valid": ledger.get("valid"),
        "end_to_end_ms": elapsed_ms,
        "measurement_scope": "One local authenticated API path: sign-in, create, upload, analyze, validate and record three known synthetic claims, reanalyze, evidence, graph, timeline, export, and ledger verify. Includes host, database, and cache effects; not a production benchmark.",
    }
    print(json.dumps(summary, indent=2))
    return 0 if ledger.get("valid") and summary["parsed_claims"] > 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, KeyError, ValueError, urllib.error.URLError) as error:
        print(f"Demo smoke failed: {error}", file=sys.stderr)
        raise SystemExit(1)
