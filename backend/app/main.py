import hashlib
import hmac
import html
import json
import os
import secrets
import uuid
import time
import base64
import logging
import re
import fitz
import threading
from contextvars import ContextVar
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session
from sqlalchemy.engine import make_url
from sqlalchemy import case, delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from .database import DATABASE_URL, check_database, SessionLocal
from . import repositories
from .models import Case as CaseRow, Claim as ClaimRow, Document as DocumentRow, LedgerEvent as LedgerEventRow
from .models import Decision as DecisionRow, Audit as AuditRow, Outcome as OutcomeRow, Attribution as AttributionRow, Replay as ReplayRow
from .models import EvidenceSource, ApiRateLimitBucket
from .document_text import extract_pages, DocumentParsingError
from .claim_extraction import extract
from .policy_config import load_bundle, resolve_bundle
from .storage import get_storage
from .chunking import chunk_pages
from .embeddings import embed_texts
from .retrieval import fuse
from .decision_workflow import run_decision, WORKFLOW_VERSION
from .contracts import (FeedbackRequest, AttributionRequest, ReplayRequest,
                        ClaimVerificationRequest, ClaimCorrectionRequest, MissingClaimRequest)
from .contradiction_engine import detect
from .policy_engine import evaluate
from .decision_audit import audit_proposal, calculate_score, decision_gate, unverified_arabic_invoice_claims
from .currency import normalize_currency, parse_amount
from .ledger import (GENESIS_HASH, build_ledger_record, build_organization_ledger_record,
                     verify_organization_ledger_events)
from .graph_projection import build_case_graph
from .observability import configure_logging, correlation_id_var, log_event
from .dashboard import build_dashboard_metrics
from .decision_snapshot import create_snapshot, load_snapshot
from .review_queue import calculate_review_priority
import numpy as np
from starlette.concurrency import run_in_threadpool

app = FastAPI(title="TrustChain AI", version="0.1.0")
configure_logging()
app.add_middleware(CORSMiddleware, allow_origins=[origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if origin.strip()], allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Authorization", "Content-Type"])
APP_ENV = os.getenv("APP_ENV", "development").strip().casefold()
DEMO_PASSWORD = os.getenv("APP_DEMO_PASSWORD", "local-demo-change-me")
APP_SECRET = os.getenv("APP_SECRET", "local-only-change-this-secret-before-deployment")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))
if not 1 <= MAX_UPLOAD_MB <= 100:
    raise RuntimeError("MAX_UPLOAD_MB must be between 1 and 100")


def validate_runtime_config(app_env: str, demo_password: str, app_secret: str,
                            cors_origins: list[str], database_url: str | None = None,
                            storage_backend: str = "local", storage_access_key: str = "",
                            storage_secret_key: str = "") -> None:
    """Refuse placeholder auth secrets and insecure browser origins in production."""
    if app_env.casefold() not in {"prod", "production"}:
        return
    if demo_password == "local-demo-change-me" or len(demo_password) < 16:
        raise RuntimeError("Production requires APP_DEMO_PASSWORD with at least 16 characters")
    if app_secret == "local-only-change-this-secret-before-deployment" or len(app_secret) < 32:
        raise RuntimeError("Production requires APP_SECRET with at least 32 characters")
    if not cors_origins or any(origin == "*" or not origin.startswith("https://") for origin in cors_origins):
        raise RuntimeError("Production CORS_ORIGINS must contain only HTTPS origins")
    if database_url:
        try:
            database_password = make_url(database_url).password
        except Exception as error:
            raise RuntimeError("Production requires a valid DATABASE_URL") from error
        if not database_password or database_password == "trustchain":
            raise RuntimeError("Production requires a non-default PostgreSQL password")
    if storage_backend.casefold() == "s3" and (
        storage_access_key in {"", "trustchain"}
        or storage_secret_key in {"", "trustchain-dev-only"}
        or len(storage_secret_key) < 32
    ):
        raise RuntimeError("Production S3 storage requires non-default credentials and a 32-character secret")


validate_runtime_config(APP_ENV, DEMO_PASSWORD, APP_SECRET,
                        [origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if origin.strip()],
                        database_url=DATABASE_URL,
                        storage_backend=os.getenv("OBJECT_STORAGE_BACKEND", "local"),
                        storage_access_key=os.getenv("OBJECT_STORAGE_ACCESS_KEY", ""),
                        storage_secret_key=os.getenv("OBJECT_STORAGE_SECRET_KEY", ""))
SESSION_TTL_SECONDS = 8 * 60 * 60
tenant_context: ContextVar[str] = ContextVar("tenant_id", default="demo")
RATE_LIMIT_REQUESTS = int(os.getenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "120"))
_request_times: dict[str, list[float]] = {}
_rate_limit_cleanup_hour: int | None = None
_rate_limit_cleanup_lock = threading.Lock()


def request_is_rate_limited(client: str, minute_window: int | None = None) -> bool:
    """Use a shared PostgreSQL bucket in production; local runs keep a process-local fallback."""
    global _rate_limit_cleanup_hour
    if APP_ENV not in {"prod", "production"}:
        now = time.monotonic()
        recent = [stamp for stamp in _request_times.get(client, []) if now - stamp < 60]
        if len(recent) >= RATE_LIMIT_REQUESTS:
            _request_times[client] = recent
            return True
        recent.append(now)
        _request_times[client] = recent
        return False

    minute = minute_window if minute_window is not None else int(time.time() // 60)
    client_key = hmac.new(APP_SECRET.encode(), client.encode(), hashlib.sha256).hexdigest()
    insert = pg_insert(ApiRateLimitBucket).values(
        client_key=client_key, minute_window=minute, request_count=1,
        updated_at=datetime.now(timezone.utc),
    )
    bucket = ApiRateLimitBucket.__table__
    statement = insert.on_conflict_do_update(
        index_elements=[ApiRateLimitBucket.client_key],
        set_={"minute_window": minute,
              "request_count": case(
                  (bucket.c.minute_window == minute, bucket.c.request_count + 1), else_=1),
              "updated_at": datetime.now(timezone.utc)},
    ).returning(ApiRateLimitBucket.request_count)
    with SessionLocal() as db:
        request_count = db.scalar(statement)
        current_hour = minute // 60
        if current_hour != _rate_limit_cleanup_hour:
            with _rate_limit_cleanup_lock:
                if current_hour != _rate_limit_cleanup_hour:
                    db.execute(delete(ApiRateLimitBucket).where(
                        ApiRateLimitBucket.minute_window < minute - 24 * 60))
                    _rate_limit_cleanup_hour = current_hour
    return int(request_count) > RATE_LIMIT_REQUESTS


def load_users() -> dict[str, dict[str, str]]:
    configured = os.getenv("APP_USERS_JSON", "").strip()
    if configured:
        try:
            accounts = json.loads(configured)
        except json.JSONDecodeError as error:
            raise RuntimeError("APP_USERS_JSON must be valid JSON") from error
    else:
        accounts = [
            {"username": "workspace", "password": DEMO_PASSWORD, "role": "reviewer", "organization_id": "demo"},
            {"username": "demo-submitter", "password": "demo-submit-change-me", "role": "submitter", "organization_id": "demo"},
            {"username": "demo-reviewer", "password": "demo-review-change-me", "role": "reviewer", "organization_id": "demo"},
            {"username": "demo-admin", "password": "demo-admin-change-me", "role": "admin", "organization_id": "demo"},
        ]
    if not isinstance(accounts, list):
        raise RuntimeError("APP_USERS_JSON must be a JSON array")
    users = {}
    for account in accounts:
        if (not isinstance(account, dict) or not isinstance(account.get("username"), str)
                or not account["username"].strip() or not isinstance(account.get("password"), str)
                or not account["password"] or account.get("role") not in {"submitter", "reviewer", "admin"}
                or not isinstance(account.get("organization_id"), str) or not account["organization_id"].strip()):
            raise RuntimeError("Each APP_USERS_JSON account needs username, password, role, and organization_id")
        username = account["username"].strip()
        if username in users:
            raise RuntimeError("APP_USERS_JSON usernames must be unique")
        users[username] = {"username": username, "password": account["password"],
                           "role": account["role"], "organization_id": account["organization_id"].strip()}
    if not users:
        raise RuntimeError("Configure at least one APP_USERS_JSON account")
    return users


APP_USERS = load_users()
if APP_ENV in {"prod", "production"} and not os.getenv("APP_USERS_JSON", "").strip():
    raise RuntimeError("Production requires individually configured APP_USERS_JSON accounts")
if APP_ENV in {"prod", "production"} and any(
        len(user["password"]) < 16 or user["password"].endswith("-change-me")
        for user in APP_USERS.values()):
    raise RuntimeError("Production APP_USERS_JSON passwords must be at least 16 characters and replace demo values")
if APP_ENV in {"prod", "production"} and len({user["password"] for user in APP_USERS.values()}) != len(APP_USERS):
    raise RuntimeError("Production APP_USERS_JSON accounts must use distinct passwords")


def issue_session(username: str = "workspace", role: str = "reviewer",
                  organization_id: str = "demo", user_id: str | None = None) -> str:
    payload = {"sub": user_id or username, "username": username, "role": role,
               "organization_id": organization_id, "iat": int(time.time())}
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(APP_SECRET.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def session_actor(token: str) -> dict[str, str] | None:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(APP_SECRET.encode(), encoded.encode(), hashlib.sha256).hexdigest()
        if not secrets.compare_digest(signature, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        age = int(time.time()) - int(payload["iat"])
        if age < 0 or age > SESSION_TTL_SECONDS or payload.get("role") not in {"submitter", "reviewer", "admin"}:
            return None
        return {"user_id": str(payload["sub"]), "username": str(payload["username"]),
                "role": str(payload["role"]), "organization_id": str(payload["organization_id"])}
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def valid_session(token: str) -> bool:
    return session_actor(token) is not None


@app.middleware("http")
async def security_middleware(request, call_next):
    correlation_id = str(uuid.uuid4())
    request.state.correlation_id = correlation_id
    context_token = correlation_id_var.set(correlation_id)
    tenant_token = None
    started_at = time.perf_counter()
    response = None
    client = request.client.host if request.client else "unknown"
    try:
        if request.url.path.startswith("/api/"):
            try:
                if request_is_rate_limited(client):
                    response = JSONResponse({"detail": "Request limit exceeded; retry in a minute."}, status_code=429)
            except Exception as error:
                log_event(logging.ERROR, "security.rate_limit_unavailable",
                          error_class=type(error).__name__)
                response = JSONResponse({"detail": "Request protection is unavailable."}, status_code=503)
        if response is None:
            is_public = request.url.path in {"/api/v1/auth/session"} or request.url.path in {"/health", "/docs", "/openapi.json", "/redoc"}
            if request.url.path.startswith("/api/v1/") and not is_public:
                authorization = request.headers.get("authorization", "")
                token = authorization[7:] if authorization.lower().startswith("bearer ") else ""
                actor = session_actor(token)
                if actor is None:
                    response = JSONResponse({"detail": "Sign in to access this workspace."}, status_code=401)
                else:
                    request.state.actor = actor
                    tenant_token = tenant_context.set(actor["organization_id"])
                    path = request.url.path
                    role = actor["role"]
                    reviewer_only = (path == "/api/v1/reviews/queue"
                                     or path.endswith("/review")
                                     or path.endswith("/verification") or path.endswith("/correction")
                                     or path.endswith("/claims") or "/feedback" in path
                                     or "/attribution" in path or "/replay" in path)
                    admin_only = (path.startswith("/api/v1/ledger/")
                                  or (path == "/api/v1/sources" and request.method == "POST"))
                    submitter_read = (request.method == "GET" and (
                        path == "/api/v1/cases" or path.startswith("/api/v1/cases/")
                        or path == "/api/v1/decisions" or path.startswith("/api/v1/decisions/")
                        or path.startswith("/api/v1/sources") or path == "/api/v1/dashboard/metrics"
                        or path == "/api/v1/auth/me"))
                    submitter_write = (request.method == "POST" and (
                        path in {"/api/v1/cases", "/api/v1/documents/duplicates"}
                        or re.fullmatch(r"/api/v1/cases/[^/]+/(documents|structured-evidence|analyze)", path)))
                    submitter_denied = role == "submitter" and not (submitter_read or submitter_write)
                    if (submitter_denied or (reviewer_only and role not in {"reviewer", "admin"})
                            or (admin_only and role != "admin")):
                        response = JSONResponse({"detail": "Your role cannot perform this action."}, status_code=403)
                    else:
                        case_match = re.match(r"^/api/v1/cases/([^/]+)", path)
                        decision_match = re.match(r"^/api/v1/decisions/([^/]+)", path)
                        case_id = case_match.group(1) if case_match else None
                        if decision_match:
                            with SessionLocal() as db:
                                decision_row = db.get(DecisionRow, decision_match.group(1))
                                case_id = decision_row.case_id if decision_row else None
                        if case_id:
                            with SessionLocal() as db:
                                case_row = db.get(CaseRow, case_id)
                                allowed = (case_row is None or (
                                    case_row.organization_id == actor["organization_id"]
                                    and (role != "submitter" or case_row.created_by == actor["user_id"])))
                            if not allowed:
                                response = JSONResponse({"detail": "Case not found."}, status_code=404)
                    if response is None:
                        response = await call_next(request)
            else:
                response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/docs") or request.url.path == "/":
            response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'"
        log_event(logging.INFO, "http.request.completed", method=request.method,
                  path=request.url.path, status_code=response.status_code,
                  duration_ms=round((time.perf_counter() - started_at) * 1000, 2))
        return response
    except Exception as error:
        log_event(logging.ERROR, "http.request.failed", method=request.method,
                  path=request.url.path, error_class=type(error).__name__,
                  duration_ms=round((time.perf_counter() - started_at) * 1000, 2))
        raise
    finally:
        correlation_id_var.reset(context_token)
        if tenant_token is not None:
            tenant_context.reset(tenant_token)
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
    source_id: str | None = None


class SourceCreate(BaseModel):
    reference: str = Field(min_length=1, max_length=160)
    display_name: str = Field(min_length=1, max_length=160)


class ReviewUpdate(BaseModel):
    status: Literal["OPEN", "IN_REVIEW", "RESOLVED"]
    assigned_to: str | None = Field(default=None, max_length=120)
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def normalize_review_fields(self):
        self.assigned_to = self.assigned_to.strip() or None if self.assigned_to is not None else None
        self.note = self.note.strip()
        if self.status == "RESOLVED" and not self.note:
            raise ValueError("Add a resolution note before closing this review")
        return self


@app.get("/api/v1/sources")
def list_sources():
    with SessionLocal() as db:
        return repositories.list_sources(db, tenant_context.get())


@app.get("/api/v1/sources/{source_id}/reliability")
def source_reliability(source_id: str):
    with SessionLocal() as db:
        result = repositories.source_reliability_detail(db, source_id, tenant_context.get())
    if result is None:
        raise HTTPException(404, "Registered source not found")
    return result


@app.post("/api/v1/sources")
def register_source(body: SourceCreate):
    reference = body.reference.strip().casefold()
    name = body.display_name.strip()
    if not reference or not name:
        raise HTTPException(422, "Source reference and name must not be blank")
    with SessionLocal() as db:
        organization_id = tenant_context.get()
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                       {"key": f"register-source:{organization_id}:{reference}"})
        if db.scalar(select(EvidenceSource).where(
                EvidenceSource.organization_id == organization_id,
                EvidenceSource.reference == reference)):
            raise HTTPException(409, "Source reference is already registered; choose another reference")
        source = EvidenceSource(id=str(uuid.uuid4()), organization_id=organization_id,
                                reference=reference, display_name=name)
        db.add(source)
        db.flush()
        ledger_add("SOURCE_REGISTERED", source.id, {"source_id": source.id, "reference": reference}, db)
        return {"id": source.id, "reference": reference, "display_name": name}


STRUCTURED_FIELDS = {"amount", "payment_amount", "vendor", "invoice_id", "category",
                     "date", "manager_approval", "payment_status"}


def normalize_structured_facts(body: StructuredEvidence) -> tuple[dict[str, Any], dict[str, str | None]]:
    """Validate structured evidence and preserve monetary values as exact decimal strings."""
    normalized_currency = normalize_currency(body.currency)
    if body.currency and not normalized_currency:
        raise ValueError("Currency must be a supported three-letter code or alias")
    facts: dict[str, Any] = {}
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
        elif key == "manager_approval":
            if isinstance(raw_value, bool):
                facts[key] = raw_value
            elif value.casefold() in {"yes", "approved"}:
                facts[key] = True
            elif value.casefold() in {"no", "denied"}:
                facts[key] = False
            else:
                raise ValueError("Manager approval must be yes/no or approved/denied")
            currencies[key] = None
        else:
            facts[key] = value
            currencies[key] = None
    return facts, currencies


def normalize_replay_value(field: str, value: Any, currency: str | None) -> tuple[Any, str | None]:
    if field not in STRUCTURED_FIELDS:
        raise ValueError("This claim field cannot be replayed")
    if field in {"vendor", "invoice_id", "category", "date", "payment_status"} and not isinstance(value, str):
        raise ValueError("This field must be text")
    normalized, currencies = normalize_structured_facts(
        StructuredEvidence(facts={field: value}, currency=currency))
    result = normalized[field]
    if field in {"vendor", "invoice_id", "category"} and not isinstance(result, str):
        raise ValueError("This field must be text")
    if field == "payment_status":
        result = result.casefold()
        if result not in {"paid", "unpaid", "pending"}:
            raise ValueError("Payment status must be paid, unpaid, or pending")
    if field == "date":
        try:
            date.fromisoformat(result)
        except (TypeError, ValueError) as error:
            raise ValueError("Date must use YYYY-MM-DD format") from error
    return result, currencies[field]


class DemoLogin(BaseModel):
    username: str = Field(default="workspace", min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)

def ledger_add(kind: str, entity_id: str, payload: dict[str, Any], db: Session) -> str:
    # Serialize appenders until the surrounding transaction commits or rolls back.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(74628319)"))
    global_head = repositories.ledger_head(db)
    prev = global_head["event_hash"] if global_head else GENESIS
    sequence_no = (global_head["sequence_no"] if global_head else 0) + 1
    ledger_record, digest = build_ledger_record(prev, sequence_no, kind, entity_id, payload)
    organization_id = tenant_context.get()
    organization_head = repositories.organization_ledger_head(db, organization_id)
    organization_previous_hash = (organization_head["event_hash"]
                                  if organization_head else GENESIS_HASH)
    organization_sequence_no = (organization_head["sequence_no"] if organization_head else 0) + 1
    _, organization_digest = build_organization_ledger_record(
        organization_previous_hash, organization_sequence_no, organization_id,
        kind, entity_id, ledger_record)
    event = {"sequence_no": sequence_no, "event_type": kind, "entity_id": entity_id,
             "payload": ledger_record, "previous_hash": prev, "event_hash": digest,
             "organization_id": organization_id,
             "organization_sequence_no": organization_sequence_no,
             "organization_previous_hash": organization_previous_hash,
             "organization_event_hash": organization_digest}
    repositories.append_ledger(db, event)
    return organization_digest

@app.get("/health")
def health():
    database_ready = check_database()
    storage_backend = os.getenv("OBJECT_STORAGE_BACKEND", "local").strip().casefold()
    try:
        storage_ready = get_storage().check()
    except Exception as error:
        storage_ready = False
        log_event(logging.WARNING, "health.storage_unavailable", backend=storage_backend,
                  error_class=type(error).__name__)
    ready = database_ready and storage_ready
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ok" if ready else "degraded",
                 "storage": {"backend": storage_backend, "ready": storage_ready},
                 "database": "ready" if database_ready else "unavailable"},
    )


@app.post("/api/v1/auth/session")
def create_demo_session(body: DemoLogin):
    account = APP_USERS.get(body.username)
    if account is None or not secrets.compare_digest(body.password, account["password"]):
        raise HTTPException(401, "Invalid username or password")
    token = issue_session(account["username"], account["role"], account["organization_id"])
    return {"access_token": token, "token_type": "bearer", "expires_in": SESSION_TTL_SECONDS,
            "user": {"username": account["username"], "role": account["role"],
                     "organization_id": account["organization_id"]}}


@app.get("/api/v1/auth/me")
def current_user(request: Request):
    return request.state.actor

@app.post("/api/v1/cases")
def create_case(data: CaseCreate, request: Request):
    actor = request.state.actor
    cid = str(uuid.uuid4()); case = {"id": cid, "title": data.title, "claim_type": data.claim_type, "created_at": datetime.now(timezone.utc).isoformat(), "documents": [], "claims": [], "organization_id": actor["organization_id"], "created_by": actor["user_id"]}
    with SessionLocal() as db:
        repositories.save_case(db, case); ledger_add("CASE_CREATED", cid, {"case_id": cid, "claim_type": data.claim_type}, db)
    return case

class DuplicateCheck(BaseModel):
    hashes: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_hashes(self):
        if any(not re.fullmatch(r"[a-fA-F0-9]{64}", value) for value in self.hashes):
            raise ValueError("Each document hash must be a SHA-256 hex digest")
        self.hashes = list(dict.fromkeys(value.lower() for value in self.hashes))
        return self


@app.post("/api/v1/documents/duplicates")
def check_duplicate_documents(body: DuplicateCheck, request: Request):
    actor = request.state.actor
    with SessionLocal() as db:
        matches = repositories.duplicate_documents(db, body.hashes, actor["organization_id"],
                    actor["user_id"] if actor["role"] == "submitter" else None)
    return {"matches": matches, "limit": 50}


@app.post("/api/v1/cases/{case_id}/documents")
async def upload_document(case_id: str, request: Request, file: UploadFile = File(...),
                          source_id: str | None = Form(None),
                          duplicate_reason: str = Form("", max_length=1000)):
    with SessionLocal() as db: case = repositories.load_case(db, case_id)
    if case is None: raise HTTPException(404, "Case not found")
    with SessionLocal() as db:
        if source_id and db.scalar(select(EvidenceSource).where(
                EvidenceSource.id == source_id,
                EvidenceSource.organization_id == tenant_context.get())) is None:
            raise HTTPException(422, "Select a registered source")
    allowed = {"application/pdf", "image/png", "image/jpeg", "text/plain", "text/csv", "application/json"}
    if file.content_type not in allowed: raise HTTPException(415, "Unsupported file type")
    max_upload_bytes = MAX_UPLOAD_MB * 1024 * 1024
    data = await file.read(max_upload_bytes + 1)
    if len(data) > max_upload_bytes: raise HTTPException(413, f"File exceeds {MAX_UPLOAD_MB} MB limit")
    if file.content_type == "application/pdf" and not data.startswith(b"%PDF-"): raise HTTPException(415, "Invalid PDF signature")
    if file.content_type == "image/png" and not data.startswith(b"\x89PNG\r\n\x1a\n"): raise HTTPException(415, "Invalid PNG signature")
    if file.content_type == "image/jpeg" and not data.startswith(b"\xff\xd8\xff"): raise HTTPException(415, "Invalid JPEG signature")
    digest = hashlib.sha256(data).hexdigest()
    duplicate_reason = duplicate_reason.strip()
    actor = request.state.actor
    owner = actor["user_id"] if actor["role"] == "submitter" else None
    with SessionLocal() as db:
        matches = repositories.duplicate_documents(db, [digest], actor["organization_id"], owner)
    if matches and not duplicate_reason:
        raise HTTPException(409, {"message": "This exact document already exists. Open its case or give a reason to upload it again.",
                                  "matches": matches})
    try:
        pages, status = await run_in_threadpool(extract_pages, data, file.content_type)
    except DocumentParsingError as error:
        raise HTTPException(422, str(error)) from error
    did = str(uuid.uuid4()); name = Path(file.filename or "upload").name
    doc = {"id": did, "filename": name, "mime_type": file.content_type, "sha256": digest, "size": len(data), "page_count": len(pages), "extraction_status": status, "storage_key": f"{did}.bin"}
    claims = [claim for page, text in pages for claim in extract(text, did, name, page)]
    chunks = chunk_pages(pages)
    embeddings = await run_in_threadpool(embed_texts, [chunk["text"] for chunk in chunks])
    storage = get_storage()
    storage.put(doc["storage_key"], data, file.content_type)
    try:
        with SessionLocal() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                           {"key": f"document:{actor['organization_id']}:{digest}"})
            # Recheck under the write lock in case another upload won the race.
            matches = repositories.duplicate_documents(db, [digest], actor["organization_id"], owner)
            if matches and not duplicate_reason:
                raise HTTPException(409, {"message": "This exact document was just uploaded. Give a reason to upload it again.",
                                          "matches": matches})
            repositories.bind_evidence_source(db, did, source_id, tenant_context.get())
            repositories.save_document(db, case_id, doc); repositories.save_chunks(db, did, chunks, embeddings); repositories.save_claims(db, case_id, claims)
            repositories.sync_evidence_relations(db, case_id)
            ledger_add("DOCUMENT_UPLOADED", did, {"case_id": case_id, "sha256": digest, "filename": name,
                       "source_id": source_id, "duplicate_reason": duplicate_reason or None,
                       "duplicate_document_ids": [match["document_id"] for match in matches],
                       "uploaded_by": actor["user_id"]}, db)
    except Exception:
        try:
            storage.delete(doc["storage_key"])
        except Exception as cleanup_error:
            log_event(logging.ERROR, "evidence.storage_cleanup_failed", document_id=did,
                      error_class=type(cleanup_error).__name__)
        raise
    return {"document": doc, "claims": claims, "chunk_count": len(chunks), "embedding_status": "complete" if embeddings else "unavailable"}

@app.post("/api/v1/cases/{case_id}/structured-evidence")
def add_structured(case_id: str, body: StructuredEvidence):
    with SessionLocal() as db:
        if body.source_id and db.scalar(select(EvidenceSource).where(
                EvidenceSource.id == body.source_id,
                EvidenceSource.organization_id == tenant_context.get())) is None:
            raise HTTPException(422, "Select a registered source")
    try:
        facts, currencies = normalize_structured_facts(body)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    with SessionLocal() as db: case = repositories.load_case(db, case_id)
    if case is None: raise HTTPException(404, "Case not found")
    eid = str(uuid.uuid4())
    for key, value in facts.items(): case["claims"].append({"evidence_id": eid, "field_name": key, "value": value, "currency": currencies[key], "document_id": None, "text_span": body.source_name, "extraction_confidence": 1.0, "entity_key": "structured"})
    with SessionLocal() as db:
        repositories.bind_evidence_source(db, eid, body.source_id, tenant_context.get())
        repositories.save_claims(db, case_id, [x for x in case["claims"] if x["evidence_id"] == eid]); repositories.sync_evidence_relations(db, case_id); ledger_add("STRUCTURED_EVIDENCE_ADDED", eid, {"case_id": case_id, "source": body.source_name, "facts": facts, "currencies": currencies}, db)
    return {"evidence_id": eid}

@app.post("/api/v1/cases/{case_id}/analyze")
def analyze(case_id: str, request: Request):
    owner_user_id = request.state.actor["user_id"] if request.state.actor["role"] == "submitter" else None
    with SessionLocal() as db:
        source_case = repositories.load_case(db, case_id)
    if source_case is None:
        raise HTTPException(404, "Case not found")
    effective_date = datetime.fromisoformat(source_case["created_at"]).date()
    try:
        bundle = resolve_bundle(POLICY_DIR, effective_date)
    except LookupError:
        report = policy_unavailable_report(source_case)
        with SessionLocal() as db:
            report["ledger_event_hash"] = ledger_add("DECISION_RECORDED", report["decision_id"], report, db)
            repositories.save_decision(db, report)
            repositories.save_audit(db, report["decision_id"], report["audit"])
        return report
    try:
        state = run_decision(case_id, bundle, owner_user_id)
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
        "workflow_stage_timings_ms": state.get("stage_timings", []),
        "correlation_id": correlation_id_var.get(),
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
        "input_snapshot": create_snapshot(case, state["prior_invoices"], state.get("reliability", {})),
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


def policy_unavailable_report(case: dict[str, Any]) -> dict[str, Any]:
    """Build a fail-closed review report when no policy applies to the case date."""
    decision_id = str(uuid.uuid4())
    evidence_ids = list(dict.fromkeys(
        [claim["evidence_id"] for claim in case["claims"]]
        + [document["id"] for document in case["documents"]]
    ))
    reason = "No active policy bundle is available for the case date; human review is required."
    return {
        "decision_id": decision_id,
        "case_id": case["id"],
        "decision": "MANUAL_REVIEW",
        "proposed_decision": "MANUAL_REVIEW",
        "proposal": {"decision": "MANUAL_REVIEW", "rationale": reason,
                     "evidence_ids": evidence_ids, "proposal_source": "policy-unavailable-fallback-v1"},
        "workflow_stages": ["load_evidence", "resolve_policy_bundle", "decision_gate"],
        "workflow_stage_timings_ms": [],
        "correlation_id": correlation_id_var.get(),
        "trust_score": 0.0,
        "score_breakdown": {"score": 0.0, "components": {}, "weights": {},
                            "approve_threshold": 80.0, "version": "trust-score-v1",
                            "interpretation": "score unavailable; manual review required"},
        "reasons": [reason],
        "evidence_used": evidence_ids,
        "documents": [{"evidence_id": document["id"], "filename": document["filename"],
                       "sha256": document["sha256"], "extraction_status": document["extraction_status"]}
                      for document in case["documents"]],
        "claim_count": len(case["claims"]),
        "contradictions": [],
        "missing_evidence": [],
        "policy_checks": [],
        "audit": {"verdict": "INSUFFICIENT", "findings": [reason],
                  "reconstructed_decision": "MANUAL_REVIEW", "cited_evidence_ids": [],
                  "auditor_version": "independent-auditor-v1"},
        "workflow_errors": ["policy_bundle_unavailable"],
        "versions": {"workflow": WORKFLOW_VERSION, "policy_bundle": "unavailable",
                     "policy_hash": None, "extractor": "regex-v1",
                     "proposal_provider": "deterministic", "proposal_model": "none"},
    }

@app.get("/api/v1/cases")
def list_cases(request: Request, limit: int = 25, offset: int = 0, q: str = "",
               review_status: Literal["OPEN", "IN_REVIEW", "RESOLVED"] | None = None):
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(422, "Limit must be between 1 and 100 and offset cannot be negative")
    q = q.strip()
    if len(q) > 200:
        raise HTTPException(422, "Case search must be 200 characters or fewer")
    with SessionLocal() as db:
        conditions = [CaseRow.organization_id == tenant_context.get()]
        if request.state.actor["role"] == "submitter":
            conditions.append(CaseRow.created_by == request.state.actor["user_id"])
        if q:
            conditions.append(func.lower(CaseRow.title).contains(q.lower(), autoescape=True))
        if review_status:
            conditions.append(CaseRow.review_status == review_status)
        total = db.scalar(select(func.count()).select_from(CaseRow).where(*conditions)) or 0
        cases = db.scalars(select(CaseRow).where(*conditions)
                           .order_by(CaseRow.created_at.desc(), CaseRow.id.desc())
                           .limit(limit).offset(offset)).all()
        case_ids = [case.id for case in cases]
        decisions = db.scalars(select(DecisionRow).where(
            DecisionRow.case_id.in_(case_ids),
            ~select(ReplayRow.id).where(ReplayRow.result_decision_id == DecisionRow.id).exists())
            .order_by(DecisionRow.created_at.desc(), DecisionRow.id.desc())).all() if case_ids else []
    latest = {}
    for decision in decisions:
        latest.setdefault(decision.case_id, decision)
    return {"total": total, "items": [{
        "case_id": case.id, "case_title": case.title, "created_at": case.created_at.isoformat(),
        "review_status": case.review_status,
        "latest_decision": ({"decision_id": latest[case.id].id,
                             "decision": latest[case.id].decision,
                             "trust_score": latest[case.id].trust_score,
                             "created_at": latest[case.id].created_at.isoformat()}
                            if case.id in latest else None),
    } for case in cases]}

@app.get("/api/v1/cases/{case_id}")
def get_case(case_id: str):
    with SessionLocal() as db: case = repositories.load_case(db, case_id)
    if case is None: raise HTTPException(404, "Case not found")
    return case


@app.get("/api/v1/reviews/queue")
def review_queue():
    """Return the latest decision for each case, ranked by recorded review risk."""
    latest_decisions = select(
        DecisionRow.id.label("decision_id"),
        func.row_number().over(
            partition_by=DecisionRow.case_id,
            order_by=(DecisionRow.created_at.desc(), DecisionRow.id.desc()),
        ).label("position"),
    ).where(
        ~select(ReplayRow.id).where(ReplayRow.result_decision_id == DecisionRow.id).exists(),
    ).subquery()
    with SessionLocal() as db:
        rows = db.execute(
            select(DecisionRow, CaseRow)
            .join(latest_decisions, DecisionRow.id == latest_decisions.c.decision_id)
            .join(CaseRow, CaseRow.id == DecisionRow.case_id)
            .where(latest_decisions.c.position == 1,
                   CaseRow.organization_id == tenant_context.get())
        ).all()

    items = []
    for decision_row, case_row in rows:
        report = decision_row.report_json or {}
        priority = calculate_review_priority(decision_row.decision, decision_row.trust_score, report)
        items.append({
            "case_id": case_row.id,
            "case_title": case_row.title,
            "decision_id": decision_row.id,
            "decision": decision_row.decision,
            "trust_score": decision_row.trust_score,
            "created_at": decision_row.created_at.isoformat(),
            "review_status": case_row.review_status,
            "assigned_to": case_row.assigned_to,
            "review_note": case_row.review_note,
            "review_updated_at": case_row.review_updated_at.isoformat(),
            "contradictions": [
                {"type": item.get("type", "conflict"),
                 "severity": item.get("severity", "unknown"),
                 "status": item.get("status", "open"),
                 "rationale": item.get("rationale", "")}
                for item in report.get("contradictions", []) if isinstance(item, dict)
            ],
            **priority,
        })
    items.sort(key=lambda item: (-item["priority_score"], item["review_updated_at"], item["case_id"]))
    counts = {status: sum(item["review_status"] == status for item in items)
              for status in ("OPEN", "IN_REVIEW", "RESOLVED")}
    return {"items": items, "total": len(items), "status_counts": counts}


@app.post("/api/v1/cases/{case_id}/review")
def update_case_review(case_id: str, body: ReviewUpdate):
    with SessionLocal() as db:
        case = db.get(CaseRow, case_id)
        if case is None:
            raise HTTPException(404, "Case not found")
        previous = {"status": case.review_status, "assigned_to": case.assigned_to,
                    "note": case.review_note}
        changed = (case.review_status != body.status or case.assigned_to != body.assigned_to
                   or case.review_note != body.note)
        if changed:
            case.review_status = body.status
            case.assigned_to = body.assigned_to
            case.review_note = body.note
            case.review_updated_at = datetime.now(timezone.utc)
            ledger_add("REVIEW_QUEUE_UPDATED", case_id, {
                "case_id": case_id,
                "previous": previous,
                "review_status": case.review_status,
                "assigned_to": case.assigned_to,
                "review_note": case.review_note,
            }, db)
        return {"case_id": case.id, "review_status": case.review_status,
                "assigned_to": case.assigned_to, "review_note": case.review_note,
                "review_updated_at": case.review_updated_at.isoformat(), "changed": changed}

@app.get("/api/v1/cases/{case_id}/evidence")
def get_evidence(case_id: str):
    case = get_case(case_id)
    with SessionLocal() as db:
        chunks = repositories.load_chunks(db, case_id)
        entities = repositories.load_entities(db, case_id)
    return {"documents": case["documents"], "chunks": chunks, "claims": case["claims"], "entities": entities}

@app.get("/api/v1/cases/{case_id}/documents/{document_id}/original")
def get_original_document(case_id: str, document_id: str):
    with SessionLocal() as db:
        document = db.scalar(select(DocumentRow).where(
            DocumentRow.id == document_id, DocumentRow.case_id == case_id))
        if document is None:
            raise HTTPException(404, "Document not found in this case")
        storage_key, mime_type = document.storage_key, document.mime_type
    try:
        data = get_storage().get(storage_key)
    except FileNotFoundError as error:
        raise HTTPException(404, "Original document is unavailable") from error
    return Response(data, media_type=mime_type, headers={"Cache-Control": "no-store"})

@app.get("/api/v1/cases/{case_id}/documents/{document_id}/pages/{page_number}")
def get_document_page(case_id: str, document_id: str, page_number: int):
    original = get_original_document(case_id, document_id)
    if original.media_type != "application/pdf":
        raise HTTPException(415, "Page preview is available for PDFs only")
    try:
        with fitz.open(stream=original.body, filetype="pdf") as document:
            if page_number < 1 or page_number > len(document):
                raise HTTPException(404, "Page not found")
            page = document[page_number - 1]
            if page.rect.width * page.rect.height * 1.25**2 > 20_000_000:
                raise HTTPException(413, "Page is too large to preview")
            image = page.get_pixmap(matrix=fitz.Matrix(1.25, 1.25), alpha=False).tobytes("png")
    except (fitz.FileDataError, fitz.EmptyFileError) as error:
        raise HTTPException(422, "PDF preview could not be rendered") from error
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})

@app.post("/api/v1/cases/{case_id}/claims/{claim_id}/verification")
def update_claim_verification(case_id: str, claim_id: str, body: ClaimVerificationRequest):
    with SessionLocal() as db:
        claim = db.scalar(select(ClaimRow).where(ClaimRow.case_id == case_id, ClaimRow.id == claim_id))
        if claim is None:
            raise HTTPException(404, "Claim not found in this case")
        if (body.status == "verified" and claim.source_locator_json.get("correction_note")
                and not body.note.strip()):
            raise HTTPException(422, "Explain how the corrected value was checked against the source")
        updated = repositories.update_claim_verification(db, case_id, claim_id, body.status)
        ledger_add("CLAIM_VERIFICATION_RECORDED", claim_id, {
            "case_id": case_id,
            "evidence_id": updated["evidence_id"],
            "verification_status": body.status,
            "review_note": body.note.strip(),
        }, db)
    return updated

@app.post("/api/v1/cases/{case_id}/claims/{claim_id}/correction")
def correct_claim(case_id: str, claim_id: str, body: ClaimCorrectionRequest, request: Request):
    with SessionLocal() as db:
        claim = db.scalar(select(ClaimRow).join(CaseRow, CaseRow.id == ClaimRow.case_id).where(
            ClaimRow.case_id == case_id, ClaimRow.id == claim_id,
            CaseRow.organization_id == tenant_context.get()))
        if claim is None:
            raise HTTPException(404, "Claim not found in this case")
        try:
            value, currency = normalize_replay_value(
                claim.field_name, body.value, claim.source_locator_json.get("currency"))
        except (ValueError, TypeError) as error:
            raise HTTPException(422, f"Invalid {claim.field_name} correction: {error}") from error
        original_value = claim.normalized_value_json.get("value")
        if value == original_value:
            raise HTTPException(422, "Corrected value must differ from the current value")
        claim.normalized_value_json = {"value": value}
        claim.verification_status = "unverified"
        locator = dict(claim.source_locator_json)
        locator.setdefault("extracted_value", original_value)
        locator["correction_note"] = body.note.strip()
        locator["corrected_by"] = request.state.actor["user_id"]
        locator["currency"] = currency
        claim.source_locator_json = locator
        db.flush()
        ledger_add("CLAIM_CORRECTED", claim_id, {
            "case_id": case_id, "evidence_id": locator.get("evidence_id", claim_id),
            "field_name": claim.field_name, "previous_value": original_value,
            "extracted_value": locator["extracted_value"], "corrected_value": value,
            "corrected_by": request.state.actor["user_id"],
            "verification_status": "unverified", "review_note": body.note.strip(),
        }, db)
        result = {"claim_id": claim.id, "case_id": case_id, "field_name": claim.field_name,
                  "value": value, "extracted_value": locator["extracted_value"],
                  "correction_note": locator["correction_note"],
                  "verification_status": claim.verification_status}
    return result

@app.post("/api/v1/cases/{case_id}/claims")
def add_missing_claim(case_id: str, body: MissingClaimRequest, request: Request):
    with SessionLocal() as db:
        document = db.scalar(select(DocumentRow).join(CaseRow, CaseRow.id == DocumentRow.case_id).where(
            DocumentRow.id == body.document_id, DocumentRow.case_id == case_id,
            CaseRow.organization_id == tenant_context.get()))
        if document is None or body.page > (document.page_count or 1):
            raise HTTPException(404, "Source document or page not found in this case")
        if db.scalar(select(ClaimRow.id).where(ClaimRow.case_id == case_id,
                                                ClaimRow.field_name == body.field_name)) is not None:
            raise HTTPException(409, "A claim for this field already exists; correct that claim instead")
        try:
            value, currency = normalize_replay_value(body.field_name, body.value, None)
        except (ValueError, TypeError) as error:
            raise HTTPException(422, f"Invalid {body.field_name}: {error}") from error
        claim_id = str(uuid.uuid4())
        note = body.note.strip()
        if not note:
            raise HTTPException(422, "Explain where the value appears in the source")
        db.add(ClaimRow(id=claim_id, case_id=case_id, document_id=document.id,
                        field_name=body.field_name, normalized_value_json={"value": value},
                        raw_text="", source_locator_json={"evidence_id": document.id,
                        "page": body.page, "currency": currency, "correction_note": note,
                        "corrected_by": request.state.actor["user_id"]},
                        extraction_confidence=0.0, verification_status="unverified"))
        db.flush()
        ledger_add("MISSING_CLAIM_ADDED", claim_id, {"case_id": case_id,
            "evidence_id": document.id, "page": body.page, "field_name": body.field_name,
            "value": value, "currency": currency, "review_note": note,
            "added_by": request.state.actor["user_id"], "verification_status": "unverified"}, db)
        return {"claim_id": claim_id, "case_id": case_id, "field_name": body.field_name,
                "value": value, "currency": currency, "evidence_id": document.id,
                "document_id": document.id, "page": body.page,
                "correction_note": note, "verification_status": "unverified"}

@app.get("/api/v1/cases/{case_id}/retrieve")
def retrieve(case_id: str, q: str, request: Request, limit: int = 8,
             mode: Literal["auto", "lexical"] = "auto"):
    q = q.strip()
    if not 1 <= len(q) <= 500 or not 1 <= limit <= 25: raise HTTPException(422, "Invalid query or limit")
    with SessionLocal() as db:
        if not repositories.case_exists(db, case_id): raise HTTPException(404, "Case not found")
        lexical = repositories.lexical_retrieve(db, case_id, q, limit)
        vector = embed_texts([q]) if mode == "auto" else None
        semantic = repositories.semantic_retrieve(db, case_id, vector[0], limit) if vector else []
        actor = request.state.actor
        owner_user_id = actor["user_id"] if actor["role"] == "submitter" else None
        related_ids = repositories.related_case_ids(db, case_id, owner_user_id)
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
    case = get_case(case_id)
    with SessionLocal() as db:
        chunks = repositories.load_chunks(db, case_id)
        entities = repositories.load_entities(db, case_id)
        relations = repositories.load_relations(db, case_id)
        decision_rows = db.scalars(select(DecisionRow).where(DecisionRow.case_id == case_id).order_by(DecisionRow.created_at)).all()
        decision_ids = [row.id for row in decision_rows]
        if decision_ids:
            audit_rows = db.scalars(select(AuditRow).where(AuditRow.decision_id.in_(decision_ids))).all()
            outcome_rows = db.scalars(select(OutcomeRow).where(OutcomeRow.decision_id.in_(decision_ids))).all()
            attribution_rows = db.scalars(select(AttributionRow).where(AttributionRow.decision_id.in_(decision_ids))).all()
            replay_rows = db.scalars(select(ReplayRow).where(ReplayRow.original_decision_id.in_(decision_ids))).all()
        else:
            audit_rows, outcome_rows, attribution_rows, replay_rows = [], [], [], []

    decisions = [{"id": row.id, "decision": row.decision, "trust_score": row.trust_score,
                  "report_json": row.report_json} for row in decision_rows]
    audits = [{"id": row.id, "decision_id": row.decision_id, "verdict": row.verdict,
               "findings": row.findings_json, "cited_evidence_ids": row.cited_evidence_ids_json,
               "auditor_version": row.auditor_version} for row in audit_rows]
    outcomes = [{"id": row.id, "decision_id": row.decision_id,
                 "verified_decision": row.verified_decision, "verified_by": row.verified_by,
                 "verification_note": row.verification_note, "evidence": row.evidence_json,
                 "received_at": row.received_at.isoformat()} for row in outcome_rows]
    attributions = [{"id": row.id, "decision_id": row.decision_id, "category": row.category,
                    "contributors": row.contributors_json, "confidence": row.confidence,
                    "rationale": row.rationale} for row in attribution_rows]
    replays = [{"id": row.id, "original_decision_id": row.original_decision_id,
                "result_decision_id": row.result_decision_id, "overrides": row.overrides_json,
                "change_detected": row.change_detected, "created_at": row.created_at.isoformat()}
               for row in replay_rows]
    rules = [{"key": rule.key} for rule in DEMO_POLICY.rules]
    return build_case_graph(case, chunks, entities, relations, rules, decisions,
                            audits, outcomes, attributions, replays)


@app.get("/api/v1/cases/{case_id}/timeline")
def case_timeline(case_id: str):
    case = get_case(case_id)
    with SessionLocal() as db:
        case_row = db.get(CaseRow, case_id)
        documents = db.scalars(select(DocumentRow).where(DocumentRow.case_id == case_id)).all()
        decisions = db.scalars(select(DecisionRow).where(DecisionRow.case_id == case_id).order_by(DecisionRow.created_at)).all()
        decision_ids = [row.id for row in decisions]
        if decision_ids:
            outcomes = db.scalars(select(OutcomeRow).where(OutcomeRow.decision_id.in_(decision_ids))).all()
            attributions = db.scalars(select(AttributionRow).where(AttributionRow.decision_id.in_(decision_ids))).all()
            replays = db.scalars(select(ReplayRow).where(ReplayRow.original_decision_id.in_(decision_ids))).all()
        else:
            outcomes, attributions, replays = [], [], []
        event_ids = {case_id, *(item["id"] for item in case["documents"]),
                     *(item["claim_id"] for item in case["claims"]),
                     *(item["evidence_id"] for item in case["claims"]), *decision_ids,
                     *(row.id for row in outcomes), *(row.id for row in attributions),
                     *(row.id for row in replays)}
        ledger_rows = db.scalars(select(LedgerEventRow).where(LedgerEventRow.entity_id.in_(event_ids))).all() if event_ids else []
    events: list[dict[str, Any]] = []

    def add_event(event_id: str, occurred_at: str | None, kind: str, label: str,
                  details: str | None = None, entity_id: str | None = None):
        if occurred_at:
            events.append({"id": event_id, "occurred_at": occurred_at, "kind": kind,
                           "label": label, "details": details, "entity_id": entity_id})

    add_event(f"case-{case_id}", case_row.created_at.isoformat() if case_row else None,
              "case", "Case created", case["title"], case_id)
    for document in documents:
        add_event(f"document-{document.id}", document.created_at.isoformat(), "document",
                  "Evidence uploaded", document.filename, document.id)
    ledger_by_entity: dict[str, list[Any]] = {}
    for ledger_row in ledger_rows:
        ledger_by_entity.setdefault(ledger_row.entity_id, []).append(ledger_row)
        add_event(f"ledger-{ledger_row.organization_sequence_no}", ledger_row.created_at.isoformat(), "ledger",
                  ledger_row.event_type.replace("_", " ").title(),
                  f"Sequence {ledger_row.organization_sequence_no} · {ledger_row.organization_event_hash[:12]}", ledger_row.entity_id)
    for decision_row in decisions:
        report = decision_row.report_json
        timings = report.get("workflow_stage_timings_ms", [])
        timing_by_stage = {item.get("stage"): item for item in timings}
        for item in timings:
            add_event(f"stage-{decision_row.id}-{item.get('stage')}", item.get("started_at"),
                      "workflow", item.get("stage", "Workflow stage").replace("_", " ").title(),
                      f"{item.get('duration_ms', 0):g} ms", decision_row.id)
        validation_at = timing_by_stage.get("validate", {}).get("started_at")
        for index, check in enumerate(report.get("policy_checks", [])):
            add_event(f"policy-{decision_row.id}-{index}", validation_at, "policy",
                      f"{check['policy']}: {check['status']}", check.get("explanation"), decision_row.id)
        add_event(f"decision-{decision_row.id}", decision_row.created_at.isoformat(), "decision",
                  f"Decision recorded: {decision_row.decision}",
                  f"Trust score {decision_row.trust_score:g} / 100", decision_row.id)
    for outcome in outcomes:
        add_event(f"outcome-{outcome.id}", outcome.received_at.isoformat(), "outcome",
                  f"Outcome verified: {outcome.verified_decision}", outcome.verification_note, outcome.id)
    for attribution in attributions:
        timestamp = next((row.created_at.isoformat() for row in ledger_by_entity.get(attribution.id, [])
                          if row.event_type == "ERROR_ATTRIBUTED"), None)
        add_event(f"attribution-{attribution.id}", timestamp, "attribution",
                  f"Error attributed: {attribution.category}", attribution.rationale, attribution.id)
    for replay in replays:
        add_event(f"replay-{replay.id}", replay.created_at.isoformat(), "replay",
                  "Counterfactual replay recorded",
                  "Decision changed" if replay.change_detected else "Decision unchanged", replay.id)
    events.sort(key=lambda item: (item["occurred_at"], item["id"]))
    return {"case_id": case_id, "events": events}

@app.get("/api/v1/decisions/{decision_id}")
def decision(decision_id: str):
    with SessionLocal() as db: row = db.get(DecisionRow, decision_id)
    if row is None: raise HTTPException(404,"Decision not found")
    return row.report_json

@app.get("/api/v1/decisions")
def list_decisions(request: Request, decision: str | None = None, case_id: str | None = None,
                   limit: int = 25, offset: int = 0):
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(422, "Limit must be between 1 and 100 and offset cannot be negative")
    if decision is not None and decision not in {"APPROVE", "REJECT", "MANUAL_REVIEW"}:
        raise HTTPException(422, "Decision filter must be APPROVE, REJECT, or MANUAL_REVIEW")
    conditions = [CaseRow.organization_id == tenant_context.get(),
                  ~select(ReplayRow.id).where(ReplayRow.result_decision_id == DecisionRow.id).exists()]
    if request.state.actor["role"] == "submitter":
        conditions.append(CaseRow.created_by == request.state.actor["user_id"])
    if decision is not None:
        conditions.append(DecisionRow.decision == decision)
    if case_id is not None:
        conditions.append(DecisionRow.case_id == case_id)
    with SessionLocal() as db:
        base = select(DecisionRow, CaseRow.title).join(CaseRow, CaseRow.id == DecisionRow.case_id).where(*conditions)
        total = db.scalar(select(func.count()).select_from(DecisionRow).join(
            CaseRow, CaseRow.id == DecisionRow.case_id).where(*conditions)) or 0
        rows = db.execute(base.order_by(DecisionRow.created_at.desc(), DecisionRow.id.desc())
                          .limit(limit).offset(offset)).all()
    items = [{"decision_id": row.id, "case_id": row.case_id, "case_title": title,
              "decision": row.decision, "trust_score": row.trust_score,
              "created_at": row.created_at.isoformat()} for row, title in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}

@app.get("/api/v1/decisions/{decision_id}/export")
def export(decision_id: str): return decision(decision_id)


@app.get("/api/v1/decisions/{decision_id}/passport", response_class=HTMLResponse)
def decision_passport(decision_id: str):
    """Download a self-contained, printable decision explanation for an authenticated reviewer."""
    report = decision(decision_id)
    snapshot_case = (report.get("input_snapshot", {}).get("payload", {}).get("case", {}))
    claims = snapshot_case.get("claims", [])
    documents = report.get("documents", [])
    esc = html.escape
    claim_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            esc(str(item.get("field_name", ""))), esc(str(item.get("value", ""))),
            esc(str(item.get("evidence_id", ""))), esc(str(item.get("page", "—"))),
            esc(str(item.get("text_span", "")))) for item in claims)
    document_rows = "".join(
        "<tr><td>{}</td><td><code>{}</code></td><td>{}</td></tr>".format(
            esc(str(item.get("filename", ""))), esc(str(item.get("sha256", ""))),
            esc(str(item.get("extraction_status", "unknown")))) for item in documents)
    check_rows = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            esc(str(item.get("policy", ""))), esc(str(item.get("status", ""))),
            esc(str(item.get("action", ""))), esc(str(item.get("explanation", ""))))
        for item in report.get("policy_checks", []))
    stage_rows = "".join(
        "<li><strong>{}</strong> — {} ms ({})</li>".format(
            esc(str(item.get("stage", ""))), esc(str(item.get("duration_ms", "—"))),
            esc(str(item.get("status", "completed"))))
        for item in report.get("workflow_stage_timings_ms", []))
    audit = report.get("audit", {})
    score = report.get("score_breakdown", {})
    provider = report.get("versions", {})
    score_rows = "".join("<li>{}: {} / 100</li>".format(esc(key.replace("_", " ")),
                       esc(str(round(float(value) * 100))))
                       for key, value in score.get("components", {}).items())
    findings = "".join("<li>{}</li>".format(esc(str(item))) for item in audit.get("findings", []))
    reasons = "".join("<li>{}</li>".format(esc(str(item))) for item in report.get("reasons", []))
    conflicts = "".join("<li>{}</li>".format(esc(str(item.get("rationale", item))))
                         for item in report.get("contradictions", [])) or "<li>None recorded</li>"
    body = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Decision passport · {esc(decision_id)}</title>
<style>body{{font:15px system-ui,sans-serif;max-width:980px;margin:36px auto;padding:0 22px;color:#172c2d}}h1,h2{{font-family:system-ui}}h1{{font-size:28px}}h2{{margin-top:28px;border-bottom:1px solid #dce5e1;padding-bottom:8px}}.result{{display:inline-block;padding:8px 12px;border-radius:6px;background:#e8f3ee;font-weight:800}}.meta{{color:#61716c;font-size:13px}}table{{width:100%;border-collapse:collapse;margin:12px 0}}th,td{{padding:9px;border-bottom:1px solid #e5ebe7;text-align:left;vertical-align:top;overflow-wrap:anywhere}}th{{background:#f5f8f6}}code{{font-size:12px;overflow-wrap:anywhere}}blockquote{{margin:0;white-space:pre-wrap;color:#53625e;font-size:13px}}.notice{{padding:12px;background:#f7faf8;border-left:3px solid #176b53}}@media print{{body{{margin:0;max-width:none}}.no-print{{display:none}}tr{{break-inside:avoid}}}}</style></head><body>
<p class="meta">TRUSTCHAIN AI · DECISION PASSPORT · Generated {esc(datetime.now(timezone.utc).isoformat())}</p><h1>{esc(str(snapshot_case.get("title", "Expense decision")))}</h1>
<p class="result">{esc(str(report.get("decision", "MANUAL_REVIEW")).replace("_", " "))}</p><p class="meta">Decision {esc(decision_id)} · Case {esc(str(report.get("case_id", "")))} · Score {esc(str(report.get("trust_score", "—")))} / 100 (heuristic; not a probability)</p>
<p class="notice">{esc(" ".join(report.get("reasons", [])))}</p><h2>Audit and model route</h2><p>Independent audit: <strong>{esc(str(audit.get("verdict", "unknown")))}</strong>. Proposal provider: {esc(str(provider.get("proposal_provider", "deterministic")))}; model: {esc(str(provider.get("proposal_model", "none")))}.</p><ul>{findings}</ul><h2>Confidence components</h2><ul>{score_rows}</ul><p>Approval threshold: {esc(str(score.get("approve_threshold", "—")))}. Interpretation: heuristic score, not calibrated probability.</p>
<h2>Evidence claims and source excerpts</h2><table><thead><tr><th>Fact</th><th>Value</th><th>Evidence ID</th><th>Page</th><th>Excerpt</th></tr></thead><tbody>{claim_rows or '<tr><td colspan="5">No extracted claims</td></tr>'}</tbody></table>
<h2>Documents and integrity hashes</h2><table><thead><tr><th>Document</th><th>SHA-256</th><th>Extraction</th></tr></thead><tbody>{document_rows or '<tr><td colspan="3">No documents</td></tr>'}</tbody></table>
<h2>Policy checks</h2><table><thead><tr><th>Policy</th><th>Status</th><th>Action</th><th>Explanation</th></tr></thead><tbody>{check_rows or '<tr><td colspan="4">No checks recorded</td></tr>'}</tbody></table>
<h2>Conflicts and missing evidence</h2><ul>{conflicts}</ul><p>Missing evidence: {esc(", ".join(report.get("missing_evidence", [])) or "None recorded")}</p><h2>Decision reasons</h2><ul>{reasons}</ul>
<h2>Workflow trace</h2><ol>{stage_rows or "<li>Stage timing was not recorded for this decision.</li>"}</ol><p>Policy hash: <code>{esc(str(provider.get("policy_hash", "")))}</code><br>Ledger event hash: <code>{esc(str(report.get("ledger_event_hash", "")))}</code><br>Input snapshot hash: <code>{esc(str(report.get("input_snapshot", {}).get("sha256", "")))}</code></p>
<p class="meta">This report reflects the saved decision snapshot. Verify the ledger in the TrustChain workspace for current chain integrity.</p></body></html>'''
    return HTMLResponse(body, headers={"Content-Disposition": f'attachment; filename="trustchain-passport-{decision_id}.html"'})

@app.get("/api/v1/decisions/{decision_id}/audit")
def get_audit(decision_id: str):
    report = decision(decision_id)
    return report["audit"]

@app.post("/api/v1/decisions/{decision_id}/feedback")
def submit_feedback(decision_id: str, body: FeedbackRequest, request: Request):
    with SessionLocal() as db:
        row = db.scalar(select(DecisionRow).where(DecisionRow.id == decision_id).with_for_update())
        if row is None:
            raise HTTPException(404, "Decision not found")
        if repositories.load_outcome(db, decision_id) is not None:
            raise HTTPException(409, "A verified outcome has already been recorded for this decision")
        if db.scalar(select(ReplayRow.id).where(ReplayRow.result_decision_id == decision_id).limit(1)):
            raise HTTPException(409, "Counterfactual replay results cannot receive operational feedback")
        known_evidence = set(row.report_json.get("evidence_used", []))
        if any(evidence_id not in known_evidence for evidence_id in body.evidence):
            raise HTTPException(422, "Feedback evidence must cite evidence used by the decision")
        outcome_id = str(uuid.uuid4())
        outcome = {
            "id": outcome_id,
            "decision_id": decision_id,
            "verified_decision": body.verified_decision,
            "verified_by": request.state.actor["user_id"],
            "verification_note": body.note.strip(),
            "evidence": body.evidence,
        }
        repositories.save_outcome(db, outcome)
        matches = body.verified_decision == row.decision
        reliability_updated = False
        new_evidence = []
        if matches and body.evidence:
            previous_outcomes = db.scalars(select(OutcomeRow).join(
                DecisionRow, DecisionRow.id == OutcomeRow.decision_id).where(
                DecisionRow.case_id == row.case_id, DecisionRow.id != decision_id,
                OutcomeRow.verified_decision == DecisionRow.decision)).all()
            already_credited = {evidence_id for previous in previous_outcomes
                                for evidence_id in previous.evidence_json}
            source_keys = repositories.evidence_source_keys(db, already_credited | set(body.evidence))
            credited_sources = {source_keys[evidence_id] for evidence_id in already_credited}
            for evidence_id in body.evidence:
                source_key = source_keys[evidence_id]
                if source_key not in credited_sources:
                    new_evidence.append(evidence_id)
                    credited_sources.add(source_key)
            if new_evidence:
                repositories.update_source_reliability(
                    db, new_evidence, is_failure=False,
                    reason=f"Source contribution verified by outcome for decision {decision_id}")
                reliability_updated = True
        ledger_add("OUTCOME_VERIFIED", outcome_id, {
            "decision_id": decision_id,
            "verified_decision": body.verified_decision,
            "matches_prediction": matches,
            "evidence": body.evidence,
            "reliability_updated": reliability_updated,
            "reliability_sources": new_evidence,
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
        row = db.scalar(select(DecisionRow).where(DecisionRow.id == decision_id).with_for_update())
        if row is None:
            raise HTTPException(404, "Decision not found")
        if db.scalar(select(ReplayRow.id).where(ReplayRow.result_decision_id == decision_id).limit(1)):
            raise HTTPException(409, "Counterfactual replay results cannot receive operational attribution")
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
                already_attributed = repositories.source_failure_contributors(db, row.case_id)
                keys = repositories.evidence_source_keys(db, set(contributors) | already_attributed)
                seen = {keys[item] for item in already_attributed}
                for contributor in contributors:
                    if keys[contributor] not in seen:
                        reliability_sources.append(contributor)
                        seen.add(keys[contributor])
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
        try:
            snapshot = load_snapshot(original_row.report_json)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        case = snapshot["case"]
        prior_invoices = snapshot["prior_invoices"]
        reliability = snapshot["reliability"]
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
        try:
            normalized_value, normalized_currency = normalize_replay_value(
                claim["field_name"], override.normalized_value_json["value"], claim.get("currency"))
        except (ValueError, TypeError) as error:
            raise HTTPException(422, f"Invalid {claim['field_name']} override: {error}") from error
        original_value = claim["value"]
        claim["value"] = normalized_value
        if claim["field_name"] in {"amount", "payment_amount"}:
            claim["currency"] = normalized_currency
        override_records.append({"claim_id": override.claim_id, "field_name": claim["field_name"],
                                 "original_value": original_value,
                                 "normalized_value_json": override.normalized_value_json})

    checks = evaluate(bundle, case["claims"])
    contradictions = detect(case["claims"], prior_invoices)
    missing = list(dict.fromkeys(field for check in checks for field in check["missing_evidence"]))
    processing_pending = any(doc["extraction_status"] != "complete" for doc in case["documents"])
    required_fields = {field for check in checks if check["status"] != "NOT_APPLICABLE"
                       for field in check.get("required_evidence", [])}
    unverified_required = any(claim["field_name"] in required_fields
                              and claim.get("verification_status") != "verified"
                              for claim in case["claims"])
    if any(check["action"] == "REJECT" for check in checks):
        proposed = "REJECT"
    elif (missing or contradictions or processing_pending or unverified_required
          or unverified_arabic_invoice_claims(case)
          or any(check["action"] == "MANUAL_REVIEW" for check in checks)):
        proposed = "MANUAL_REVIEW"
    else:
        proposed = "APPROVE"
    proposal = {"decision": proposed, "rationale": "Counterfactual proposal from overridden evidence snapshot.",
                "evidence_ids": list(dict.fromkeys([claim["evidence_id"] for claim in case["claims"]] + [doc["id"] for doc in case["documents"]])),
                "proposal_source": "deterministic-replay-v1"}
    audit = audit_proposal(case, bundle, proposal, checks, contradictions, prior_invoices)
    breakdown = calculate_score(case, bundle, checks, contradictions, audit, reliability)
    decision_value, reasons = decision_gate(case, checks, contradictions, audit, breakdown)
    document_evidence = [{"evidence_id": document["id"], "filename": document["filename"],
                          "sha256": document["sha256"], "extraction_status": document["extraction_status"]}
                         for document in case["documents"]]
    result_id = str(uuid.uuid4())
    replay_id = str(uuid.uuid4())
    changed = decision_value != original_row.decision
    report = {
        "decision_id": result_id, "case_id": original_row.case_id, "decision": decision_value,
        "proposed_decision": proposed, "proposal": proposal, "workflow_stages": ["load_snapshot", "apply_overrides", "validate", "propose", "independent_audit", "calculate_score", "decision_gate"],
        "trust_score": breakdown["score"], "score_breakdown": breakdown, "reasons": reasons,
        "evidence_used": proposal["evidence_ids"], "documents": document_evidence,
        "claim_count": len(case["claims"]), "contradictions": contradictions,
        "missing_evidence": missing, "policy_checks": checks, "audit": audit,
        "input_snapshot": create_snapshot(case, prior_invoices, reliability),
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
    with SessionLocal() as db:
        events = repositories.read_organization_ledger(db, tenant_context.get())
    return verify_organization_ledger_events(events)

@app.get("/api/v1/ledger/events")
def get_ledger_events(limit: int = 50, offset: int = 0):
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(422, "Limit must be between 1 and 100 and offset cannot be negative")
    with SessionLocal() as db:
        organization_id = tenant_context.get()
        events = repositories.read_ledger_page(db, limit, offset, organization_id)
        total = repositories.ledger_tip(db, organization_id)
    return {"events": events, "total": total, "integrity": verify_ledger()}

@app.get("/api/v1/dashboard/metrics")
def metrics(request: Request):
    with SessionLocal() as db:
        organization_id = tenant_context.get()
        conditions = [CaseRow.organization_id == organization_id]
        if request.state.actor["role"] == "submitter":
            conditions.append(CaseRow.created_by == request.state.actor["user_id"])
        reports = db.scalars(select(DecisionRow).join(CaseRow, CaseRow.id == DecisionRow.case_id)
                             .where(*conditions, ~select(ReplayRow.id).where(
                                 ReplayRow.result_decision_id == DecisionRow.id).exists())
                             .order_by(DecisionRow.created_at.desc())).all()
        decision_ids = [row.id for row in reports]
        outcomes = db.scalars(select(OutcomeRow).where(OutcomeRow.decision_id.in_(decision_ids))).all() if decision_ids else []
        recent = reports[:10]
        case_ids = {row.case_id for row in recent}
        cases = db.scalars(select(CaseRow).where(CaseRow.id.in_(case_ids))).all() if case_ids else []
        case_titles = {row.id: row.title for row in cases}
        report_data = [{"id": row.id, "case_id": row.case_id, "decision": row.decision,
                        "trust_score": row.trust_score, "report_json": row.report_json,
                        "created_at": row.created_at.isoformat()} for row in reports]
        outcome_data = [{"decision_id": row.decision_id, "verified_decision": row.verified_decision}
                        for row in outcomes]
    return build_dashboard_metrics(report_data, outcome_data, case_titles, verify_ledger())


@app.get("/api/v1")
def api_catalog():
    endpoints = [{"method": "GET", "path": "/api/v1", "authentication": "public"}]
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/v1/"):
            continue
        for method in sorted(getattr(route, "methods", set()) or set()):
            if method in {"HEAD", "OPTIONS"}:
                continue
            endpoints.append({"method": method, "path": path,
                              "authentication": "public" if path == "/api/v1/auth/session" else "bearer"})
    return {"name": app.title, "version": app.version, "authentication": "Bearer token from POST /api/v1/auth/session",
            "endpoints": sorted(endpoints, key=lambda item: (item["path"], item["method"]))}
