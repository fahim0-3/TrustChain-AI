import hashlib
import hmac
import json
import os
import re
import secrets
import uuid
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from .database import check_database, SessionLocal
from . import repositories
from .models import Decision as DecisionRow
from sqlalchemy import select
from .document_text import extract_pages, DocumentParsingError
from .policy_config import load_bundle, resolve_bundle
from .storage import get_storage
from .chunking import chunk_pages
from .embeddings import embed_texts
from .retrieval import fuse
from .decision_workflow import run_decision, WORKFLOW_VERSION
from .contracts import FeedbackRequest, AttributionRequest, ReplayRequest
from .contradiction_engine import detect
from .policy_engine import evaluate
from .decision_audit import audit_proposal, calculate_score, decision_gate
from .currency import normalize_currency, parse_amount
from .ledger import GENESIS_HASH, build_ledger_record, verify_ledger_events
import numpy as np
from starlette.concurrency import run_in_threadpool
import networkx as nx

app = FastAPI(title="TrustChain AI", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","), allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])
DEMO_PASSWORD = os.getenv("APP_DEMO_PASSWORD", "local-demo-change-me")
APP_SECRET = os.getenv("APP_SECRET", "local-only-change-this-secret-before-deployment")
SESSION_TTL_SECONDS = 8 * 60 * 60
RATE_LIMIT_REQUESTS = int(os.getenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "120"))
_request_times: dict[str, list[float]] = {}


def issue_session() -> str:
    issued_at = str(int(time.time()))
    signature = hmac.new(APP_SECRET.encode(), issued_at.encode(), hashlib.sha256).hexdigest()
    return f"{issued_at}.{signature}"


def valid_session(token: str) -> bool:
    try:
        issued_at, signature = token.split(".", 1)
        issued = int(issued_at)
    except (ValueError, TypeError):
        return False
    age = int(time.time()) - issued
    if age < 0 or age > SESSION_TTL_SECONDS:
        return False
    expected = hmac.new(APP_SECRET.encode(), issued_at.encode(), hashlib.sha256).hexdigest()
    return secrets.compare_digest(signature, expected)


@app.middleware("http")
async def security_middleware(request, call_next):
    now = time.monotonic()
    client = request.client.host if request.client else "unknown"
    recent = [stamp for stamp in _request_times.get(client, []) if now - stamp < 60]
    if request.url.path.startswith("/api/"):
        if len(recent) >= RATE_LIMIT_REQUESTS:
            from starlette.responses import JSONResponse
            return JSONResponse({"detail": "Request limit exceeded; retry in a minute."}, status_code=429)
        recent.append(now)
        _request_times[client] = recent
    is_public = request.url.path in {"/api/v1/auth/session"} or request.url.path in {"/health", "/docs", "/openapi.json", "/redoc"}
    if request.url.path.startswith("/api/v1/") and not is_public:
        authorization = request.headers.get("authorization", "")
        token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
        if not valid_session(token):
            from starlette.responses import JSONResponse
            response = JSONResponse({"detail": "Sign in to access this workspace."}, status_code=401)
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/docs") or request.url.path == "/":
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' http://localhost:8001"
    return response
DATA = Path(os.getenv("STORAGE_DIR", "backend/.data/uploads")); DATA.mkdir(parents=True, exist_ok=True)
GENESIS = GENESIS_HASH
POLICY_PATH = Path(__file__).resolve().parents[1] / "policies" / "demo-expense.json"
POLICY_DIR = POLICY_PATH.parent
DEMO_POLICY = load_bundle(POLICY_PATH)

class CaseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    claim_type: str = "expense_reimbursement"

class StructuredEvidence(BaseModel):
    facts: dict[str, Any] = Field(min_length=1, max_length=20)
    source_name: str = Field(default="structured payment record", min_length=1, max_length=160)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


STRUCTURED_FIELDS = {"amount", "payment_amount", "vendor", "invoice_id", "category",
                     "date", "manager_approval", "payment_status"}


def normalize_structured_facts(body: StructuredEvidence) -> tuple[dict[str, str], dict[str, str | None]]:
    """Validate structured evidence and preserve monetary values as exact decimal strings."""
    normalized_currency = normalize_currency(body.currency)
    if body.currency and not normalized_currency:
        raise ValueError("Currency must be a supported three-letter code or alias")
    facts: dict[str, str] = {}
    currencies: dict[str, str | None] = {}
    for raw_key, raw_value in body.facts.items():
        key = raw_key.strip().casefold()
        if key not in STRUCTURED_FIELDS:
            raise ValueError(f"Unsupported structured evidence field: {raw_key}")
        if not isinstance(raw_value, (str, int, float, bool)) or raw_value is None:
            raise ValueError(f"Evidence value for {key} must be a scalar")
        value = str(raw_value).strip()
        if not value or len(value) > 512:
            raise ValueError(f"Evidence value for {key} must contain 1 to 512 characters")
        if key in {"amount", "payment_amount"}:
            if not isinstance(raw_value, str):
                raise ValueError(f"Evidence value for {key} must be a decimal string")
            amount, explicit_currency = parse_amount(value)
            if explicit_currency and normalized_currency and explicit_currency != normalized_currency:
                raise ValueError(f"Currency in {key} conflicts with the selected currency")
            facts[key] = format(amount, "f")
            currencies[key] = explicit_currency or normalized_currency
        else:
            facts[key] = value
            currencies[key] = None
    return facts, currencies


class DemoLogin(BaseModel):
    password: str = Field(min_length=1, max_length=256)

def ledger_add(kind: str, entity_id: str, payload: dict[str, Any], db: Session) -> str:
    events = repositories.read_ledger(db)
    prev = events[-1]["event_hash"] if events else GENESIS
    sequence_no = len(events) + 1
    ledger_record, digest = build_ledger_record(prev, sequence_no, kind, entity_id, payload)
    event = {"sequence_no": sequence_no, "event_type": kind, "entity_id": entity_id,
             "payload": ledger_record, "previous_hash": prev, "event_hash": digest}
    repositories.append_ledger(db, event)
    return digest

def extract(text: str, eid: str, filename: str, page: int = 1) -> list[dict[str, Any]]:
    patterns = {"invoice_id": r"\b(?:invoice|inv)(?:\s*(?:id|no|number|#))?\s*[:#=]\s*([A-Z0-9-]{3,})", "vendor": r"(?:vendor|supplier)\s*[:=]\s*([^\r\n,;]{2,80})", "category": r"category\s*[:=]\s*([^\r\n,;]{2,60})", "date": r"date\s*[:=]\s*(\d{4}-\d{2}-\d{2})"}
    claims = []
    amount_pattern = r"\b(?P<label>payment(?:\s+amount)?|paid|total(?:\s+amount)?|claim(?:\s+amount)?|amount)\b\s*[:=]?\s*(?P<currency_before>INR|₹|Rs\.?|USD|\$|EUR|€|GBP|£)?\s*(?P<value>\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?P<currency_after>INR|₹|Rs\.?|USD|\$|EUR|€|GBP|£))?"
    # Match a complete, labelled invoice ID; do not match "Inv" inside "Invoice".
    patterns["invoice_id"] = r"\b(?:invoice|inv)(?:\s*(?:id|no|number|#))?\s*[:#=]\s*([A-Z0-9-]{3,})"
    patterns["payment_status"] = r"\bpayment\s+status\s*[:=]\s*(paid|unpaid|pending)\b"
    patterns["manager_approval"] = r"\bmanager\s+approval\s*[:=]\s*(yes|no|approved|denied)\b"
    for field, pattern in patterns.items():
        for m in re.finditer(pattern, text, re.I):
            value: Any = m.group(1).strip()
            currency = None
            if field == "manager_approval":
                value = value.lower() in {"yes", "approved"}
            claims.append({"evidence_id": eid, "field_name": field, "value": value, "currency": currency, "document_id": eid, "page": page, "char_start": m.start(), "char_end": m.end(), "text_span": text[max(0,m.start()-50):m.end()+50], "extraction_confidence": .72, "entity_key": filename})
    for match in re.finditer(amount_pattern, text, re.I):
        try:
            amount, _ = parse_amount(match.group("value"))
        except ValueError:
            continue
        currency_before = normalize_currency(match.group("currency_before"))
        currency_after = normalize_currency(match.group("currency_after"))
        currency = currency_before or currency_after
        if currency_before and currency_after and currency_before != currency_after:
            currency = None
        label = match.group("label").casefold()
        field = "payment_amount" if label.startswith(("payment", "paid")) else "amount"
        claims.append({"evidence_id": eid, "field_name": field, "value": format(amount, "f"), "currency": currency,
            "document_id": eid, "page": page, "char_start": match.start(), "char_end": match.end(),
            "text_span": text[max(0, match.start()-50):match.end()+50], "extraction_confidence": .72, "entity_key": filename})
    return claims

@app.get("/health")
def health():
    ready = check_database()
    return {"status": "ok" if ready else "degraded", "storage": "local", "database": "ready" if ready else "unavailable"}


@app.post("/api/v1/auth/session")
def create_demo_session(body: DemoLogin):
    if not secrets.compare_digest(body.password, DEMO_PASSWORD):
        raise HTTPException(401, "Invalid workspace password")
    return {"access_token": issue_session(), "token_type": "bearer", "expires_in": SESSION_TTL_SECONDS}

@app.post("/api/v1/cases")
def create_case(data: CaseCreate):
    cid = str(uuid.uuid4()); case = {"id": cid, "title": data.title, "claim_type": data.claim_type, "created_at": datetime.now(timezone.utc).isoformat(), "documents": [], "claims": []}
    with SessionLocal() as db:
        repositories.save_case(db, case); ledger_add("CASE_CREATED", cid, {"case_id": cid, "claim_type": data.claim_type}, db)
    return case

@app.post("/api/v1/cases/{case_id}/documents")
async def upload_document(case_id: str, file: UploadFile = File(...)):
    with SessionLocal() as db: case = repositories.load_case(db, case_id)
    if case is None: raise HTTPException(404, "Case not found")
    allowed = {"application/pdf", "image/png", "image/jpeg", "text/plain", "text/csv", "application/json"}
    if file.content_type not in allowed: raise HTTPException(415, "Unsupported file type")
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024: raise HTTPException(413, "File exceeds 10 MB limit")
    if file.content_type == "application/pdf" and not data.startswith(b"%PDF-"): raise HTTPException(415, "Invalid PDF signature")
    if file.content_type == "image/png" and not data.startswith(b"\x89PNG\r\n\x1a\n"): raise HTTPException(415, "Invalid PNG signature")
    if file.content_type == "image/jpeg" and not data.startswith(b"\xff\xd8\xff"): raise HTTPException(415, "Invalid JPEG signature")
    try:
        pages, status = extract_pages(data, file.content_type)
    except DocumentParsingError as error:
        raise HTTPException(422, str(error)) from error
    did = str(uuid.uuid4()); name = Path(file.filename or "upload").name; digest = hashlib.sha256(data).hexdigest()
    doc = {"id": did, "filename": name, "mime_type": file.content_type, "sha256": digest, "size": len(data), "page_count": len(pages), "extraction_status": status, "storage_key": f"{did}.bin"}
    claims = [claim for page, text in pages for claim in extract(text, did, name, page)]
    chunks = chunk_pages(pages)
    embeddings = await run_in_threadpool(embed_texts, [chunk["text"] for chunk in chunks])
    get_storage().put(doc["storage_key"], data, file.content_type)
    with SessionLocal() as db:
        repositories.save_document(db, case_id, doc); repositories.save_chunks(db, did, chunks, embeddings); repositories.save_claims(db, case_id, claims)
        repositories.sync_evidence_relations(db, case_id)
        ledger_add("DOCUMENT_UPLOADED", did, {"case_id": case_id, "sha256": digest, "filename": name}, db)
    return {"document": doc, "claims": claims, "chunk_count": len(chunks), "embedding_status": "complete" if embeddings else "unavailable"}

@app.post("/api/v1/cases/{case_id}/structured-evidence")
def add_structured(case_id: str, body: StructuredEvidence):
    try:
        facts, currencies = normalize_structured_facts(body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    with SessionLocal() as db: case = repositories.load_case(db, case_id)
    if case is None: raise HTTPException(404, "Case not found")
    eid = str(uuid.uuid4())
    for key, value in facts.items(): case["claims"].append({"evidence_id": eid, "field_name": key, "value": value, "currency": currencies[key], "document_id": None, "text_span": body.source_name, "extraction_confidence": 1.0, "entity_key": "structured"})
    with SessionLocal() as db:
        repositories.save_claims(db, case_id, [x for x in case["claims"] if x["evidence_id"] == eid]); repositories.sync_evidence_relations(db, case_id); ledger_add("STRUCTURED_EVIDENCE_ADDED", eid, {"case_id": case_id, "source": body.source_name, "facts": facts, "currencies": currencies}, db)
    return {"evidence_id": eid}

@app.post("/api/v1/cases/{case_id}/analyze")
def analyze(case_id: str):
    with SessionLocal() as db:
        source_case = repositories.load_case(db, case_id)
    if source_case is None:
        raise HTTPException(404, "Case not found")
    effective_date = datetime.fromisoformat(source_case["created_at"]).date()
    try:
        bundle = resolve_bundle(POLICY_DIR, effective_date)
    except LookupError as error:
        raise HTTPException(409, str(error)) from error
    try:
        state = run_decision(case_id, bundle)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    case = state["case"]
    contradictions = state["contradictions"]
    checks = state["policy_checks"]
    missing = state["missing_evidence"]
    proposal = state["proposal"]
    audit = state["audit"]
    breakdown = state["score_breakdown"]
    decision = state["final_decision"]
    document_evidence = [{"evidence_id": d["id"], "filename": d["filename"], "sha256": d["sha256"], "extraction_status": d["extraction_status"]} for d in case["documents"]]
    did = str(uuid.uuid4())
    report = {
        "decision_id": did,
        "case_id": case_id,
        "decision": decision,
        "proposed_decision": proposal["decision"],
        "proposal": proposal,
        "workflow_stages": state["stages"],
        "trust_score": breakdown["score"],
        "score_breakdown": breakdown,
        "reasons": state["reasons"],
        "evidence_used": proposal["evidence_ids"],
        "documents": document_evidence,
        "claim_count": len(case["claims"]),
        "contradictions": contradictions,
        "missing_evidence": missing,
        "policy_checks": checks,
        "audit": audit,
        "workflow_errors": state["errors"],
        "versions": {
            "workflow": WORKFLOW_VERSION,
            "policy_bundle": f"{bundle.policy_key}-{bundle.version}",
            "policy_hash": bundle.content_hash,
            "extractor": "regex-v1",
            "proposal_provider": proposal.get("provider_id", "deterministic"),
            "proposal_model": proposal.get("model_id", "none"),
        },
    }
    with SessionLocal() as db:
        report["ledger_event_hash"] = ledger_add("DECISION_RECORDED", did, report, db)
        repositories.save_decision(db, report)
        repositories.save_audit(db, did, audit)
    return report

@app.get("/api/v1/cases/{case_id}")
def get_case(case_id: str):
    with SessionLocal() as db: case = repositories.load_case(db, case_id)
    if case is None: raise HTTPException(404, "Case not found")
    return case

@app.get("/api/v1/cases/{case_id}/evidence")
def get_evidence(case_id: str):
    case = get_case(case_id)
    with SessionLocal() as db:
        chunks = repositories.load_chunks(db, case_id)
        entities = repositories.load_entities(db, case_id)
    return {"documents": case["documents"], "chunks": chunks, "claims": case["claims"], "entities": entities}

@app.get("/api/v1/cases/{case_id}/retrieve")
def retrieve(case_id: str, q: str, limit: int = 8):
    if not 1 <= len(q) <= 500 or not 1 <= limit <= 25: raise HTTPException(422, "Invalid query or limit")
    with SessionLocal() as db:
        if not repositories.case_exists(db, case_id): raise HTTPException(404, "Case not found")
        lexical = repositories.lexical_retrieve(db, case_id, q, limit)
        vector = embed_texts([q])
        semantic = repositories.semantic_retrieve(db, case_id, vector[0], limit) if vector else []
        related_ids = repositories.related_case_ids(db, case_id)
        related = []
        for related_id in related_ids[:10]:
            prior_lexical = repositories.lexical_retrieve(db, related_id, q, 2)
            prior_semantic = repositories.semantic_retrieve(db, related_id, vector[0], 2) if vector else []
            related.extend({**hit, "related_case_id": related_id} for hit in fuse(prior_lexical, prior_semantic, 2))
        related = sorted(related, key=lambda hit: (-hit["rrf_score"], hit["id"]))[:limit]
    hits = fuse(lexical, semantic, limit)
    policy_texts = [rule.key + " " + str(rule.condition) + " " + " ".join(rule.required_evidence) for rule in DEMO_POLICY.rules]
    policy_vectors = embed_texts(policy_texts) if vector else None
    policy_hits = []
    for index, rule in enumerate(DEMO_POLICY.rules):
        lexical_match = any(term.lower() in policy_texts[index].lower() for term in q.split())
        similarity = float(np.dot(vector[0], policy_vectors[index])) if vector and policy_vectors else None
        if lexical_match or similarity is not None and similarity >= 0.38:
            policy_hits.append({"policy_key": DEMO_POLICY.policy_key, "version": DEMO_POLICY.version, "rule": rule.key, "content_hash": DEMO_POLICY.content_hash, "lexical_match": lexical_match, "semantic_score": similarity})
    policy_hits.sort(key=lambda item: (not item["lexical_match"], -(item["semantic_score"] or 0)))
    return {"query": q, "mode": "hybrid" if semantic else "lexical", "semantic_available": bool(semantic), "results": hits, "related_results": related, "policies": policy_hits}

@app.get("/api/v1/cases/{case_id}/graph")
def graph(case_id: str):
    c = get_case(case_id); nodes = [{"id": case_id,"type":"Case","label":c["title"]}]; edges = []
    document_ids = set()
    for d in c["documents"]:
        document_ids.add(d["id"]); nodes.append({"id":d["id"],"type":"Document","label":d["filename"]}); edges.append({"source":case_id,"target":d["id"],"type":"HAS_EVIDENCE"})
    with SessionLocal() as db:
        chunks = repositories.load_chunks(db, case_id)
        entities = repositories.load_entities(db, case_id)
        relations = repositories.load_relations(db, case_id)
    for chunk in chunks:
        nodes.append({"id":chunk["id"],"type":"Chunk","label":f"Page {chunk['page_number']}: {chunk['text'][:80]}","page":chunk["page_number"],"text":chunk["text"]})
        edges.append({"source":chunk["id"],"target":chunk["document_id"],"type":"DERIVED_FROM"})
    for i,x in enumerate(c["claims"]):
        claim_id = x.get("claim_id", f"claim-{i}")
        nodes.append({"id":claim_id,"type":"Claim","label":f"{x['field_name']}: {x['value']}","page":x.get("page"),"text":x.get("text_span")})
        containing = next((chunk for chunk in chunks if chunk["document_id"] == x.get("document_id") and chunk["page_number"] == x.get("page") and x.get("char_start") is not None and chunk["char_start"] <= x["char_start"] and chunk["char_end"] >= x.get("char_end", x["char_start"])), None)
        source = containing["id"] if containing else x["evidence_id"] if x["evidence_id"] in document_ids else case_id
        edges.append({"source":claim_id,"target":source,"type":"DERIVED_FROM" if containing else "SUPPORTS"})
    for rule in DEMO_POLICY.rules:
        policy_id = f"policy-{rule.key}"
        nodes.append({"id":policy_id,"type":"Policy","label":rule.key})
        edges.append({"source":case_id,"target":policy_id,"type":"EVALUATED_BY"})
    for entity in entities:
        nodes.append({"id":entity["id"],"type":"Entity","label":f"{entity['entity_type']}: {entity['canonical_name']}"})
        for claim in c["claims"]:
            if (entity["entity_type"] == "VENDOR" and claim["field_name"] == "vendor" or entity["entity_type"] == "INVOICE" and claim["field_name"] == "invoice_id") and claim["value"] == entity["canonical_name"]:
                edges.append({"source":claim["claim_id"],"target":entity["id"],"type":"ABOUT"})
    if relations:
        edges = relations + [edge for edge in edges if edge["type"] == "EVALUATED_BY"]
    projection = nx.DiGraph()
    for node in nodes: projection.add_node(node["id"], **{key: value for key, value in node.items() if key != "id"})
    for edge in edges: projection.add_edge(edge["source"], edge["target"], type=edge["type"])
    return {"nodes": [{"id": node_id, **attributes} for node_id, attributes in projection.nodes(data=True)], "edges": [{"source": source, "target": target, **attributes} for source, target, attributes in projection.edges(data=True)]}

@app.get("/api/v1/decisions/{decision_id}")
def decision(decision_id: str):
    with SessionLocal() as db: row = db.get(DecisionRow, decision_id)
    if row is None: raise HTTPException(404,"Decision not found")
    return row.report_json

@app.get("/api/v1/decisions/{decision_id}/export")
def export(decision_id: str): return decision(decision_id)

@app.get("/api/v1/decisions/{decision_id}/audit")
def get_audit(decision_id: str):
    report = decision(decision_id)
    return report["audit"]

@app.post("/api/v1/decisions/{decision_id}/feedback")
def submit_feedback(decision_id: str, body: FeedbackRequest):
    with SessionLocal() as db:
        row = db.get(DecisionRow, decision_id)
        if row is None:
            raise HTTPException(404, "Decision not found")
        if repositories.load_outcome(db, decision_id) is not None:
            raise HTTPException(409, "A verified outcome has already been recorded for this decision")
        known_evidence = set(row.report_json.get("evidence_used", []))
        if any(evidence_id not in known_evidence for evidence_id in body.evidence):
            raise HTTPException(422, "Feedback evidence must cite evidence used by the decision")
        outcome_id = str(uuid.uuid4())
        outcome = {
            "id": outcome_id,
            "decision_id": decision_id,
            "verified_decision": body.verified_decision,
            "verified_by": body.verified_by.strip(),
            "verification_note": body.note.strip(),
            "evidence": body.evidence,
        }
        repositories.save_outcome(db, outcome)
        matches = body.verified_decision == row.decision
        reliability_updated = False
        if matches and body.evidence:
            repositories.update_source_reliability(
                db, list(dict.fromkeys(body.evidence)), is_failure=False,
                reason=f"Source contribution verified by outcome for decision {decision_id}")
            reliability_updated = True
        ledger_add("OUTCOME_VERIFIED", outcome_id, {
            "decision_id": decision_id,
            "verified_decision": body.verified_decision,
            "matches_prediction": matches,
            "evidence": body.evidence,
            "reliability_updated": reliability_updated,
        }, db)
    return {"outcome_id": outcome_id, "decision_id": decision_id,
            "verified_decision": body.verified_decision, "predicted_decision": row.decision,
            "matches_prediction": matches,
            "reliability_updated": reliability_updated,
            "learning_status": "verified cited sources increased reliability" if reliability_updated else "recorded; cite supporting evidence to update reliability"}

@app.get("/api/v1/decisions/{decision_id}/feedback")
def get_feedback(decision_id: str):
    with SessionLocal() as db:
        if db.get(DecisionRow, decision_id) is None:
            raise HTTPException(404, "Decision not found")
        return repositories.load_outcome(db, decision_id)

@app.post("/api/v1/decisions/{decision_id}/attribution")
def attribute_outcome(decision_id: str, body: AttributionRequest):
    with SessionLocal() as db:
        row = db.get(DecisionRow, decision_id)
        if row is None:
            raise HTTPException(404, "Decision not found")
        outcome = repositories.load_outcome(db, decision_id)
        if outcome is None:
            raise HTTPException(409, "Record a verified outcome before attribution")
        if outcome["matches_prediction"]:
            raise HTTPException(409, "Attribution is only available for an incorrect predicted decision")
        used_evidence = set(row.report_json.get("evidence_used", []))
        feedback_evidence = set(outcome["evidence"])
        if any(evidence_id not in used_evidence for evidence_id in body.evidence):
            raise HTTPException(422, "Attribution evidence must cite evidence used by the decision")
        source_claim_ids = {claim["evidence_id"] for claim in repositories.load_case(db, row.case_id)["claims"]}
        contributors = list(dict.fromkeys(body.contributors))
        reliability_sources = []
        if body.category == "SOURCE":
            if not set(contributors) <= source_claim_ids or not set(contributors) <= feedback_evidence:
                raise HTTPException(422, "Source reliability changes require contributor IDs cited by verified feedback")
            if body.confidence >= 0.8:
                already_attributed = repositories.source_failure_contributors(db, decision_id)
                reliability_sources = repositories.new_source_failures(contributors, already_attributed)
                if not reliability_sources:
                    raise HTTPException(409, "Source reliability failure was already attributed for these contributors")
        attribution = {"category": body.category, "contributors": contributors,
                       "confidence": body.confidence, "rationale": body.rationale.strip(),
                       "evidence": body.evidence}
        attribution_id = repositories.save_attribution(db, decision_id, attribution)
        reliability_updated = bool(reliability_sources)
        if reliability_updated:
            repositories.update_source_reliability(db, reliability_sources, is_failure=True,
                                                   reason=f"Verified source failure attributed in decision {decision_id}")
        ledger_add("ERROR_ATTRIBUTED", attribution_id, {
            "decision_id": decision_id, "category": body.category,
            "contributors": contributors, "reliability_sources": reliability_sources,
            "confidence": body.confidence,
            "evidence": body.evidence, "reliability_updated": reliability_updated,
        }, db)
    return {"attribution_id": attribution_id, "decision_id": decision_id,
            **attribution, "reliability_updated": reliability_updated}

@app.get("/api/v1/decisions/{decision_id}/attribution")
def get_attribution(decision_id: str):
    with SessionLocal() as db:
        row = db.get(DecisionRow, decision_id)
        if row is None:
            raise HTTPException(404, "Decision not found")
        return repositories.load_attribution(db, decision_id)

@app.post("/api/v1/decisions/{decision_id}/replay")
def replay_decision(decision_id: str, body: ReplayRequest):
    with SessionLocal() as db:
        original_row = db.get(DecisionRow, decision_id)
        if original_row is None:
            raise HTTPException(404, "Decision not found")
        case = repositories.load_case(db, original_row.case_id)
        prior_invoices = repositories.prior_invoice_keys(db, original_row.case_id)
        reliability = repositories.source_reliability(db, {claim["evidence_id"] for claim in case["claims"]})
        pinned_hash = original_row.report_json.get("versions", {}).get("policy_hash")
    try:
        bundle = resolve_bundle(POLICY_DIR, datetime.fromisoformat(case["created_at"]).date(), pinned_hash)
    except LookupError as error:
        raise HTTPException(409, str(error)) from error
    claims_by_id = {claim["claim_id"]: claim for claim in case["claims"]}
    override_records = []
    seen_overrides = set()
    for override in body.overrides:
        if override.claim_id in seen_overrides:
            raise HTTPException(422, "A claim can be overridden only once per replay")
        seen_overrides.add(override.claim_id)
        claim = claims_by_id.get(override.claim_id)
        if claim is None:
            raise HTTPException(422, f"Claim {override.claim_id} is not part of the original case")
        if set(override.normalized_value_json) != {"value"}:
            raise HTTPException(422, "Each override must contain only a normalized value")
        original_value = claim["value"]
        claim["value"] = override.normalized_value_json["value"]
        override_records.append({"claim_id": override.claim_id, "field_name": claim["field_name"],
                                 "original_value": original_value,
                                 "normalized_value_json": override.normalized_value_json})

    checks = evaluate(bundle, case["claims"])
    contradictions = detect(case["claims"], prior_invoices)
    missing = list(dict.fromkeys(field for check in checks for field in check["missing_evidence"]))
    processing_pending = any(doc["extraction_status"] != "complete" for doc in case["documents"])
    if any(check["action"] == "REJECT" for check in checks):
        proposed = "REJECT"
    elif missing or contradictions or processing_pending or any(check["action"] == "MANUAL_REVIEW" for check in checks):
        proposed = "MANUAL_REVIEW"
    else:
        proposed = "APPROVE"
    proposal = {"decision": proposed, "rationale": "Counterfactual proposal from overridden evidence snapshot.",
                "evidence_ids": list(dict.fromkeys([claim["evidence_id"] for claim in case["claims"]] + [doc["id"] for doc in case["documents"]])),
                "proposal_source": "deterministic-replay-v1"}
    audit = audit_proposal(case, bundle, proposal, checks, contradictions, prior_invoices)
    breakdown = calculate_score(case, bundle, checks, contradictions, audit, reliability)
    decision_value, reasons = decision_gate(case, checks, contradictions, audit, breakdown)
    result_id = str(uuid.uuid4())
    replay_id = str(uuid.uuid4())
    changed = decision_value != original_row.decision
    report = {
        "decision_id": result_id, "case_id": original_row.case_id, "decision": decision_value,
        "proposed_decision": proposed, "proposal": proposal, "workflow_stages": ["load_snapshot", "apply_overrides", "validate", "propose", "independent_audit", "calculate_score", "decision_gate"],
        "trust_score": breakdown["score"], "score_breakdown": breakdown, "reasons": reasons,
        "evidence_used": proposal["evidence_ids"], "contradictions": contradictions,
        "missing_evidence": missing, "policy_checks": checks, "audit": audit,
        "replay": {"replay_id": replay_id, "original_decision_id": decision_id, "overrides": override_records, "reason": body.reason, "change_detected": changed},
        "versions": {"workflow": original_row.report_json.get("versions", {}).get("workflow", WORKFLOW_VERSION),
                     "policy_bundle": f"{bundle.policy_key}-{bundle.version}",
                     "policy_hash": bundle.content_hash, "extractor": "replay-snapshot"},
    }
    with SessionLocal() as db:
        report["ledger_event_hash"] = ledger_add("DECISION_REPLAYED", result_id, report, db)
        repositories.save_decision(db, report)
        repositories.save_audit(db, result_id, audit)
        repositories.save_replay(db, decision_id, override_records, result_id, changed, replay_id)
    return report

@app.get("/api/v1/decisions/{decision_id}/replays")
def get_replays(decision_id: str):
    with SessionLocal() as db:
        if db.get(DecisionRow, decision_id) is None:
            raise HTTPException(404, "Decision not found")
        return repositories.load_replays(db, decision_id)

@app.get("/api/v1/ledger/verify")
def verify_ledger():
    with SessionLocal() as db: events = repositories.read_ledger(db)
    return verify_ledger_events(events)

@app.get("/api/v1/ledger/events")
def get_ledger_events(limit: int = 50, offset: int = 0):
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(422, "Limit must be between 1 and 100 and offset cannot be negative")
    with SessionLocal() as db:
        events = repositories.read_ledger_page(db, limit, offset)
        total = repositories.ledger_tip(db)
    return {"events": events, "total": total, "integrity": verify_ledger()}

@app.get("/api/v1/dashboard/metrics")
def metrics():
    with SessionLocal() as db: reports = db.scalars(select(DecisionRow)).all()
    return {"total_decisions":len(reports),"ledger":verify_ledger(),"decision_counts":{x:sum(d.decision==x for d in reports) for x in ["APPROVE","REJECT","MANUAL_REVIEW"]}}
