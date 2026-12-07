import unittest

from app.graph_projection import build_case_graph


class CaseGraphProjectionTests(unittest.TestCase):
    def test_graph_connects_decision_audit_feedback_attribution_and_replay(self):
        case = {
            "id": "case-1", "title": "Invoice review",
            "documents": [{"id": "doc-1", "filename": "invoice.txt", "sha256": "abc",
                           "extraction_status": "complete"}],
            "claims": [
                {"claim_id": "claim-1", "evidence_id": "doc-1", "field_name": "amount",
                 "value": "12.50", "currency": "INR", "document_id": "doc-1",
                 "page": 1, "text_span": "Amount: INR 12.50", "extraction_confidence": 0.9},
                {"claim_id": "claim-2", "evidence_id": "source-1", "field_name": "vendor",
                 "value": "Acme", "currency": None, "document_id": None,
                 "text_span": "Bank payment record", "extraction_confidence": 1.0},
            ],
        }
        decisions = [
            {"id": "decision-1", "decision": "MANUAL_REVIEW", "trust_score": 70,
             "report_json": {"proposed_decision": "MANUAL_REVIEW", "evidence_used": ["doc-1", "source-1"],
                             "reasons": ["Need review"],
                             "contradictions": [{"type": "NUMERIC", "severity": "high", "status": "open",
                                                 "claim_a_id": "claim-1", "claim_b_id": "claim-2",
                                                 "rationale": "Invoice and payment totals differ."}],
                             "policy_checks": [{"policy": "core", "status": "PENDING", "action": "MANUAL_REVIEW",
                                                "explanation": "Missing fields", "evidence_ids": ["doc-1"]}]}},
            {"id": "decision-2", "decision": "APPROVE", "trust_score": 91,
             "report_json": {"proposed_decision": "APPROVE", "evidence_used": ["doc-1"],
                             "reasons": [], "policy_checks": []}},
        ]
        graph = build_case_graph(
            case,
            chunks=[{"id": "chunk-1", "document_id": "doc-1", "page_number": 1, "text": "Amount: INR 12.50"}],
            entities=[{"id": "entity-1", "entity_type": "VENDOR", "canonical_name": "Acme"}],
            relations=[{"source": "claim-1", "target": "chunk-1", "type": "DERIVED_FROM",
                        "evidence_id": "doc-1", "confidence": 0.9}],
            policy_rules=[{"key": "core"}], decisions=decisions,
            audits=[{"id": "audit-1", "decision_id": "decision-1", "verdict": "INSUFFICIENT",
                     "findings": ["Need review"], "cited_evidence_ids": ["doc-1"],
                     "auditor_version": "auditor-v1"}],
            outcomes=[{"id": "outcome-1", "decision_id": "decision-1", "verified_decision": "APPROVE",
                       "verified_by": "Reviewer", "verification_note": "Invoice confirmed",
                       "evidence": ["source-1"], "received_at": "2026-12-01T00:00:00+00:00"}],
            attributions=[{"id": "attribution-1", "decision_id": "decision-1", "category": "SOURCE",
                           "contributors": {"items": ["source-1"], "evidence": ["source-1"]},
                           "confidence": 0.9, "rationale": "Payment record was stale"}],
            replays=[{"id": "replay-1", "original_decision_id": "decision-1", "result_decision_id": "decision-2",
                      "overrides": [{"claim_id": "claim-1", "original_value": "12.50"}],
                      "change_detected": True, "created_at": "2026-12-01T00:00:00+00:00"}],
        )

        node_ids = {node["id"] for node in graph["nodes"]}
        self.assertEqual(next(node["label"] for node in graph["nodes"] if node["id"] == "decision-2"),
                         "APPROVE · 91 / 100")
        edges = {(edge["source"], edge["target"], edge["type"]) for edge in graph["edges"]}
        self.assertEqual(len(node_ids), len(graph["nodes"]))
        self.assertTrue(all(edge["source"] in node_ids and edge["target"] in node_ids for edge in graph["edges"]))
        self.assertTrue({"Decision", "PolicyCheck", "Audit", "Outcome", "Attribution", "Replay", "EvidenceSource"}
                        <= {node["type"] for node in graph["nodes"]})
        self.assertIn("Contradiction", {node["type"] for node in graph["nodes"]})
        self.assertIn(("case-1", "decision-1", "HAS_DECISION"), edges)
        self.assertIn(("decision-1", "audit-audit-1", "HAS_AUDIT"), edges)
        self.assertIn(("decision-1", "outcome-outcome-1", "VERIFIED_BY"), edges)
        self.assertIn(("attribution-attribution-1", "source-source-1", "ATTRIBUTES_TO"), edges)
        self.assertIn(("decision-1", "replay-replay-1", "HAS_REPLAY"), edges)
        self.assertIn(("replay-replay-1", "decision-2", "PRODUCED"), edges)
        self.assertIn(("replay-replay-1", "claim-1", "OVERRIDES"), edges)
        self.assertIn(("claim-1", "claim-2", "CONTRADICTS"), edges)


if __name__ == "__main__":
    unittest.main()
