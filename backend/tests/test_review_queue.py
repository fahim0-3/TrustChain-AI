import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.review_queue import calculate_review_priority
from app.main import app, issue_session


class ReviewQueuePriorityTests(unittest.TestCase):
    def test_prioritizes_missing_evidence_conflicts_and_uncertainty(self):
        result = calculate_review_priority("MANUAL_REVIEW", 52, {
            "missing_evidence": ["invoice_id", "manager_approval"],
            "contradictions": [
                {"severity": "high", "status": "open"},
                {"severity": "low", "status": "open"},
                {"severity": "high", "status": "resolved"},
            ],
            "audit": {"verdict": "DISAGREE"},
            "score_breakdown": {"approve_threshold": 80},
            "documents": [{"extraction_status": "pending"}],
            "workflow_errors": [],
        })
        self.assertEqual(result["priority"], "HIGH")
        self.assertEqual(result["unresolved_contradictions"], 2)
        self.assertEqual(result["missing_evidence"], ["invoice_id", "manager_approval"])
        self.assertEqual(result["priority_score"], 100)
        self.assertGreaterEqual(len(result["risk_reasons"]), 5)

    def test_cleared_low_risk_case_gets_low_priority(self):
        result = calculate_review_priority("APPROVE", 94, {
            "missing_evidence": [], "contradictions": [], "audit": {"verdict": "AGREE"},
        })
        self.assertEqual(result["priority"], "LOW")
        self.assertEqual(result["priority_score"], 0)
        self.assertTrue(result["risk_reasons"])

    def test_queue_endpoint_returns_rank_reasons_and_latest_decision(self):
        decision = SimpleNamespace(
            id="decision-1", decision="MANUAL_REVIEW", trust_score=60,
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            report_json={"missing_evidence": ["invoice_id"], "contradictions": [],
                         "audit": {"verdict": "INSUFFICIENT"}},
        )
        case = SimpleNamespace(
            id="case-1", title="Invoice check", review_status="OPEN", assigned_to=None,
            review_note="", review_updated_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        db = MagicMock()
        db.execute.return_value.all.return_value = [(decision, case)]
        session_context = MagicMock()
        session_context.__enter__.return_value = db
        with patch("app.main.SessionLocal", return_value=session_context):
            response = TestClient(app).get(
                "/api/v1/reviews/queue",
                headers={"Authorization": f"Bearer {issue_session()}"},
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["decision_id"], "decision-1")
        self.assertEqual(payload["items"][0]["review_status"], "OPEN")
        self.assertEqual(payload["items"][0]["priority"], "HIGH")
        self.assertTrue(any("Missing required evidence" in reason
                            for reason in payload["items"][0]["risk_reasons"]))

    def test_review_update_saves_status_assignment_note_and_ledger_event(self):
        case = SimpleNamespace(id="case-1", organization_id="demo", created_by=None,
                               review_status="OPEN", assigned_to=None,
                               review_note="", review_updated_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
        db = MagicMock()
        db.get.return_value = case
        session_context = MagicMock()
        session_context.__enter__.return_value = db
        with patch("app.main.SessionLocal", return_value=session_context), \
             patch("app.main.ledger_add", return_value="event-hash") as ledger_add:
            response = TestClient(app).post(
                "/api/v1/cases/case-1/review",
                headers={"Authorization": f"Bearer {issue_session()}"},
                json={"status": "IN_REVIEW", "assigned_to": "  Finance reviewer  ",
                      "note": "  Checking the invoice  "},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["assigned_to"], "Finance reviewer")
        self.assertEqual(response.json()["review_note"], "Checking the invoice")
        ledger_add.assert_called_once()
        self.assertEqual(ledger_add.call_args.args[0], "REVIEW_QUEUE_UPDATED")


if __name__ == "__main__":
    unittest.main()
