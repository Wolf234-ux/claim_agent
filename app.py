"""Web app + REST API for the claim agent.

Local:   CLAIM_AGENT_API_KEY=dev-key uvicorn app:app --reload   then open http://127.0.0.1:8000
Hosted:  see render.yaml (Render) and README.md.

Guardrails at the API layer:
  * Access key required on every claim request (X-API-Key header). No key configured = closed.
  * Per-client rate limit, so nobody can burn through the AI budget.
  * Strict input validation: known claim types, sane amounts and dates, size limits.
  * LLM mode only when an AI key is configured; otherwise rules mode only.
  * PDF upload: PDF only, 5 MB, 10 pages, text only; the file is never stored and nothing
    in it is executed. Extracted fields only pre-fill the form for a person to check.
  * Errors never expose internals. Security headers on every response.
"""

import hmac
import os
import re
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import List, Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from claim_agent import process_claim
from claim_agent.extract import extract_claim, pdf_to_text
from claim_agent.tools import REQUIRED_DOCS

STATIC = Path(__file__).resolve().parent / "static"
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "20"))
MAX_AMOUNT = 10_000_000
MAX_PDF_BYTES = 5 * 1024 * 1024  # 5 MB

app = FastAPI(title="Claim Automation Agent", version="1.1.0")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

ClaimType = Literal[tuple(REQUIRED_DOCS.keys())]  # only claim types the business knows
ID_RE = re.compile(r"^[A-Z0-9-]{3,32}$")
DOC_RE = re.compile(r"^[a-z_]{1,40}$")


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., max_length=32)
    policy_id: str = Field(..., max_length=32)
    claim_type: ClaimType
    incident_date: date
    amount: float = Field(..., gt=0, le=MAX_AMOUNT)
    documents: List[str] = Field(default_factory=list, max_length=20)
    description: str = Field("", max_length=2000)

    @field_validator("claim_id", "policy_id")
    @classmethod
    def _ids(cls, v: str) -> str:
        v = v.strip().upper()
        if not ID_RE.match(v):
            raise ValueError("use 3-32 characters: capital letters, digits and dashes")
        return v

    @field_validator("incident_date")
    @classmethod
    def _date(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("incident date cannot be in the future")
        if v.year < 2000:
            raise ValueError("incident date is too old")
        return v

    @field_validator("documents")
    @classmethod
    def _docs(cls, v: List[str]) -> List[str]:
        v = [d.strip().lower() for d in v]
        if any(not DOC_RE.match(d) for d in v):
            raise ValueError("document names use lowercase letters and underscores only")
        return v

    def to_agent(self) -> dict:
        d = self.model_dump()
        d["incident_date"] = self.incident_date.isoformat()
        return d


# ---------- access key ----------
def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = os.getenv("CLAIM_AGENT_API_KEY", "")
    if not expected:
        raise HTTPException(503, "Server is not configured with an access key yet.")
    if not x_api_key or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(401, "Missing or wrong access key.")


# ---------- rate limit (per client, sliding 60 s window) ----------
_hits: dict = defaultdict(deque)


def rate_limit(request: Request) -> None:
    fwd = request.headers.get("x-forwarded-for", "")
    client = fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")
    now = time.monotonic()
    q = _hits[client]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, "Too many requests. Wait a minute and try again.")
    q.append(now)


def llm_available() -> bool:
    if os.getenv("CLAIM_AGENT_PROVIDER", "anthropic").lower() == "bedrock":
        return bool(os.getenv("AWS_REGION"))
    return bool(os.getenv("ANTHROPIC_API_KEY"))


# ---------- security headers ----------
@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Nothing was decided."})


# ---------- routes ----------
@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "llm_available": llm_available()}


@app.post("/claims", dependencies=[Depends(rate_limit), Depends(require_api_key)])
def submit_claim(claim: Claim, mode: Literal["rules", "llm"] = "rules"):
    if mode == "llm" and not llm_available():
        raise HTTPException(400, "AI mode is not set up on this server. Use rules mode.")
    result = process_claim(claim.to_agent(), mode=mode)
    result["notice"] = ("Demo data only. Decisions are recommendations. Large payouts, fraud flags "
                        "and unclear cases go to a human.")
    return result


@app.post("/claims/extract", dependencies=[Depends(rate_limit), Depends(require_api_key)])
async def extract_from_pdf(file: UploadFile = File(...)):
    data = await file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF is too large (max 5 MB).")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "That file is not a PDF.")
    try:
        text = pdf_to_text(data)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(422, "Could not read this PDF. Try another copy.")
    fields = extract_claim(text)
    return {"fields": fields, "text_preview": text[:1500],
            "notice": "Read from the PDF. Check every field before processing the claim."}
