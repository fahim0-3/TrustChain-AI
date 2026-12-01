import unittest
from app.decision_snapshot import create_snapshot, load_snapshot


class DecisionSnapshotTests(unittest.TestCase):
    def test_snapshot_stays_unchanged_when_case_changes_and_replay_is_modified(self):
        case = {"claims": [{"claim_id": "c1", "value": "100"}], "documents": []}
        report = {"input_snapshot": create_snapshot(case, [], {"e1": 0.8})}
        case["claims"].append({"claim_id": "new", "value": "200"})
        replay = load_snapshot(report)
        self.assertEqual(len(replay["case"]["claims"]), 1)
        replay["case"]["claims"][0]["value"] = "900"
        self.assertEqual(load_snapshot(report)["case"]["claims"][0]["value"], "100")

    def test_tampered_snapshot_and_legacy_decision_are_rejected(self):
        report = {"input_snapshot": create_snapshot({"claims": []}, [], {})}
        report["input_snapshot"]["payload"]["reliability"]["fake"] = 1
        with self.assertRaisesRegex(ValueError, "integrity"):
            load_snapshot(report)
        with self.assertRaisesRegex(ValueError, "predates"):
            load_snapshot({})
