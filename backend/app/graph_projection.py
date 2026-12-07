"""Build a case-scoped graph from persisted evidence and decision records."""
from __future__ import annotations

from typing import Any


def build_case_graph(case: dict[str, Any], chunks: list[dict[str, Any]],
                    entities: list[dict[str, Any]], relations: list[dict[str, Any]],
                    policy_rules: list[dict[str, Any]], decisions: list[dict[str, Any]],
                    audits: list[dict[str, Any]], outcomes: list[dict[str, Any]],
                    attributions: list[dict[str, Any]], replays: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_ids: set[str] = set()
    edge_keys: set[tuple[str, str, str]] = set()
    documents = {item["id"]: item for item in case["documents"]}
    claims = {item["claim_id"]: item for item in case["claims"]}
    source_nodes: dict[str, str] = {}

    def add_node(node_id: str, node_type: str, label: str, **metadata: Any) -> None:
        if node_id in node_ids:
            return
        nodes.append({"id": node_id, "type": node_type, "label": label, **metadata})
        node_ids.add(node_id)

    def add_edge(source: str, target: str | None, relation: str, **metadata: Any) -> None:
        if target is None or source not in node_ids or target not in node_ids:
            return
        key = (source, target, relation)
        if key not in edge_keys:
            edges.append({"source": source, "target": target, "type": relation, **metadata})
            edge_keys.add(key)

    add_node(case["id"], "Case", case["title"])
    for document in case["documents"]:
        add_node(document["id"], "Document", document["filename"],
                 sha256=document.get("sha256"), extraction_status=document.get("extraction_status"))
        source_nodes[document["id"]] = document["id"]
        add_edge(case["id"], document["id"], "HAS_EVIDENCE")

    for claim in case["claims"]:
        evidence_id = claim.get("evidence_id")
        if evidence_id and evidence_id not in documents and evidence_id not in source_nodes:
            source_id = f"source-{evidence_id}"
            add_node(source_id, "EvidenceSource", claim.get("text_span") or "Structured evidence",
                     text=claim.get("text_span"), evidence_id=evidence_id)
            source_nodes[evidence_id] = source_id
            add_edge(case["id"], source_id, "HAS_EVIDENCE")
        elif evidence_id:
            source_nodes[evidence_id] = evidence_id

        add_node(claim["claim_id"], "Claim", f"{claim['field_name']}: {claim['value']}",
                 page=claim.get("page"), text=claim.get("text_span"),
                 currency=claim.get("currency"), extraction_confidence=claim.get("extraction_confidence"),
                 status=claim.get("verification_status", "unverified"))
        source_id = source_nodes.get(evidence_id)
        registered = claim.get("source_id", "")
        if registered.startswith("source:"):
            add_node(registered, "RegisteredSource", "Registered issuer", source_key=registered)
            add_edge(source_id, registered, "ISSUED_BY")
        add_edge(claim["claim_id"], source_id, "DERIVED_FROM",
                 evidence_id=evidence_id, confidence=claim.get("extraction_confidence"))

    for chunk in chunks:
        add_node(chunk["id"], "Chunk", f"Page {chunk['page_number']}: {chunk['text'][:80]}",
                 page=chunk["page_number"], text=chunk["text"])
        add_edge(chunk["id"], chunk["document_id"], "DERIVED_FROM")
    for relation in relations:
        add_edge(relation["source"], relation["target"], relation["type"],
                 evidence_id=relation.get("evidence_id"), confidence=relation.get("confidence"))

    policy_ids: dict[str, str] = {}
    for rule in policy_rules:
        policy_id = f"policy-{rule['key']}"
        policy_ids[rule["key"]] = policy_id
        add_node(policy_id, "Policy", rule["key"])
        add_edge(case["id"], policy_id, "EVALUATED_BY")

    for entity in entities:
        add_node(entity["id"], "Entity", f"{entity['entity_type']}: {entity['canonical_name']}")
        for claim in case["claims"]:
            is_entity_claim = (
                entity["entity_type"] == "VENDOR" and claim["field_name"] == "vendor"
                or entity["entity_type"] == "INVOICE" and claim["field_name"] == "invoice_id"
            )
            if is_entity_claim and claim["value"] == entity["canonical_name"]:
                add_edge(claim["claim_id"], entity["id"], "ABOUT")

    decisions_by_id: dict[str, dict[str, Any]] = {}
    for item in decisions:
        report = item.get("report_json", {})
        decision_id = item["id"]
        decisions_by_id[decision_id] = item
        add_node(decision_id, "Decision", f"{item['decision']} · {item.get('trust_score', 0):g} / 100",
                 decision=item["decision"], trust_score=item.get("trust_score"),
                 status=item["decision"],
                 proposed_decision=report.get("proposed_decision"),
                 reasons=report.get("reasons", []))
        add_edge(case["id"], decision_id, "HAS_DECISION")
        for evidence_id in report.get("evidence_used", []):
            add_edge(decision_id, source_nodes.get(evidence_id), "CITES")
        for check in report.get("policy_checks", []):
            check_id = f"check-{decision_id}-{check['policy']}"
            add_node(check_id, "PolicyCheck", f"{check['policy']}: {check['status']}",
                     status=check["status"], action=check.get("action"), explanation=check.get("explanation"))
            add_edge(decision_id, check_id, "HAS_CHECK")
            add_edge(check_id, policy_ids.get(check["policy"]), "CHECKS")
            for evidence_id in check.get("evidence_ids", []):
                add_edge(check_id, source_nodes.get(evidence_id), "USES_EVIDENCE")
        for index, finding in enumerate(report.get("contradictions", [])):
            finding_id = f"contradiction-{decision_id}-{index}"
            add_node(finding_id, "Contradiction",
                     f"{finding.get('type', 'CONFLICT')} · {finding.get('severity', 'review')}",
                     status=finding.get("status", "open"), rationale=finding.get("rationale"),
                     score=finding.get("score"), related_case_id=finding.get("related_case_id"))
            add_edge(decision_id, finding_id, "HAS_FINDING")
            first_claim = finding.get("claim_a_id")
            second_claim = finding.get("claim_b_id")
            add_edge(finding_id, first_claim, "INVOLVES")
            add_edge(finding_id, second_claim, "INVOLVES")
            if second_claim:
                add_edge(first_claim, second_claim, "CONTRADICTS", severity=finding.get("severity", "medium"))

    for audit in audits:
        audit_id = f"audit-{audit['id']}"
        add_node(audit_id, "Audit", f"Audit: {audit['verdict']}",
                 findings=audit.get("findings", []), auditor_version=audit.get("auditor_version"))
        add_edge(audit["decision_id"], audit_id, "HAS_AUDIT")
        for evidence_id in audit.get("cited_evidence_ids", []):
            add_edge(audit_id, source_nodes.get(evidence_id), "CITES")

    for outcome in outcomes:
        outcome_id = f"outcome-{outcome['id']}"
        add_node(outcome_id, "Outcome", f"Verified: {outcome['verified_decision']}",
                 status="VERIFIED",
                 verified_by=outcome.get("verified_by"), note=outcome.get("verification_note"),
                 received_at=outcome.get("received_at"))
        add_edge(outcome["decision_id"], outcome_id, "VERIFIED_BY")
        for evidence_id in outcome.get("evidence", []):
            add_edge(outcome_id, source_nodes.get(evidence_id), "SUPPORTED_BY")

    for attribution in attributions:
        attribution_id = f"attribution-{attribution['id']}"
        add_node(attribution_id, "Attribution",
                 f"{attribution['category']} · {round(attribution['confidence'] * 100)}%",
                 rationale=attribution.get("rationale"))
        add_edge(attribution["decision_id"], attribution_id, "HAS_ATTRIBUTION")
        contributors = attribution.get("contributors", {})
        evidence_ids = set(contributors.get("items", [])) | set(contributors.get("evidence", []))
        for evidence_id in evidence_ids:
            add_edge(attribution_id, source_nodes.get(evidence_id), "ATTRIBUTES_TO")

    for replay in replays:
        replay_id = f"replay-{replay['id']}"
        result_id = replay.get("result_decision_id")
        report = decisions_by_id.get(result_id, {}).get("report_json", {})
        changed = replay.get("change_detected", False)
        add_node(replay_id, "Replay", "Replay: decision changed" if changed else "Replay: no change",
                 overrides=replay.get("overrides", []), created_at=replay.get("created_at"))
        add_edge(replay["original_decision_id"], replay_id, "HAS_REPLAY")
        add_edge(replay_id, result_id, "PRODUCED")
        for override in replay.get("overrides", []):
            add_edge(replay_id, override.get("claim_id"), "OVERRIDES")
        for evidence_id in report.get("evidence_used", []):
            add_edge(result_id, source_nodes.get(evidence_id), "CITES")

    return {"nodes": nodes, "edges": edges}
