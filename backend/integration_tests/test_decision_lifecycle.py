"""API + PostgreSQL lifecycle checks; all sample rows roll back after each test."""
import unittest
import uuid
import fitz
from contextlib import contextmanager
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import engine
from app.main import app, issue_session, request_is_rate_limited


class DecisionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        factory = sessionmaker(bind=self.connection, expire_on_commit=False,
                               join_transaction_mode="create_savepoint")

        @contextmanager
        def isolated_session():
            with factory.begin() as session:
                yield session

        self.patches = [patch("app.main._request_times", {}),
                        patch("app.main.SessionLocal", isolated_session),
                        patch("app.decision_workflow.SessionLocal", isolated_session),
                        patch("app.main.embed_texts", return_value=None),
                        patch("app.main.get_storage", return_value=MagicMock()),
                        patch.dict("os.environ", {"LLM_PRIMARY_PROVIDER": "none"})]
        for item in self.patches:
            item.start()
        self.client = TestClient(app, raise_server_exceptions=False)
        self.headers = {"Authorization": f"Bearer {issue_session(role='admin')}"}

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.transaction.rollback()
        self.connection.close()

    def request(self, method, path, **kwargs):
        result = self.client.request(method, "/api/v1" + path, headers=self.headers, **kwargs)
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def source(self):
        return self.request("POST", "/sources", json={"reference": uuid.uuid4().hex,
                                                     "display_name": "Verified demo supplier"})["id"]

    def invoice(self, source):
        case = self.request("POST", "/cases", json={"title": "Isolated lifecycle test"})
        invoice = uuid.uuid4().hex.upper()
        content = f"Vendor: Lifecycle Supplier\nInvoice ID: {invoice}\nAmount: INR 1000.00\n"
        upload = self.request("POST", f"/cases/{case['id']}/documents",
                              files={"file": ("invoice.txt", content.encode(), "text/plain")},
                              data={"source_id": source})
        report = self.request("POST", f"/cases/{case['id']}/analyze")
        return case["id"], upload["document"]["id"], report

    def test_original_document_is_case_scoped(self):
        case_id, document_id, _ = self.invoice(self.source())
        history = self.request("GET", "/cases?limit=100")
        listed = next(item for item in history["items"] if item["case_id"] == case_id)
        self.assertIsNotNone(listed["latest_decision"])
        with patch("app.main.get_storage") as storage:
            storage.return_value.get.return_value = b"original invoice bytes"
            response = self.client.get(
                f"/api/v1/cases/{case_id}/documents/{document_id}/original", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b"original invoice bytes")
            self.assertEqual(response.headers["content-type"], "text/plain; charset=utf-8")
            other_case = self.request("POST", "/cases", json={"title": "Other case"})
            forbidden = self.client.get(
                f"/api/v1/cases/{other_case['id']}/documents/{document_id}/original",
                headers=self.headers)
            self.assertEqual(forbidden.status_code, 404)
            storage.return_value.get.assert_called_once()
            with fitz.open() as pdf:
                page = pdf.new_page()
                page.insert_text((72, 72), "Invoice preview")
                pdf_bytes = pdf.tobytes()
            pdf_upload = self.request("POST", f"/cases/{case_id}/documents",
                                      files={"file": ("preview.pdf", pdf_bytes, "application/pdf")})
            pdf_id = pdf_upload["document"]["id"]
            storage.return_value.get.return_value = pdf_bytes
            preview = self.client.get(
                f"/api/v1/cases/{case_id}/documents/{pdf_id}/pages/1",
                headers=self.headers)
            self.assertEqual(preview.status_code, 200)
            self.assertTrue(preview.content.startswith(b"\x89PNG\r\n\x1a\n"))
            missing_page = self.client.get(
                f"/api/v1/cases/{case_id}/documents/{pdf_id}/pages/2",
                headers=self.headers)
            self.assertEqual(missing_page.status_code, 404)

    def test_case_history_is_scoped_to_submitter_and_tenant(self):
        organization_id = uuid.uuid4().hex
        first_headers = {"Authorization": f"Bearer {issue_session('first', 'submitter', organization_id)}"}
        second_headers = {"Authorization": f"Bearer {issue_session('second', 'submitter', organization_id)}"}
        first = self.client.post("/api/v1/cases", headers=first_headers, json={"title": "First"})
        second = self.client.post("/api/v1/cases", headers=second_headers, json={"title": "Second"})
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        listed = self.client.get("/api/v1/cases", headers=first_headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([item["case_id"] for item in listed.json()["items"]], [first.json()["id"]])
        self.assertNotIn(first.json()["id"],
                         [item["case_id"] for item in self.request("GET", "/cases")["items"]])

    def test_decision_list_and_public_api_catalog(self):
        users = (
            ("decisions-a1", "submitter", "decisions-org-a"),
            ("decisions-a2", "submitter", "decisions-org-a"),
            ("decisions-b", "admin", "decisions-org-b"),
        )
        actor_headers = {username: {"Authorization": f"Bearer {issue_session(username, role, org)}"}
                         for username, role, org in users}
        created = {}
        for username, _role, _org in users:
            case = self.client.post("/api/v1/cases", headers=actor_headers[username],
                                    json={"title": username})
            self.assertEqual(case.status_code, 200, case.text)
            report = self.client.post(f"/api/v1/cases/{case.json()['id']}/analyze",
                                      headers=actor_headers[username])
            self.assertEqual(report.status_code, 200, report.text)
            created[username] = report.json()["decision_id"]

        listed = self.client.get("/api/v1/decisions?limit=10", headers=actor_headers["decisions-a1"])
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["total"], 1)
        self.assertEqual([item["decision_id"] for item in listed.json()["items"]],
                         [created["decisions-a1"]])
        filtered = self.client.get(f"/api/v1/decisions?case_id=missing&limit=1",
                                   headers=actor_headers["decisions-b"])
        self.assertEqual(filtered.status_code, 200, filtered.text)
        self.assertEqual(filtered.json()["total"], 0)

        catalog = self.client.get("/api/v1")
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertIn({"method": "GET", "path": "/api/v1", "authentication": "public"},
                      catalog.json()["endpoints"])
        self.assertIn({"method": "GET", "path": "/api/v1/decisions",
                       "authentication": "bearer"}, catalog.json()["endpoints"])

    def test_dashboard_and_ledger_integrity_are_scoped_to_tenant(self):
        tenant_counts = []
        tenant_ledger_events = []
        for organization_id, username in (("ledger-org-a", "ledger-a"), ("ledger-org-b", "ledger-b")):
            headers = {"Authorization": f"Bearer {issue_session(username, 'admin', organization_id)}"}
            created = self.client.post("/api/v1/cases", headers=headers, json={"title": organization_id})
            self.assertEqual(created.status_code, 200, created.text)
            metrics = self.client.get("/api/v1/dashboard/metrics", headers=headers)
            self.assertEqual(metrics.status_code, 200, metrics.text)
            tenant_counts.append(metrics.json()["ledger"]["checked_events"])
            verify = self.client.get("/api/v1/ledger/verify", headers=headers)
            self.assertEqual(verify.status_code, 200, verify.text)
            self.assertEqual(verify.json(), {"valid": True, "checked_events": 1, "first_invalid": None})
            events = self.client.get("/api/v1/ledger/events", headers=headers)
            self.assertEqual(events.status_code, 200, events.text)
            tenant_ledger_events.append(events.json()["events"])
        self.assertEqual(tenant_counts, [1, 1])
        self.assertEqual([events[0]["sequence_no"] for events in tenant_ledger_events], [1, 1])
        self.assertEqual([events[0]["previous_hash"] for events in tenant_ledger_events],
                         ["0" * 64, "0" * 64])
        self.assertNotEqual(tenant_ledger_events[0][0]["event_hash"],
                            tenant_ledger_events[1][0]["event_hash"])

    def test_production_rate_limit_is_shared_and_resets_each_minute(self):
        with patch("app.main.APP_ENV", "production"), patch("app.main.RATE_LIMIT_REQUESTS", 1), \
             patch("app.main._rate_limit_cleanup_hour", None):
            self.assertFalse(request_is_rate_limited("test-client", minute_window=120))
            self.assertTrue(request_is_rate_limited("test-client", minute_window=120))
            self.assertFalse(request_is_rate_limited("test-client", minute_window=121))

    def test_production_rate_limit_fails_closed_if_database_is_unavailable(self):
        with patch("app.main.APP_ENV", "production"), \
             patch("app.main.SessionLocal", side_effect=RuntimeError("rate-limit database unavailable")):
            response = self.client.get("/api/v1/cases", headers=self.headers)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Request protection is unavailable."})

    def test_attributed_failure_lowers_confidence_in_later_case_from_same_issuer(self):
        issuer = self.source()
        _, evidence, first = self.invoice(issuer)
        self.assertEqual(first["decision"], "MANUAL_REVIEW")
        self.request("POST", f"/decisions/{first['decision_id']}/feedback", json={
            "verified_decision": "REJECT", "verified_by": "Forged reviewer name",
            "note": "Issuer evidence was confirmed incorrect", "evidence": [evidence]})
        outcome = self.request("GET", f"/decisions/{first['decision_id']}/feedback")
        self.assertEqual(outcome["verified_by"], "workspace")
        attributed = self.request("POST", f"/decisions/{first['decision_id']}/attribution", json={
            "category": "SOURCE", "contributors": [evidence], "confidence": 0.95,
            "rationale": "Verified issuer error", "evidence": [evidence]})
        self.assertTrue(attributed["reliability_updated"])
        repeated = self.request("POST", f"/cases/{first['case_id']}/analyze")
        self.request("POST", f"/decisions/{repeated['decision_id']}/feedback", json={
            "verified_decision": "REJECT", "note": "Same issuer error", "evidence": [evidence]})
        duplicate = self.client.post(f"/api/v1/decisions/{repeated['decision_id']}/attribution",
                                     headers=self.headers, json={
            "category": "SOURCE", "contributors": [evidence], "confidence": 0.95,
            "rationale": "Same issuer error", "evidence": [evidence]})
        self.assertEqual(duplicate.status_code, 409)
        _, _, later = self.invoice(issuer)
        _, _, unrelated = self.invoice(self.source())
        self.assertLess(later["trust_score"], first["trust_score"])
        self.assertEqual(first["trust_score"], 77.0)
        self.assertLess(later["trust_score"], first["trust_score"])
        self.assertEqual(unrelated["trust_score"], first["trust_score"])
        self.assertNotEqual(first["evidence_used"], later["evidence_used"])
        graph = self.request("GET", f"/cases/{later['case_id']}/graph")
        self.assertTrue(graph["nodes"])
        timeline = self.request("GET", f"/cases/{later['case_id']}/timeline")
        self.assertTrue(timeline["events"])
        self.assertTrue(self.request("GET", "/ledger/verify")["valid"])

    def test_missing_conflicting_and_prohibited_evidence_take_expected_paths(self):
        cases = [({"amount": "1000"}, "MANUAL_REVIEW"),
                 ({"amount": "1000", "vendor": "Scenario supplier", "invoice_id": uuid.uuid4().hex,
                   "payment_amount": "900"}, "MANUAL_REVIEW"),
                 ({"amount": "1000", "vendor": "Scenario supplier", "invoice_id": uuid.uuid4().hex,
                   "category": "prohibited"}, "REJECT")]
        for facts, expected in cases:
            with self.subTest(expected=expected, facts=facts):
                case = self.request("POST", "/cases", json={"title": "Decision boundary test"})
                self.request("POST", f"/cases/{case['id']}/structured-evidence",
                             json={"facts": facts, "currency": "INR"})
                report = self.request("POST", f"/cases/{case['id']}/analyze")
                self.assertEqual(report["decision"], expected)
                self.assertEqual(report["workflow_errors"], [])
                if "payment_amount" in facts:
                    self.assertTrue(report["contradictions"])
                if "vendor" not in facts:
                    self.assertIn("vendor", report["missing_evidence"])

    def test_source_linked_claim_review_creates_a_new_immutable_decision(self):
        case_id, _, original = self.invoice(self.source())
        self.assertEqual(original["decision"], "MANUAL_REVIEW")
        original_snapshot = original["input_snapshot"]["payload"]["case"]["claims"]
        evidence = self.request("GET", f"/cases/{case_id}/evidence")
        amount = next(claim for claim in evidence["claims"] if claim["field_name"] == "amount")
        corrected = self.request("POST", f"/cases/{case_id}/claims/{amount['claim_id']}/correction", json={
            "value": "1100.00", "note": "The source total is 1100.00, not the extracted 1000.00."})
        self.assertEqual(corrected["value"], "1100.00")
        self.assertEqual(corrected["extracted_value"], "1000.00")
        self.assertIn("source total", corrected["correction_note"])
        self.assertEqual(corrected["verification_status"], "unverified")
        unsupported_confirmation = self.client.post(
            f"/api/v1/cases/{case_id}/claims/{amount['claim_id']}/verification",
            headers=self.headers, json={"status": "verified", "note": ""})
        self.assertEqual(unsupported_confirmation.status_code, 422)
        evidence = self.request("GET", f"/cases/{case_id}/evidence")
        reviewed = [claim for claim in evidence["claims"]
                    if claim["field_name"] in {"amount", "vendor", "invoice_id"}]
        self.assertEqual({claim["field_name"] for claim in reviewed}, {"amount", "vendor", "invoice_id"})
        self.assertEqual(next(claim["value"] for claim in reviewed if claim["field_name"] == "amount"), "1100.00")
        self.assertEqual(next(claim["extracted_value"] for claim in reviewed if claim["field_name"] == "amount"), "1000.00")
        self.assertTrue(all(claim["verification_status"] == "unverified" for claim in reviewed))

        for claim in reviewed:
            result = self.request("POST", f"/cases/{case_id}/claims/{claim['claim_id']}/verification",
                                  json={"status": "verified", "note": "Matched the extracted value to the source document."})
            self.assertEqual(result["verification_status"], "verified")

        # The original report remains the same snapshot; a fresh analysis records the reviewed state.
        saved_original = self.request("GET", f"/decisions/{original['decision_id']}")
        self.assertEqual(saved_original["input_snapshot"]["payload"]["case"]["claims"], original_snapshot)
        self.assertTrue(all(claim["verification_status"] == "unverified" for claim in original_snapshot))
        updated = self.request("POST", f"/cases/{case_id}/analyze")
        self.assertNotEqual(updated["decision_id"], original["decision_id"])
        self.assertGreater(updated["trust_score"], original["trust_score"])
        self.assertTrue(all(claim["verification_status"] == "verified"
                            for claim in updated["input_snapshot"]["payload"]["case"]["claims"]
                            if claim["field_name"] in {"amount", "vendor", "invoice_id"}))
        timeline = self.request("GET", f"/cases/{case_id}/timeline")
        self.assertEqual(sum(event["kind"] == "ledger" and event["label"] == "Claim Verification Recorded"
                             for event in timeline["events"]), len(reviewed))

    def test_reviewer_adds_missing_source_linked_field_before_new_decision(self):
        case = self.request("POST", "/cases", json={"title": "Missing supplier review"})
        content = b"Invoice ID: REVIEW-123\nAmount: INR 1000.00\nSeller (blurred): Delannoy\n"
        upload = self.request("POST", f"/cases/{case['id']}/documents",
                              files={"file": ("invoice.txt", content, "text/plain")})
        document_id = upload["document"]["id"]
        original = self.request("POST", f"/cases/{case['id']}/analyze")
        self.assertIn("vendor", original["missing_evidence"])
        body = {"field_name": "vendor", "value": "Delannoy", "document_id": document_id,
                "page": 1, "note": "Seller line on page 1"}
        bad_page = self.client.post(f"/api/v1/cases/{case['id']}/claims", headers=self.headers,
                                    json={**body, "page": 2})
        self.assertEqual(bad_page.status_code, 404)
        added = self.request("POST", f"/cases/{case['id']}/claims", json=body)
        self.assertEqual(added["verification_status"], "unverified")
        duplicate = self.client.post(f"/api/v1/cases/{case['id']}/claims", headers=self.headers, json=body)
        self.assertEqual(duplicate.status_code, 409)
        evidence = self.request("GET", f"/cases/{case['id']}/evidence")
        cited = next(claim for claim in evidence["claims"] if claim["claim_id"] == added["claim_id"])
        self.assertEqual((cited["evidence_id"], cited["page"]), (document_id, 1))
        self.request("POST", f"/cases/{case['id']}/claims/{added['claim_id']}/verification",
                     json={"status": "verified", "note": "Confirmed seller line against the original page"})
        updated = self.request("POST", f"/cases/{case['id']}/analyze")
        self.assertNotIn("vendor", updated["missing_evidence"])
        self.assertNotEqual(original["decision_id"], updated["decision_id"])
        self.assertIn("vendor", original["missing_evidence"])
        self.assertTrue(self.request("GET", "/ledger/verify")["valid"])

    def test_review_queue_assignment_resolution_and_reopen_are_persisted(self):
        case = self.request("POST", "/cases", json={"title": "Queue lifecycle review"})
        report = self.request("POST", f"/cases/{case['id']}/analyze")
        queue = self.request("GET", "/reviews/queue")
        item = next(entry for entry in queue["items"] if entry["case_id"] == case["id"])
        self.assertEqual(item["decision_id"], report["decision_id"])
        self.assertEqual(item["priority"], "HIGH")
        self.assertTrue(item["risk_reasons"])

        started = self.request("POST", f"/cases/{case['id']}/review", json={
            "status": "IN_REVIEW", "assigned_to": "Queue reviewer",
            "note": "Checking missing policy evidence",
        })
        self.assertEqual(started["review_status"], "IN_REVIEW")
        self.assertEqual(started["assigned_to"], "Queue reviewer")
        refreshed = self.request("GET", "/reviews/queue")
        refreshed_item = next(entry for entry in refreshed["items"] if entry["case_id"] == case["id"])
        self.assertEqual(refreshed_item["review_note"], "Checking missing policy evidence")
        self.assertEqual(refreshed["status_counts"]["IN_REVIEW"], 1)

        resolved = self.request("POST", f"/cases/{case['id']}/review", json={
            "status": "RESOLVED", "assigned_to": "Queue reviewer",
            "note": "Required records were obtained and checked",
        })
        self.assertEqual(resolved["review_status"], "RESOLVED")
        reopened = self.request("POST", f"/cases/{case['id']}/review", json={
            "status": "OPEN", "assigned_to": "Queue reviewer",
            "note": "Reopened after a new discrepancy was reported",
        })
        self.assertEqual(reopened["review_status"], "OPEN")
        timeline = self.request("GET", f"/cases/{case['id']}/timeline")
        self.assertEqual(sum(event["label"] == "Review Queue Updated" for event in timeline["events"]), 3)
        self.assertTrue(self.request("GET", "/ledger/verify")["valid"])

    def test_rejected_claim_blocks_approval_after_reanalysis(self):
        case_id, _, _ = self.invoice(self.source())
        evidence = self.request("GET", f"/cases/{case_id}/evidence")
        amount_claim = next(claim for claim in evidence["claims"] if claim["field_name"] == "amount")
        self.request("POST", f"/cases/{case_id}/claims/{amount_claim['claim_id']}/verification",
                     json={"status": "rejected", "note": "The amount does not match the source document."})
        report = self.request("POST", f"/cases/{case_id}/analyze")
        self.assertEqual(report["decision"], "MANUAL_REVIEW")
        self.assertEqual(report["audit"]["verdict"], "INSUFFICIENT")

    def test_unregistered_issuer_and_duplicate_reference_are_rejected(self):
        issuer = self.source()
        sources = self.request("GET", "/sources")
        reference = next(item["reference"] for item in sources if item["id"] == issuer)
        duplicate = self.client.post("/api/v1/sources", headers=self.headers,
                                     json={"reference": reference.upper(), "display_name": "Duplicate"})
        self.assertEqual(duplicate.status_code, 409)
        case = self.request("POST", "/cases", json={"title": "Invalid issuer"})
        invalid = self.client.post(f"/api/v1/cases/{case['id']}/structured-evidence", headers=self.headers,
                                   json={"facts": {"vendor": "Example"}, "source_id": "does-not-exist"})
        self.assertEqual(invalid.status_code, 422)

    def test_source_references_are_unique_within_each_organization(self):
        organization_headers = {
            org: {"Authorization": f"Bearer {issue_session(f'admin-{org}', 'admin', org)}"}
            for org in ("issuer-org-a", "issuer-org-b")
        }
        for organization_id, headers in organization_headers.items():
            response = self.client.post("/api/v1/sources", headers=headers,
                                        json={"reference": "shared-vendor-ref", "display_name": organization_id})
            self.assertEqual(response.status_code, 200, response.text)
            listed = self.client.get("/api/v1/sources", headers=headers)
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertEqual([item["display_name"] for item in listed.json()], [organization_id])
        duplicate = self.client.post("/api/v1/sources", headers=organization_headers["issuer-org-a"],
                                     json={"reference": "SHARED-VENDOR-REF", "display_name": "Duplicate"})
        self.assertEqual(duplicate.status_code, 409)

    def test_replay_uses_original_evidence_and_confidence_despite_later_changes(self):
        case_id, evidence, original = self.invoice(self.source())
        self.request("POST", f"/cases/{case_id}/structured-evidence", json={
            "facts": {"amount": "9000"}, "currency": "INR", "source_name": "Later evidence"})
        self.request("POST", f"/decisions/{original['decision_id']}/feedback", json={
            "verified_decision": "APPROVE", "verified_by": "Reviewer", "evidence": [evidence]})
        snapshot_claims = original["input_snapshot"]["payload"]["case"]["claims"]
        amount_claim = next(c for c in snapshot_claims if c["field_name"] == "amount")
        invalid = self.client.post(f"/api/v1/decisions/{original['decision_id']}/replay",
                                   headers=self.headers, json={
            "reason": "Invalid values must be rejected",
            "overrides": [{"claim_id": amount_claim["claim_id"],
                           "normalized_value_json": {"value": "not-a-number"}}]})
        self.assertEqual(invalid.status_code, 422, invalid.text)
        replay = self.request("POST", f"/decisions/{original['decision_id']}/replay", json={
            "reason": "Unchanged original input must reproduce its result",
            "overrides": [{"claim_id": amount_claim["claim_id"], "normalized_value_json": {"value": "1000.00"}}]})
        self.assertEqual(replay["trust_score"], original["trust_score"])
        self.assertEqual(replay["decision"], original["decision"])
        self.assertEqual(replay["claim_count"], original["claim_count"])
        self.assertEqual(replay["documents"], original["documents"])
        self.assertEqual(replay["input_snapshot"]["payload"]["case"]["claims"], snapshot_claims)
        persisted_replay = self.request("GET", f"/decisions/{replay['decision_id']}")
        self.assertEqual(persisted_replay["claim_count"], original["claim_count"])
        self.assertEqual(persisted_replay["documents"], original["documents"])
        self.assertEqual(self.request("GET", f"/decisions/{original['decision_id']}")["input_snapshot"],
                         original["input_snapshot"])
        queue = self.request("GET", "/reviews/queue")
        queue_item = next(entry for entry in queue["items"] if entry["case_id"] == case_id)
        self.assertEqual(queue_item["decision_id"], original["decision_id"])
        replay_feedback = self.client.post(
            f"/api/v1/decisions/{replay['decision_id']}/feedback", headers=self.headers,
            json={"verified_decision": "APPROVE", "verified_by": "Reviewer", "evidence": [evidence]})
        self.assertEqual(replay_feedback.status_code, 409, replay_feedback.text)
        replay_attribution = self.client.post(
            f"/api/v1/decisions/{replay['decision_id']}/attribution", headers=self.headers,
            json={"category": "SOURCE", "contributors": [evidence], "confidence": 0.95,
                  "rationale": "Simulation must not train source reliability", "evidence": [evidence]})
        self.assertEqual(replay_attribution.status_code, 409, replay_attribution.text)

    def test_replay_is_excluded_from_dashboard_and_repeated_feedback_does_not_reward_same_evidence(self):
        case_id, evidence, original = self.invoice(self.source())
        before = self.request("GET", "/dashboard/metrics")["total_decisions"]
        amount = next(claim for claim in original["input_snapshot"]["payload"]["case"]["claims"]
                      if claim["field_name"] == "amount")
        self.request("POST", f"/decisions/{original['decision_id']}/replay", json={
            "reason": "Check simulation isolation",
            "overrides": [{"claim_id": amount["claim_id"], "normalized_value_json": {"value": "1000.00"}}]})
        self.assertEqual(self.request("GET", "/dashboard/metrics")["total_decisions"], before)
        first = self.request("POST", f"/decisions/{original['decision_id']}/feedback", json={
            "verified_decision": original["decision"], "evidence": [evidence]})
        self.assertTrue(first["reliability_updated"])
        second_decision = self.request("POST", f"/cases/{case_id}/analyze")
        second = self.request("POST", f"/decisions/{second_decision['decision_id']}/feedback", json={
            "verified_decision": second_decision["decision"], "evidence": [evidence]})
        self.assertFalse(second["reliability_updated"])

    def test_ledger_failure_rolls_back_feedback_and_reliability_update(self):
        issuer = self.source()
        _, evidence, original = self.invoice(issuer)
        with patch("app.main.ledger_add", side_effect=RuntimeError("simulated ledger failure")):
            failed = self.client.post(f"/api/v1/decisions/{original['decision_id']}/feedback",
                                      headers=self.headers, json={"verified_decision": "APPROVE",
                                      "verified_by": "Reviewer", "evidence": [evidence]})
        self.assertEqual(failed.status_code, 500)
        self.assertIsNone(self.request("GET", f"/decisions/{original['decision_id']}/feedback"))
        _, _, later = self.invoice(issuer)
        self.assertEqual(later["trust_score"], original["trust_score"])
        self.assertTrue(self.request("GET", "/ledger/verify")["valid"])
