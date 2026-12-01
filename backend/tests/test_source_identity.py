import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import EvidenceSource, EvidenceSourceBinding, SourceReliability
from app.repositories import bind_evidence_source, source_reliability, update_source_reliability
from app.decision_audit import calculate_score
from app.policy_config import load_bundle
from app.policy_engine import evaluate
from pathlib import Path


class SourceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        for model in (EvidenceSource, EvidenceSourceBinding, SourceReliability):
            model.__table__.create(self.engine)
        self.db = Session(self.engine)
        self.db.add_all([EvidenceSource(id="issuer-a", reference="a", display_name="Issuer A"),
                         EvidenceSource(id="issuer-b", reference="b", display_name="Issuer B")])
        self.db.commit()
        bind_evidence_source(self.db, "upload-old", "issuer-a")
        bind_evidence_source(self.db, "upload-new", "issuer-a")
        bind_evidence_source(self.db, "other-upload", "issuer-b")
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_failure_changes_future_upload_score_but_not_another_issuer(self):
        bundle = load_bundle(Path("policies/demo-expense.json"))
        claims = [{"field_name": key, "value": value, "evidence_id": "upload-new",
                   "source_id": "source:issuer-a", "currency": "INR" if key == "amount" else None}
                  for key, value in [("amount", "1000"), ("vendor", "Example"), ("invoice_id", "NEW-1")]]
        case = {"documents": [], "claims": claims}
        checks = evaluate(bundle, claims)
        before = calculate_score(case, bundle, checks, [], {"verdict": "AGREE"})["score"]
        update_source_reliability(self.db, ["upload-old"], True, "grounded reviewer attribution")
        learned = source_reliability(self.db, {"upload-new", "other-upload", "unregistered"})
        after = calculate_score(case, bundle, checks, [], {"verdict": "AGREE"}, learned)["score"]
        self.assertLess(after, before)
        self.assertAlmostEqual(learned["upload-new"], 9 / 11)
        self.assertNotIn("other-upload", learned)
        self.assertNotIn("unregistered", learned)

    def test_multiple_uploads_reward_registered_source_once(self):
        update_source_reliability(self.db, ["upload-old", "upload-new", "upload-old"], False, "verified")
        learned = source_reliability(self.db, {"upload-old", "upload-new"})
        self.assertAlmostEqual(learned["upload-old"], 10 / 11)
        self.assertEqual(learned["upload-old"], learned["upload-new"])

    def test_unknown_source_cannot_be_bound(self):
        with self.assertRaises(LookupError):
            bind_evidence_source(self.db, "untrusted-upload", "made-up-source")

    def test_legacy_upload_history_is_retained(self):
        update_source_reliability(self.db, ["legacy-upload"], True, "legacy source failure")
        self.assertAlmostEqual(source_reliability(self.db, {"legacy-upload"})["legacy-upload"], 9 / 11)
