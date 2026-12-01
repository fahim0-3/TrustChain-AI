import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app, issue_session


class ApiSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_protected_route_requires_auth_and_returns_correlation_id(self):
        response = self.client.get("/api/v1/dashboard/metrics")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Sign in to access this workspace.")
        UUID(response.headers["x-correlation-id"])
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_invalid_demo_password_is_rejected_and_correlated(self):
        response = self.client.post("/api/v1/auth/session", json={"password": "incorrect"})
        self.assertEqual(response.status_code, 401)
        UUID(response.headers["x-correlation-id"])

    def test_upload_rejects_unsupported_media_type_before_storing(self):
        case = {"id": "case-1", "documents": [], "claims": []}
        with patch("app.main.repositories.load_case", return_value=case):
            response = self.client.post(
                "/api/v1/cases/case-1/documents",
                headers={"Authorization": f"Bearer {issue_session()}"},
                files={"file": ("payload.bin", b"not a document", "application/octet-stream")},
            )
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.json()["detail"], "Unsupported file type")

    def test_upload_rejects_pdf_with_invalid_signature(self):
        case = {"id": "case-1", "documents": [], "claims": []}
        with patch("app.main.repositories.load_case", return_value=case):
            response = self.client.post(
                "/api/v1/cases/case-1/documents",
                headers={"Authorization": f"Bearer {issue_session()}"},
                files={"file": ("invoice.pdf", b"not really a PDF", "application/pdf")},
            )
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.json()["detail"], "Invalid PDF signature")

    def test_case_timeline_returns_chronological_safe_event_metadata(self):
        case = {"id": "case-1", "title": "Review", "documents": [], "claims": []}
        db = MagicMock()
        db.get.return_value = SimpleNamespace(created_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
        db.scalars.side_effect = [
            SimpleNamespace(all=lambda: []),
            SimpleNamespace(all=lambda: []),
            SimpleNamespace(all=lambda: []),
        ]
        session_context = MagicMock()
        session_context.__enter__.return_value = db
        with patch("app.main.get_case", return_value=case), \
             patch("app.main.SessionLocal", return_value=session_context):
            response = self.client.get(
                "/api/v1/cases/case-1/timeline",
                headers={"Authorization": f"Bearer {issue_session()}"},
            )
        self.assertEqual(response.status_code, 200)
        events = response.json()["events"]
        self.assertEqual([item["kind"] for item in events], ["case"])
        self.assertNotIn("payload", events[0])
        UUID(response.headers["x-correlation-id"])

    def test_dashboard_metrics_route_returns_aggregate_contract(self):
        reports = [SimpleNamespace(id="decision-1", case_id="case-1", decision="APPROVE",
                                   trust_score=91.0, report_json={"policy_checks": []},
                                   created_at=datetime(2026, 12, 1, tzinfo=timezone.utc))]
        outcomes = [SimpleNamespace(decision_id="decision-1", verified_decision="APPROVE")]
        cases = [SimpleNamespace(id="case-1", title="Demo case")]
        db = MagicMock()
        db.scalars.side_effect = [
            SimpleNamespace(all=lambda: reports),
            SimpleNamespace(all=lambda: outcomes),
            SimpleNamespace(all=lambda: cases),
        ]
        session_context = MagicMock()
        session_context.__enter__.return_value = db
        with patch("app.main.SessionLocal", return_value=session_context), \
             patch("app.main.verify_ledger", return_value={"valid": True, "checked_events": 1}):
            response = self.client.get("/api/v1/dashboard/metrics",
                                       headers={"Authorization": f"Bearer {issue_session()}"})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["decision_counts"]["APPROVE"], 1)
        self.assertEqual(payload["feedback"]["accuracy_percent"], 100.0)
        self.assertEqual(payload["recent_decisions"][0]["case_title"], "Demo case")
        UUID(response.headers["x-correlation-id"])

    def test_analysis_fails_closed_when_no_policy_bundle_is_active(self):
        case = {"id": "case-1", "created_at": "2026-12-01T00:00:00+00:00",
                "documents": [], "claims": []}
        db = MagicMock()
        session_context = MagicMock()
        session_context.__enter__.return_value = db
        with (
            patch("app.main.SessionLocal", return_value=session_context),
            patch("app.main.repositories.load_case", return_value=case),
            patch("app.main.resolve_bundle", side_effect=LookupError("no active policy")),
            patch("app.main.ledger_add", return_value="ledger-hash"),
            patch("app.main.repositories.save_decision"),
            patch("app.main.repositories.save_audit"),
        ):
            response = self.client.post(
                "/api/v1/cases/case-1/analyze",
                headers={"Authorization": f"Bearer {issue_session()}"},
            )
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["decision"], "MANUAL_REVIEW")
        self.assertEqual(report["audit"]["verdict"], "INSUFFICIENT")
        self.assertEqual(report["versions"]["policy_bundle"], "unavailable")
        self.assertEqual(report["ledger_event_hash"], "ledger-hash")


if __name__ == "__main__":
    unittest.main()
