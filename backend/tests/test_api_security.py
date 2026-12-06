import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app, issue_session, validate_runtime_config


class ApiSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        db = MagicMock()
        self.db = db
        db.get.return_value = None
        session_context = MagicMock()
        session_context.__enter__.return_value = db
        session_patcher = patch("app.main.SessionLocal", return_value=session_context)
        session_patcher.start()
        self.addCleanup(session_patcher.stop)

    def test_protected_route_requires_auth_and_returns_correlation_id(self):
        response = self.client.get("/api/v1/dashboard/metrics")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Sign in to access this workspace.")
        UUID(response.headers["x-correlation-id"])
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_claim_verification_route_requires_auth_and_rejects_unknown_status(self):
        path = "/api/v1/cases/case-1/claims/claim-1/verification"
        unauthorized = self.client.post(path, json={"status": "verified"})
        self.assertEqual(unauthorized.status_code, 401)
        invalid = self.client.post(path, headers={"Authorization": f"Bearer {issue_session()}"},
                                   json={"status": "approved"})
        self.assertEqual(invalid.status_code, 422)

    def test_missing_claim_requires_reviewer_and_cited_document_page(self):
        path = "/api/v1/cases/case-1/claims"
        body = {"field_name": "vendor", "value": "Delannoy", "note": "Supplier heading on page 1",
                "document_id": "doc-1", "page": 1}
        denied = self.client.post(path, headers={"Authorization": f"Bearer {issue_session(role='submitter')}"}, json=body)
        self.assertEqual(denied.status_code, 403)
        self.db.scalar.return_value = None
        missing_document = self.client.post(path, headers={"Authorization": f"Bearer {issue_session()}"}, json=body)
        self.assertEqual(missing_document.status_code, 404)
        self.db.scalar.side_effect = [SimpleNamespace(id="doc-1", page_count=1), None]
        with patch("app.main.ledger_add"):
            added = self.client.post(path, headers={"Authorization": f"Bearer {issue_session()}"}, json=body)
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.json()["verification_status"], "unverified")
        self.assertEqual(self.db.add.call_args.args[0].source_locator_json["evidence_id"], "doc-1")

    def test_review_queue_requires_auth_and_rejects_invalid_review_updates(self):
        queue = self.client.get("/api/v1/reviews/queue")
        self.assertEqual(queue.status_code, 401)
        headers = {"Authorization": f"Bearer {issue_session()}"}
        invalid_status = self.client.post("/api/v1/cases/case-1/review", headers=headers,
                                          json={"status": "CLOSED"})
        missing_resolution_note = self.client.post(
            "/api/v1/cases/case-1/review", headers=headers,
            json={"status": "RESOLVED", "note": "   "},
        )
        self.assertEqual(invalid_status.status_code, 422)
        self.assertEqual(missing_resolution_note.status_code, 422)

    def test_invalid_demo_password_is_rejected_and_correlated(self):
        response = self.client.post("/api/v1/auth/session", json={"password": "incorrect"})
        self.assertEqual(response.status_code, 401)
        UUID(response.headers["x-correlation-id"])

    def test_production_config_rejects_placeholder_secrets_and_non_https_origins(self):
        with self.assertRaisesRegex(RuntimeError, "APP_DEMO_PASSWORD"):
            validate_runtime_config("production", "local-demo-change-me",
                                    "a" * 40, ["https://workspace.example"])
        with self.assertRaisesRegex(RuntimeError, "APP_SECRET"):
            validate_runtime_config("prod", "strong-password-value",
                                    "local-only-change-this-secret-before-deployment",
                                    ["https://workspace.example"])
        with self.assertRaisesRegex(RuntimeError, "HTTPS"):
            validate_runtime_config("production", "strong-password-value",
                                    "a" * 40, ["http://workspace.example"])
        with self.assertRaisesRegex(RuntimeError, "PostgreSQL"):
            validate_runtime_config("production", "strong-password-value", "a" * 40,
                                    ["https://workspace.example"],
                                    database_url="postgresql+psycopg://app:trustchain@db/trustchain")
        with self.assertRaisesRegex(RuntimeError, "S3 storage"):
            validate_runtime_config("production", "strong-password-value", "a" * 40,
                                    ["https://workspace.example"],
                                    database_url="postgresql+psycopg://app:strong-db-password@db/trustchain",
                                    storage_backend="s3", storage_access_key="access-key",
                                    storage_secret_key="short-secret")
        validate_runtime_config("production", "strong-password-value", "a" * 40,
                                ["https://workspace.example"],
                                database_url="postgresql+psycopg://app:strong-db-password@db/trustchain")

    def test_health_reports_database_and_configured_storage_readiness(self):
        storage = SimpleNamespace(check=MagicMock(return_value=True))
        with patch("app.main.check_database", return_value=True), \
             patch("app.main.get_storage", return_value=storage):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "status": "ok", "storage": {"backend": "local", "ready": True},
            "database": "ready",
        })

        with patch("app.main.check_database", return_value=True), \
             patch("app.main.get_storage", side_effect=OSError("storage unavailable")):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "degraded")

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

    def test_upload_limit_uses_configured_megabytes(self):
        case = {"id": "case-1", "documents": [], "claims": []}
        with patch("app.main.MAX_UPLOAD_MB", 1), \
             patch("app.main.repositories.load_case", return_value=case):
            response = self.client.post(
                "/api/v1/cases/case-1/documents",
                headers={"Authorization": f"Bearer {issue_session()}"},
                files={"file": ("large.txt", b"x" * (1024 * 1024 + 1), "text/plain")},
            )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["detail"], "File exceeds 1 MB limit")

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
        db.get.return_value = SimpleNamespace(
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            organization_id="demo", created_by=None,
        )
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
        db.get.return_value = None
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
