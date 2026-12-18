"""Read a claim form PDF and pull out the claim fields.

The PDF is only READ as text: nothing in it is executed or followed. Everything found is
treated as untrusted and shown to the user to check before the claim is processed.
Fields that can't be found are left empty and listed in `missing`.
"""

import io
import re
from datetime import date, datetime

from pypdf import PdfReader

MAX_PAGES = 10
MAX_TEXT = 20000

CLAIM_TYPES = {
    "hospitalization": ["hospitalization", "hospitalisation", "hospitalized", "hospitalised", "admitted"],
    "surgery": ["surgery", "operation", "surgical"],
    "diagnostics": ["diagnostic", "test report", "lab test", "scan"],
    "accident": ["accident", "collision", "crash"],
    "theft": ["theft", "stolen"],
}

DOC_KEYWORDS = {
    "discharge_summary": ["discharge summary"],
    "hospital_bills": ["hospital bill", "hospital bills", "hospital invoice"],
    "test_reports": ["test report", "lab report"],
    "bills": ["bills", "invoice"],
    "fir_copy": ["fir copy", "fir", "first information report"],
    "repair_estimate": ["repair estimate", "garage estimate"],
    "photos": ["photos", "photographs"],
    "non_traceable_certificate": ["non-traceable", "non traceable", "untraced"],
    "rc_copy": ["rc copy", "registration certificate"],
    "id_proof": ["id proof", "aadhaar", "pan card", "identity proof"],
}

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y"]


def pdf_to_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("The PDF is password-protected. Upload an unlocked copy.")
    parts = []
    for page in reader.pages[:MAX_PAGES]:
        parts.append(page.extract_text() or "")
        if sum(len(p) for p in parts) > MAX_TEXT:
            break
    text = "\n".join(parts)[:MAX_TEXT]
    if not text.strip():
        raise ValueError("No text found in the PDF. A scanned image PDF can't be read yet.")
    return text


def _parse_date(s: str) -> str | None:
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s.strip().rstrip("."))
    for fmt in DATE_FORMATS:
        try:
            d = datetime.strptime(s, fmt).date()
            if date(2000, 1, 1) <= d <= date.today():
                return d.isoformat()
        except ValueError:
            continue
    return None


def _field(text: str, labels: str, value: str) -> str | None:
    m = re.search(rf"(?:{labels})\s*[:#\-]?\s*{value}", text, re.IGNORECASE)
    return m.group(1).strip() if m else None


def extract_claim(text: str) -> dict:
    low = text.lower()
    out: dict = {}

    cid = _field(text, r"claim\s*(?:id|no\.?|number|ref(?:erence)?)", r"([A-Z0-9][A-Z0-9-]{2,31})")
    pid = _field(text, r"policy\s*(?:id|no\.?|number)", r"([A-Z0-9][A-Z0-9-]{2,31})")
    if cid:
        out["claim_id"] = cid.upper()
    if pid:
        out["policy_id"] = pid.upper()

    ct = _field(text, r"claim\s*type|type\s*of\s*claim", r"([A-Za-z ]{3,30})")
    if ct:
        ct_low = ct.lower()
        for name, words in CLAIM_TYPES.items():
            if name in ct_low or any(w in ct_low for w in words):
                out["claim_type"] = name
                break
    if "claim_type" not in out:  # fall back to the first type mentioned anywhere
        hits = [(low.find(w), name) for name, words in CLAIM_TYPES.items() for w in words if w in low]
        if hits:
            out["claim_type"] = min(hits)[1]

    date_pat = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})"
    raw = _field(text, r"(?:incident|accident|admission|loss|event)\s*date|date\s*of\s*(?:incident|accident|admission|loss|event)", date_pat)
    if raw:
        d = _parse_date(raw.replace(",", "") if not re.match(r"[A-Za-z]", raw) else raw)
        if d:
            out["incident_date"] = d

    amt = _field(text, r"(?:total\s*)?(?:claim(?:ed)?\s*amount|amount\s*claimed|amount)",
                 r"(?:rs\.?|inr|₹)?\s*([\d,]+(?:\.\d{1,2})?)")
    if amt:
        try:
            value = float(amt.replace(",", ""))
            if value > 0:
                out["amount"] = value
        except ValueError:
            pass

    docs = []
    for name, words in DOC_KEYWORDS.items():
        for w in words:
            if re.search(rf"\b{re.escape(w)}\b", low):
                docs.append(name)
                break
    if "hospital_bills" in docs and "bills" in docs:
        docs.remove("bills")
    out["documents"] = docs

    m = re.search(r"(?:description|details\s*of\s*(?:incident|claim)|incident\s*details)\s*[:\-]?\s*(.+?)(?:\n\s*\n|\Z)",
                  text, re.IGNORECASE | re.DOTALL)
    if m:
        out["description"] = " ".join(m.group(1).split())[:2000]

    needed = ["claim_id", "policy_id", "claim_type", "incident_date", "amount"]
    out["missing"] = [f for f in needed if f not in out]
    return out
