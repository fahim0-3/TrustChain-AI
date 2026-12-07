#!/usr/bin/env python3
"""Exercise one real sample upload and decision through the running API."""
from __future__ import annotations

import json
import argparse
from datetime import datetime, timezone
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


def upload_body(filename: str, content: bytes, source_id: str = "") -> tuple[bytes, str]:
    boundary = "TrustChainDemoBoundary"
    source = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"source_id\"\r\n\r\n{source_id}\r\n"
              if source_id else "")
    body = (
        source +
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: text/plain\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


def reviewed_invoice(token: str, title: str, source_id: str = "") -> tuple[dict, dict, dict]:
    invoice_id = f"INV-DEMO-{uuid.uuid4().hex[:8].upper()}"
    case = request("/api/v1/cases", token=token, method="POST",
                   body=json_body({"title": title}))
    content = SAMPLE.read_bytes().replace(b"INV-2026-001", invoice_id.encode("ascii"))
    payload, content_type = upload_body(SAMPLE.name, content, source_id)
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
    return case, initial_report, report


def learning_demo(token: str, source_id: str, baseline: dict, control_source_id: str) -> dict:
    _, _, control_before = reviewed_invoice(token, "Synthetic learning control", control_source_id)
    cited = baseline["evidence_used"][0]
    request(f"/api/v1/decisions/{baseline['decision_id']}/feedback", token=token, method="POST",
            body=json_body({"verified_decision": "REJECT", "evidence": [cited],
                            "note": "Synthetic test outcome: deliberately injected mismatch, not an external business outcome."}))
    request(f"/api/v1/decisions/{baseline['decision_id']}/attribution", token=token, method="POST",
            body=json_body({"category": "SOURCE", "contributors": [cited], "confidence": 0.95,
                            "evidence": [cited], "rationale": "Synthetic exercise: predeclared issuer error to demonstrate future reliability updates."}))
    _, _, after = reviewed_invoice(token, "Synthetic learning after attribution", source_id)
    control_after = request(f"/api/v1/cases/{control_before['case_id']}/analyze", token=token, method="POST")
    history = request(f"/api/v1/sources/{source_id}/reliability", token=token)
    frozen = request(f"/api/v1/decisions/{baseline['decision_id']}/export", token=token)
    if not after["trust_score"] < baseline["trust_score"]:
        raise RuntimeError("Attributed source failure did not lower future confidence")
    before_score, after_score = baseline["score_breakdown"], after["score_breakdown"]
    if (before_score["weights"] != after_score["weights"]
            or before_score["approve_threshold"] != after_score["approve_threshold"]
            or before_score["source_reliability_inputs"].keys() != after_score["source_reliability_inputs"].keys()
            or not after_score["components"]["source_reliability"] < before_score["components"]["source_reliability"]
            or any(value != after_score["components"].get(key)
                   for key, value in before_score["components"].items() if key != "source_reliability")):
        raise RuntimeError("Learning comparison changed inputs other than source reliability")
    if control_before["score_breakdown"] != control_after["score_breakdown"]:
        raise RuntimeError("Learning changed the unrelated issuer's score inputs")
    if frozen != baseline:
        raise RuntimeError("Learning changed the original decision snapshot")
    if not any(item["decision_id"] == baseline["decision_id"] and item["direction"] == "decrease"
               for item in history["history"]):
        raise RuntimeError("Issuer history omitted the attributed failure")
    claims = request(f"/api/v1/cases/{baseline['case_id']}/evidence", token=token)["claims"]
    category = next(claim for claim in claims if claim["field_name"] == "category")
    replay = request(f"/api/v1/decisions/{baseline['decision_id']}/replay", token=token, method="POST",
                     body=json_body({"overrides": [{"claim_id": category["claim_id"],
                                                    "normalized_value_json": {"value": "prohibited"}}],
                                     "reason": "Synthetic counterfactual; preserve the operational decision."}))
    if replay["decision"] != "REJECT":
        raise RuntimeError("Prohibited-category replay did not reject")

    def measurement(report):
        return {key: report[key] for key in ("case_id", "decision_id", "decision", "trust_score", "score_breakdown")}

    return {"scope": "Synthetic outcome and source attribution; demonstrates mechanics, not real-world learning effectiveness.",
            "baseline": measurement(baseline), "after_attribution": measurement(after),
            "control_before": measurement(control_before), "control_after": measurement(control_after),
            "score_delta": round(after["trust_score"] - baseline["trust_score"], 2),
            "issuer_history": history, "original_snapshot_preserved": True,
            "replay_decision_id": replay["decision_id"], "replay_decision": replay["decision"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learning", action="store_true", help="Persist an attributed failure, later invoice, unrelated control, and replay")
    args = parser.parse_args()
    if not SAMPLE.is_file():
        raise SystemExit(f"Missing synthetic fixture: {SAMPLE}")
    started = time.perf_counter()
    session = request("/api/v1/auth/session", method="POST",
                      body=json_body({"username": "demo-admin", "password": os.getenv("APP_ADMIN_PASSWORD", "demo-admin-change-me")}))
    token = session["access_token"]
    source_id = control_id = ""
    if args.learning:
        for label in ("Learning issuer", "Control issuer"):
            source = request("/api/v1/sources", token=token, method="POST",
                             body=json_body({"reference": f"synthetic-{uuid.uuid4().hex}",
                                             "display_name": f"Synthetic {label}"}))
            if source_id:
                control_id = source["id"]
            else:
                source_id = source["id"]
    case, initial_report, report = reviewed_invoice(token, "Synthetic submission demo", source_id)
    learning = learning_demo(token, source_id, report, control_id) if args.learning else None
    if request(f"/api/v1/decisions/{initial_report['decision_id']}", token=token) != initial_report:
        raise RuntimeError("The initial manual-review snapshot changed")
    evidence = request(f"/api/v1/cases/{case['id']}/evidence", token=token)
    graph = request(f"/api/v1/cases/{case['id']}/graph", token=token)
    timeline = request(f"/api/v1/cases/{case['id']}/timeline", token=token)
    exported = request(f"/api/v1/decisions/{report['decision_id']}/export", token=token)
    if exported != report:
        raise RuntimeError("Feedback or replay changed the saved operational decision")
    ledger = request("/api/v1/ledger/verify", token=token)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    summary = {
        "status": "passed",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "synthetic_fixture": SAMPLE.name,
        "case_id": case["id"],
        "decision_id": report["decision_id"],
        "decision": report["decision"],
        "initial_decision": initial_report["decision"],
        "initial_trust_score": initial_report["trust_score"],
        "trust_score": report.get("trust_score"),
        "reviewed_claims": 3,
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
        "learning": learning,
        "end_to_end_ms": elapsed_ms,
        "measurement_scope": "Authenticated synthetic API exercise with real persisted records. Includes intake, claim review, reanalysis, graph, timeline, export, and ledger verification; --learning adds cross-case attribution and a control. Includes host/database/cache effects; not a production benchmark.",
    }
    print(json.dumps(summary, indent=2))
    return 0 if ledger.get("valid") and summary["parsed_claims"] > 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, KeyError, ValueError, urllib.error.URLError) as error:
        print(f"Demo smoke failed: {error}", file=sys.stderr)
        raise SystemExit(1)
