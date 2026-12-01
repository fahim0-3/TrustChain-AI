import json
import uuid
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .models import Case, Claim, Decision, Document, LedgerEvent

def save_case(db: Session, data: dict) -> Case:
    row = Case(id=data["id"], title=data["title"], claim_type=data["claim_type"])
    db.add(row); db.commit(); return row

def case_exists(db: Session, case_id: str) -> bool:
    return db.get(Case, case_id) is not None

def save_document(db: Session, case_id: str, data: dict):
    db.add(Document(id=data["id"], case_id=case_id, filename=data["filename"], mime_type=data["mime_type"], storage_key=data["storage_key"], sha256=data["sha256"], page_count=data.get("page_count"), extraction_status=data["extraction_status"], metadata_json={"size":data["size"]})); db.commit()

def save_claims(db: Session, case_id: str, claims: list[dict]):
    for c in claims:
        db.add(Claim(id=str(uuid.uuid4()), case_id=case_id, document_id=c.get("document_id"), field_name=c["field_name"], normalized_value_json={"value":c["value"]}, raw_text=str(c.get("text_span", "")), source_locator_json={"page":c.get("page"), "char_start":c.get("char_start"), "char_end":c.get("char_end"), "evidence_id":c["evidence_id"]}, extraction_confidence=c["extraction_confidence"], verification_status="unverified"))
    db.commit()

def load_case(db: Session, case_id: str) -> dict | None:
    row = db.get(Case, case_id)
    if row is None: return None
    docs = db.scalars(select(Document).where(Document.case_id == case_id)).all()
    claims = db.scalars(select(Claim).where(Claim.case_id == case_id)).all()
    return {"id":row.id,"title":row.title,"claim_type":row.claim_type,"created_at":row.created_at.isoformat(),"documents":[{"id":d.id,"filename":d.filename,"mime_type":d.mime_type,"sha256":d.sha256,"size":d.metadata_json.get("size",0),"extraction_status":d.extraction_status} for d in docs],"claims":[{"evidence_id":c.source_locator_json.get("evidence_id", c.id),"field_name":c.field_name,"value":c.normalized_value_json.get("value"),"document_id":c.document_id,"page":c.source_locator_json.get("page"),"text_span":c.raw_text,"extraction_confidence":c.extraction_confidence,"entity_key":"persisted"} for c in claims]}

def save_decision(db: Session, report: dict):
    db.add(Decision(id=report["decision_id"], case_id=report["case_id"], decision=report["decision"], report_json=report, trust_score=report["trust_score"])); db.commit()

def append_ledger(db: Session, event: dict):
    db.add(LedgerEvent(sequence_no=event["sequence_no"], event_type=event["event_type"], entity_id=event["entity_id"], payload_canonical_json=json.dumps(event["payload"],sort_keys=True,separators=(",",":"),ensure_ascii=False), previous_hash=event["previous_hash"], event_hash=event["event_hash"])); db.commit()

def read_ledger(db: Session) -> list[dict]:
    rows = db.scalars(select(LedgerEvent).order_by(LedgerEvent.sequence_no)).all()
    return [{"sequence_no":r.sequence_no,"event_type":r.event_type,"entity_id":r.entity_id,"payload":json.loads(r.payload_canonical_json),"previous_hash":r.previous_hash,"event_hash":r.event_hash} for r in rows]

def ledger_tip(db: Session):
    return db.scalar(select(func.max(LedgerEvent.sequence_no))) or 0
