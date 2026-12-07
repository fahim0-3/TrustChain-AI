import unittest

from app.dashboard import build_dashboard_metrics


class DashboardMetricsTests(unittest.TestCase):
    def test_builds_outcome_policy_feedback_and_recent_decision_metrics(self):
        reports = [
            {"id": "d1", "case_id": "c1", "decision": "APPROVE", "trust_score": 91,
             "created_at": "2026-12-01T10:00:00+00:00",
             "report_json": {"policy_checks": [{"status": "PASS"}]}},
            {"id": "d2", "case_id": "c2", "decision": "REJECT", "trust_score": 72,
             "created_at": "2026-12-01T11:00:00+00:00",
             "report_json": {"policy_checks": [{"status": "FAIL", "action": "REJECT"}]}},
            {"id": "d3", "case_id": "c3", "decision": "MANUAL_REVIEW", "trust_score": 45,
             "created_at": "2026-12-01T12:00:00+00:00", "report_json": {"policy_checks": []}},
        ]
        outcomes = [
            {"decision_id": "d1", "verified_decision": "APPROVE"},
            {"decision_id": "d2", "verified_decision": "APPROVE"},
            {"decision_id": "missing", "verified_decision": "REJECT"},
        ]
        result = build_dashboard_metrics(reports, outcomes, {"c3": "Recent case"}, {"valid": True})
        self.assertEqual(result["decision_counts"], {"APPROVE": 1, "REJECT": 1, "MANUAL_REVIEW": 1})
        self.assertEqual(result["trust_score_distribution"],
                         {"below_60": 1, "60_to_79": 1, "80_to_89": 0, "90_to_100": 1})
        self.assertEqual(result["policy_violations"], 1)
        self.assertEqual(result["feedback"], {"verified_outcomes": 2, "matched_predictions": 1,
                                               "accuracy_percent": 50.0})
        self.assertEqual(result["recent_decisions"][0]["case_title"], "Recent case")
        self.assertEqual(result["ledger"], {"valid": True})

    def test_empty_workspace_reports_unknown_feedback_accuracy(self):
        result = build_dashboard_metrics([], [], {}, {"valid": True})
        self.assertEqual(result["total_decisions"], 0)
        self.assertIsNone(result["feedback"]["accuracy_percent"])
        self.assertEqual(result["recent_decisions"], [])
        self.assertEqual(result["confidence_diagnostics"]["status"], "insufficient_data")
        self.assertIsNone(result["confidence_diagnostics"]["brier_score"])

    def test_confidence_diagnostics_wait_for_verified_sample_threshold(self):
        reports = [{"id": f"d{i}", "case_id": f"c{i}", "decision": "APPROVE",
                    "trust_score": 90, "created_at": str(i), "report_json": {}}
                   for i in range(20)]
        outcomes = [{"decision_id": f"d{i}", "verified_decision": "APPROVE" if i < 18 else "REJECT"}
                    for i in range(20)]
        diagnostics = build_dashboard_metrics(reports, outcomes, {}, {"valid": True})["confidence_diagnostics"]
        self.assertEqual(diagnostics["status"], "measured")
        self.assertEqual(diagnostics["sample_count"], 20)
        self.assertIn("does not establish calibrated probabilities", diagnostics["interpretation"])
        self.assertIsNotNone(diagnostics["brier_score"])
        self.assertAlmostEqual(diagnostics["bins"][-1]["observed_accuracy"], 0.9)


if __name__ == "__main__":
    unittest.main()
