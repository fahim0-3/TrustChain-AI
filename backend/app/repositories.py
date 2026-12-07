import json
import uuid
from sqlalchemy import select, func, text
from sqlalchemy.orm import Session
from .models import Case, Claim, Decision, Document, DocumentChunk, Entity, EvidenceRelation, LedgerEvent, Contradiction, Policy, PolicyEvaluation, Audit, SourceReliability, Outcome, Attribution, Replay
from .models import EvidenceSource, EvidenceSourceBinding


def evidence_source_keys(db: Session, evidence_ids) -> dict[str, str]:
    ids = set(evidence_ids)
    if not ids:
        return {}
    rows = db.scalars(select(EvidenceSourceBinding).where(EvidenceSourceBinding.evidence_id.in_(ids))).all()
    bindings = {row.evidence_id: f"source:{row.source_id}" for row in rows}
    return {evidence_id: bindings.get(evidence_id, evidence_id) for evidence_id in ids}


def bind_evidence_source(db: Session, evidence_id: str, source_id: str | None,
                         organization_id: str = "demo") -> None:
    if source_id:
        if db.scalar(select(EvidenceSource).where(EvidenceSource.id == source_id,
                                                   EvidenceSource.organization_id == organization_id)) is None:
            raise LookupError("Registered source not found")
        db.add(EvidenceSourceBinding(evidence_id=evidence_id, source_id=source_id))
        db.flush()


def list_sources(db: Session, organization_id: str = "demo") -> list[dict]:
    rows = db.scalars(select(EvidenceSource).where(EvidenceSource.organization_id == organization_id)
                      .order_by(EvidenceSource.display_name)).all()
    return [{"id": row.id, "reference": row.reference, "display_name": row.display_name}
            for row in rows]


def source_reliability_detail(db: Session, source_id: str, organization_id: str = "demo") -> dict | None:
    source = db.scalar(select(EvidenceSource).where(EvidenceSource.id == source_id,
                                                     EvidenceSource.organization_id == organization_id))
    if source is None:
        return None
    row = db.scalar(select(SourceReliability).where(SourceReliability.source_key == f"source:{source_id}"))
    alpha, beta = (row.alpha, row.beta) if row else (9.0, 1.0)
    updates = []
    ledger_rows = db.scalars(select(LedgerEvent).where(
        LedgerEvent.organization_id == organization_id,
        LedgerEvent.event_type.in_(["OUTCOME_VERIFIED", "ERROR_ATTRIBUTED"])
    ).order_by(LedgerEvent.sequence_no.desc()).limit(200)).all()
    for event in ledger_rows:
        payload = json.loads(event.payload_canonical_json)
        # Version 2 binds metadata around the original business payload.
        if isinstance(payload, dict) and payload.get("_ledger_hash_version") == 2:
            payload = payload.get("payload")
        if not isinstance(payload, dict):
            continue
        if event.event_type == "OUTCOME_VERIFIED" and payload.get("reliability_updated"):
            evidence_ids = payload.get("reliability_sources", payload.get("evidence", []))
            direction = "increase" if payload.get("matches_prediction") else None
            reason = "Verified outcome matched the recorded decision"
        elif event.event_type == "ERROR_ATTRIBUTED" and payload.get("reliability_updated"):
            evidence_ids = payload.get("reliability_sources", [])
            direction = "decrease"
            reason = "Verified source failure attribution"
        else:
            continue
        if direction and f"source:{source_id}" in set(evidence_source_keys(db, evidence_ids).values()):
            updates.append({"event_type": event.event_type, "occurred_at": event.created_at.isoformat(),
                            "decision_id": payload.get("decision_id"), "direction": direction,
                            "reason": reason})
            if len(updates) == 10:
                break
    return {"source_id": source.id, "reference": source.reference,
            "display_name": source.display_name,
            "reliability": round(alpha / (alpha + beta), 4) if alpha + beta else None,
            "observed_successes": max(0, int(alpha - 9.0)),
            "observed_failures": max(0, int(beta - 1.0)),
            "observed_outcomes": max(0, int(alpha - 9.0)) + max(0, int(beta - 1.0)),
            "prior": {"alpha": 9, "beta": 1},
            "last_update_reason": row.last_update_reason if row else "No verified outcomes yet; showing the initial prior.",
            "updated_at": row.updated_at.isoformat() if row else None,
            "history": updates}


def source_reliability(db: Session, source_ids: set[str]) -> dict[str, float]:
    if not source_ids:
        return {}
    keys = evidence_source_keys(db, source_ids)
    # Keep old evidence-level history conservative when a registered identity is present.
    rows = db.scalars(select(SourceReliability).where(SourceReliability.source_key.in_(set(keys.values()) | source_ids))).all()
    values = {row.source_key: row.alpha / (row.alpha + row.beta) for row in rows if row.alpha + row.beta > 0}
    return {eid: min(values[key] for key in {eid, source_key} if key in values)
            for eid, source_key in keys.items() if eid in values or source_key in values}


def save_audit(db: Session, decision_id: str, audit: dict) -> None:
    db.add(Audit(id=str(uuid.uuid4()), decision_id=decision_id, verdict=audit["verdict"],
                 findings_json=audit["findings"], cited_evidence_ids_json=audit["cited_evidence_ids"],
                 auditor_version=audit["auditor_version"]))
    db.flush()


def load_outcome(db: Session, decision_id: str) -> dict | None:
    row = db.scalar(select(Outcome).where(Outcome.decision_id == decision_id))
    if row is None:
        return None
    decision = db.get(Decision, decision_id)
    return {"id": row.id, "decision_id": row.decision_id,
            "verified_decision": row.verified_decision, "verified_by": row.verified_by,
            "verification_note": row.verification_note, "evidence": row.evidence_json,
            "matches_prediction": bool(decision and row.verified_decision == decision.decision),
            "received_at": row.received_at.isoformat()}


def save_outcome(db: Session, data: dict) -> None:
    db.add(Outcome(id=data["id"], decision_id=data["decision_id"],
                   verified_decision=data["verified_decision"], verified_by=data["verified_by"],
                   verification_note=data["verification_note"], evidence_json=data["evidence"]))
    db.flush()


def save_attribution(db: Session, decision_id: str, data: dict) -> str:
    attribution_id = str(uuid.uuid4())
    db.add(Attribution(id=attribution_id, decision_id=decision_id, category=data["category"],
                       contributors_json={"items": data["contributors"], "evidence": data["evidence"]},
                       confidence=data["confidence"], rationale=data["rationale"]))
    db.flush()
    return attribution_id


def load_attribution(db: Session, decision_id: str) -> list[dict]:
    rows = db.scalars(select(Attribution).where(Attribution.decision_id == decision_id).order_by(Attribution.id)).all()
    return [{"id": row.id, "category": row.category, "contributors": row.contributors_json,
             "confidence": row.confidence, "rationale": row.rationale} for row in rows]


def source_failure_contributors(db: Session, case_id: str) -> set[str]:
    rows = db.scalars(select(Attribution).join(Decision, Decision.id == Attribution.decision_id).where(
        Decision.case_id == case_id,
        Attribution.category == "SOURCE",
        Attribution.confidence >= 0.8,
    )).all()
    return {source for row in rows for source in row.contributors_json.get("items", [])}


def new_source_failures(source_keys: list[str], already_attributed: set[str]) -> list[str]:
    """Return each not-yet-penalized source once, preserving caller order."""
    return list(dict.fromkeys(source for source in source_keys if source not in already_attributed))


def update_source_reliability(db: Session, source_keys: list[str], is_failure: bool, reason: str) -> None:
    keys = evidence_source_keys(db, source_keys)
    for source_key in sorted(set(keys.values())):
        if db.get_bind().dialect.name == "postgresql":
            # Includes the first update, when there is no row to lock yet.
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": source_key})
        row = db.scalar(select(SourceReliability).where(SourceReliability.source_key == source_key))
        if row is None:
            row = SourceReliability(id=str(uuid.uuid4()), source_key=source_key, alpha=9.0, beta=1.0)
            db.add(row)
        if is_failure:
            row.beta += 1
        else:
            row.alpha += 1
        row.last_update_reason = reason
    db.flush()


def save_replay(db: Session, original_id: str, overrides: list[dict], result_id: str,
                changed: bool, replay_id: str | None = None) -> str:
    replay_id = replay_id or str(uuid.uuid4())
    db.add(Replay(id=replay_id, original_decision_id=original_id,
                  overrides_json=overrides, result_decision_id=result_id,
                  change_detected=changed))
    db.flush()
    return replay_id


def load_replays(db: Session, original_id: str) -> list[dict]:
    rows = db.scalars(select(Replay).where(Replay.original_decision_id == original_id).order_by(Replay.created_at)).all()
    return [{"id": row.id, "original_decision_id": row.original_decision_id,
             "overrides": row.overrides_json, "result_decision_id": row.result_decision_id,
             "change_detected": row.change_detected, "created_at": row.created_at.isoformat()} for row in rows]

def save_policy_checks(db: Session, case_id: str, bundle, checks: list[dict]) -> None:
    policy = db.scalar(select(Policy).where(Policy.policy_key == bundle.policy_key, Policy.version == bundle.version, Policy.content_hash == bundle.content_hash))
    if policy is None:
        policy = Policy(id=str(uuid.uuid4()), policy_key=bundle.policy_key, version=bundle.version, name=bundle.policy_key, definition_json=bundle.model_dump(mode="json", exclude={"content_hash"}), content_hash=bundle.content_hash, status="active")
        db.add(policy)
        db.flush()
    for old in db.scalars(select(PolicyEvaluation).where(PolicyEvaluation.case_id == case_id)).all():
        db.delete(old)
    db.flush()
    for check in checks:
        db.add(PolicyEvaluation(id=str(uuid.uuid4()), case_id=case_id, policy_id=policy.id, status=check["status"], inputs_json={"rule": check["policy"], "values": check["inputs"], "action": check["action"]}, required_evidence_json=check["missing_evidence"] + check["invalid_evidence"], evidence_ids_json=check["evidence_ids"], explanation=check["explanation"]))
    db.flush()

def prior_invoice_keys(db: Session, case_id: str, owner_user_id: str | None = None) -> list[dict]:
    organization_id = db.scalar(select(Case.organization_id).where(Case.id == case_id))
    conditions = [Claim.case_id != case_id, Case.organization_id == organization_id,
                  Claim.field_name.in_(["invoice_id", "vendor", "amount", "date"])]
    if owner_user_id is not None:
        conditions.append(Case.created_by == owner_user_id)
    rows = db.scalars(select(Claim).join(Case, Case.id == Claim.case_id).where(*conditions)).all()
    grouped: dict[str, dict] = {}
    for row in rows:
        grouped.setdefault(row.case_id, {"case_id": row.case_id})[row.field_name] = row.normalized_value_json.get("value")
    return [item for item in grouped.values() if item.get("invoice_id") and item.get("vendor")]

def replace_contradictions(db: Session, case_id: str, findings: list[dict]) -> None:
    for old in db.scalars(select(Contradiction).where(Contradiction.case_id == case_id)).all():
        db.delete(old)
    db.flush()
    for item in findings:
        if not item.get("claim_a_id"):
            continue
        db.add(Contradiction(id=str(uuid.uuid4()), case_id=case_id, claim_a_id=item["claim_a_id"], claim_b_id=item.get("claim_b_id"), type=item["type"], severity=item["severity"], score=item["score"], rationale=item["rationale"], status=item["status"]))
    db.flush()

def sync_evidence_relations(db: Session, case_id: str):
    """Persist source-backed relations after ingestion; safe to call repeatedly."""
    documents = db.scalars(select(Document).where(Document.case_id == case_id)).all()
    chunks = db.scalars(select(DocumentChunk).join(Document).where(Document.case_id == case_id)).all()
    claims = db.scalars(select(Claim).where(Claim.case_id == case_id)).all()
    entities = db.scalars(select(Entity).where(Entity.case_id == case_id)).all()
    existing = {(r.source_id, r.target_id, r.relation_type) for r in db.scalars(select(EvidenceRelation).where(EvidenceRelation.case_id == case_id)).all()}
    def add(source: str, target: str, kind: str, evidence: str, confidence: float = 1.0):
        if (source, target, kind) not in existing:
            db.add(EvidenceRelation(id=str(uuid.uuid4()), case_id=case_id, source_id=source, target_id=target, relation_type=kind, evidence_id=evidence, confidence=confidence))
            existing.add((source, target, kind))
    for document in documents:
        add(case_id, document.id, "HAS_EVIDENCE", document.id)
    for chunk in chunks:
        add(chunk.id, chunk.document_id, "DERIVED_FROM", chunk.document_id, chunk.extraction_confidence)
    for claim in claims:
        locator = claim.source_locator_json
        source = next((chunk.id for chunk in chunks if chunk.document_id == claim.document_id and chunk.page_number == locator.get("page") and locator.get("char_start") is not None and chunk.char_start <= locator["char_start"] and chunk.char_end >= locator.get("char_end", locator["char_start"])), claim.document_id or case_id)
        add(claim.id, source, "DERIVED_FROM", locator.get("evidence_id", claim.id), claim.extraction_confidence)
        for entity in entities:
            field = "vendor" if entity.entity_type == "VENDOR" else "invoice_id" if entity.entity_type == "INVOICE" else None
            if claim.field_name == field and claim.normalized_value_json.get("value") == entity.canonical_name:
                add(claim.id, entity.id, "ABOUT", locator.get("evidence_id", claim.id), claim.extraction_confidence)
    db.flush()

def load_relations(db: Session, case_id: str) -> list[dict]:
    return [{"source": r.source_id, "target": r.target_id, "type": r.relation_type, "evidence_id": r.evidence_id, "confidence": r.confidence} for r in db.scalars(select(EvidenceRelation).where(EvidenceRelation.case_id == case_id)).all()]

def related_case_ids(db: Session, case_id: str, owner_user_id: str | None = None) -> list[str]:
    organization_id = db.scalar(select(Case.organization_id).where(Case.id == case_id))
    keys = {(entity.entity_type, entity.canonical_name) for entity in db.scalars(select(Entity).where(Entity.case_id == case_id)).all()}
    if not keys:
        return []
    conditions = [Entity.case_id != case_id, Case.organization_id == organization_id]
    if owner_user_id is not None:
        conditions.append(Case.created_by == owner_user_id)
    rows = db.scalars(select(Entity).join(Case, Case.id == Entity.case_id).where(*conditions)).all()
    return sorted({entity.case_id for entity in rows if (entity.entity_type, entity.canonical_name) in keys})

def save_chunks(db: Session, document_id: str, chunks: list[dict], embeddings: list[list[float]] | None = None):
    for index, chunk in enumerate(chunks):
        row = DocumentChunk(id=str(uuid.uuid4()), document_id=document_id, embedding=embeddings[index] if embeddings else None, **chunk)
        db.add(row)
        db.flush()
        db.execute(text("UPDATE document_chunks SET lexical_tsv = to_tsvector('english', text) WHERE id = :id"), {"id": row.id})
    db.flush()

def load_chunks(db: Session, case_id: str) -> list[dict]:
    rows = db.scalars(select(DocumentChunk).join(Document, DocumentChunk.document_id == Document.id).where(Document.case_id == case_id).order_by(DocumentChunk.document_id, DocumentChunk.page_number, DocumentChunk.char_start)).all()
    return [{"id": c.id, "document_id": c.document_id, "page_number": c.page_number, "char_start": c.char_start, "char_end": c.char_end, "text": c.text, "extraction_confidence": c.extraction_confidence} for c in rows]

def lexical_retrieve(db: Session, case_id: str, query: str, limit: int = 8) -> list[dict]:
    # Literal fragments also find references and amounts that full-text search treats as whole tokens.
    statement = text("""SELECT c.id, c.document_id, c.page_number, c.char_start, c.char_end, c.text,
        ts_rank_cd(c.lexical_tsv, plainto_tsquery('english', :query)) AS score
        FROM document_chunks c JOIN documents d ON d.id = c.document_id
        WHERE d.case_id = :case_id AND (
            c.lexical_tsv @@ plainto_tsquery('english', :query)
            OR strpos(lower(c.text), lower(:query)) > 0)
        ORDER BY score DESC, c.id LIMIT :limit""")
    rows = db.execute(statement, {"case_id": case_id, "query": query, "limit": limit}).mappings().all()
    return [dict(row) for row in rows]

def semantic_retrieve(db: Session, case_id: str, embedding: list[float], limit: int = 8) -> list[dict]:
    distance = DocumentChunk.embedding.cosine_distance(embedding)
    rows = db.execute(select(DocumentChunk, distance.label("distance")).join(Document, DocumentChunk.document_id == Document.id).where(Document.case_id == case_id, DocumentChunk.embedding.is_not(None)).order_by(distance).limit(limit)).all()
    return [{"id": row.id, "document_id": row.document_id, "page_number": row.page_number, "char_start": row.char_start, "char_end": row.char_end, "text": row.text, "score": 1 - float(distance_value)} for row, distance_value in rows]

def save_case(db: Session, data: dict) -> Case:
    row = Case(id=data["id"], title=data["title"], claim_type=data["claim_type"],
               organization_id=data.get("organization_id", "demo"), created_by=data.get("created_by"))
    db.add(row); db.flush(); return row

def case_exists(db: Session, case_id: str) -> bool:
    return db.get(Case, case_id) is not None

def save_document(db: Session, case_id: str, data: dict):
    db.add(Document(id=data["id"], case_id=case_id, filename=data["filename"], mime_type=data["mime_type"], storage_key=data["storage_key"], sha256=data["sha256"], page_count=data.get("page_count"), extraction_status=data["extraction_status"], metadata_json={"size":data["size"]})); db.flush()


def duplicate_documents(db: Session, hashes: list[str], organization_id: str,
                        owner_user_id: str | None = None) -> list[dict]:
    conditions = [Document.sha256.in_(hashes), Case.organization_id == organization_id]
    if owner_user_id is not None:
        conditions.append(Case.created_by == owner_user_id)
    rows = db.execute(select(Document, Case.title).join(Case, Document.case_id == Case.id)
                      .where(*conditions).order_by(Document.created_at.desc(), Document.id).limit(50)).all()
    return [{"sha256": document.sha256, "document_id": document.id, "filename": document.filename,
             "case_id": document.case_id, "case_title": title} for document, title in rows]

def save_claims(db: Session, case_id: str, claims: list[dict]):
    entity_types = {"vendor": "VENDOR", "invoice_id": "INVOICE"}
    for c in claims:
        db.add(Claim(id=str(uuid.uuid4()), case_id=case_id, document_id=c.get("document_id"), field_name=c["field_name"], normalized_value_json={"value":c["value"]}, raw_text=str(c.get("text_span", "")), source_locator_json={"page":c.get("page"), "char_start":c.get("char_start"), "char_end":c.get("char_end"), "evidence_id":c["evidence_id"], "currency":c.get("currency")}, extraction_confidence=c["extraction_confidence"], verification_status="unverified"))
        if c["field_name"] in entity_types and isinstance(c["value"], str):
            existing = db.scalar(select(Entity).where(Entity.case_id == case_id, Entity.entity_type == entity_types[c["field_name"]], Entity.canonical_name == c["value"]))
            if existing is None:
                db.add(Entity(id=str(uuid.uuid4()), case_id=case_id, entity_type=entity_types[c["field_name"]], canonical_name=c["value"], external_id=c["value"] if c["field_name"] == "invoice_id" else None, metadata_json={}))
                db.flush()
    db.flush()

def load_entities(db: Session, case_id: str) -> list[dict]:
    return [{"id": e.id, "entity_type": e.entity_type, "canonical_name": e.canonical_name, "external_id": e.external_id} for e in db.scalars(select(Entity).where(Entity.case_id == case_id)).all()]

def load_case(db: Session, case_id: str) -> dict | None:
    row = db.get(Case, case_id)
    if row is None: return None
    docs = db.scalars(select(Document).where(Document.case_id == case_id)).all()
    claims = db.scalars(select(Claim).where(Claim.case_id == case_id)).all()
    keys = evidence_source_keys(db, [c.source_locator_json.get("evidence_id", c.id) for c in claims])
    return {
        "id": row.id, "title": row.title, "claim_type": row.claim_type,
        "created_at": row.created_at.isoformat(),
        "review_status": row.review_status, "assigned_to": row.assigned_to,
        "review_note": row.review_note, "review_updated_at": row.review_updated_at.isoformat(),
        "documents": [{"id": d.id, "filename": d.filename, "mime_type": d.mime_type,
                       "page_count": d.page_count,
                       "sha256": d.sha256, "size": d.metadata_json.get("size", 0),
                       "extraction_status": d.extraction_status} for d in docs],
        "claims": [{"claim_id": c.id, "evidence_id": c.source_locator_json.get("evidence_id", c.id),
                    "source_id": keys[c.source_locator_json.get("evidence_id", c.id)],
                    "field_name": c.field_name, "value": c.normalized_value_json.get("value"),
                    "extracted_value": c.source_locator_json.get("extracted_value"),
                    "correction_note": c.source_locator_json.get("correction_note"),
                    "corrected_by": c.source_locator_json.get("corrected_by"),
                    "currency": c.source_locator_json.get("currency"), "document_id": c.document_id,
                    "page": c.source_locator_json.get("page"), "char_start": c.source_locator_json.get("char_start"),
                    "char_end": c.source_locator_json.get("char_end"), "text_span": c.raw_text,
                    "extraction_confidence": c.extraction_confidence, "verification_status": c.verification_status,
                    "entity_key": "persisted"} for c in claims],
    }


def update_claim_verification(db: Session, case_id: str, claim_id: str, status: str) -> dict | None:
    claim = db.scalar(select(Claim).where(Claim.case_id == case_id, Claim.id == claim_id))
    if claim is None:
        return None
    claim.verification_status = status
    db.flush()
    return {
        "claim_id": claim.id,
        "case_id": claim.case_id,
        "evidence_id": claim.source_locator_json.get("evidence_id", claim.id),
        "field_name": claim.field_name,
        "value": claim.normalized_value_json.get("value"),
        "verification_status": claim.verification_status,
        "text_span": claim.raw_text,
        "page": claim.source_locator_json.get("page"),
    }

def save_decision(db: Session, report: dict):
    db.add(Decision(id=report["decision_id"], case_id=report["case_id"], decision=report["decision"], report_json=report, trust_score=report["trust_score"])); db.flush()

def append_ledger(db: Session, event: dict):
    db.add(LedgerEvent(sequence_no=event["sequence_no"], event_type=event["event_type"],
                       organization_id=event["organization_id"], entity_id=event["entity_id"],
                       payload_canonical_json=json.dumps(event["payload"], sort_keys=True,
                                                         separators=(",", ":"), ensure_ascii=False),
                       previous_hash=event["previous_hash"], event_hash=event["event_hash"],
                       organization_sequence_no=event["organization_sequence_no"],
                       organization_previous_hash=event["organization_previous_hash"],
                       organization_event_hash=event["organization_event_hash"]))
    db.flush()

def ledger_head(db: Session) -> dict | None:
    row = db.scalar(select(LedgerEvent).order_by(LedgerEvent.sequence_no.desc()).limit(1))
    return {"sequence_no": row.sequence_no, "event_hash": row.event_hash} if row else None

def organization_ledger_head(db: Session, organization_id: str) -> dict | None:
    row = db.scalar(select(LedgerEvent).where(LedgerEvent.organization_id == organization_id)
                    .order_by(LedgerEvent.organization_sequence_no.desc()).limit(1))
    return ({"sequence_no": row.organization_sequence_no,
             "event_hash": row.organization_event_hash} if row else None)

def read_organization_ledger(db: Session, organization_id: str) -> list[dict]:
    rows = db.scalars(select(LedgerEvent).where(LedgerEvent.organization_id == organization_id)
                      .order_by(LedgerEvent.organization_sequence_no)).all()
    return [{"organization_id": row.organization_id,
             "organization_sequence_no": row.organization_sequence_no,
             "event_type": row.event_type, "entity_id": row.entity_id,
             "payload": json.loads(row.payload_canonical_json),
             "organization_previous_hash": row.organization_previous_hash,
             "organization_event_hash": row.organization_event_hash}
            for row in rows]

def read_ledger_page(db: Session, limit: int = 50, offset: int = 0, organization_id: str | None = None) -> list[dict]:
    query = select(LedgerEvent).order_by(LedgerEvent.organization_sequence_no.desc())
    if organization_id is not None:
        query = query.where(LedgerEvent.organization_id == organization_id)
    rows = db.scalars(query.limit(limit).offset(offset)).all()
    return [{"sequence_no": r.organization_sequence_no, "event_type": r.event_type,
             "entity_id": r.entity_id, "previous_hash": r.organization_previous_hash,
             "event_hash": r.organization_event_hash, "created_at": r.created_at.isoformat()}
            for r in rows]

def ledger_tip(db: Session, organization_id: str | None = None):
    query = select(func.count(LedgerEvent.sequence_no))
    if organization_id is not None:
        query = query.where(LedgerEvent.organization_id == organization_id)
    return db.scalar(query) or 0
