"""Tools the claim agent can call. Each tool is a plain Python function plus a JSON schema
so the same functions work for the LLM agent and for the rules-only pipeline."""

import json
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Business thresholds (tune per company policy)
FRAUD_ESCALATE_SCORE = 0.6
AUTO_APPROVE_LIMIT = 200000  # payouts above this always go to a human
REQUIRED_DOCS = {
    "hospitalization": ["discharge_summary", "hospital_bills"],
    "surgery": ["discharge_summary", "hospital_bills"],
    "diagnostics": ["test_reports", "bills"],
    "accident": ["fir_copy", "repair_estimate", "photos"],
    "theft": ["fir_copy", "non_traceable_certificate", "rc_copy"],
}


def _load_policies() -> dict:
    with open(DATA_DIR / "policies.json") as f:
        return {p["policy_id"]: p for p in json.load(f)}


def lookup_policy(policy_id: str) -> dict:
    policy = _load_policies().get(policy_id)
    if not policy:
        return {"found": False, "error": f"Policy {policy_id} not found"}
    return {"found": True, "policy": policy}


def check_coverage(policy_id: str, claim_type: str, incident_date: str) -> dict:
    res = lookup_policy(policy_id)
    if not res["found"]:
        return {"covered": False, "reasons": [res["error"]]}
    p = res["policy"]
    reasons = []
    d = date.fromisoformat(incident_date)
    if not (date.fromisoformat(p["start_date"]) <= d <= date.fromisoformat(p["end_date"])):
        reasons.append(f"Incident date {incident_date} is outside policy period "
                       f"{p['start_date']} to {p['end_date']}")
    if claim_type not in p["coverage"]:
        reasons.append(f"Claim type '{claim_type}' is not covered (covers: {', '.join(p['coverage'])})")
    return {"covered": not reasons, "reasons": reasons or ["Policy active and claim type covered"]}


def fraud_check(policy_id: str, claim_type: str, incident_date: str,
                amount: float, documents: list) -> dict:
    res = lookup_policy(policy_id)
    if not res["found"]:
        return {"score": 1.0, "flags": [res["error"]]}
    p = res["policy"]
    score, flags = 0.0, []

    days_since_start = (date.fromisoformat(incident_date) - date.fromisoformat(p["start_date"])).days
    if 0 <= days_since_start < 30:
        score += 0.35
        flags.append(f"Incident only {days_since_start} days after policy start")
    if amount > 0.8 * p["sum_insured"]:
        score += 0.3
        flags.append("Claim amount is above 80% of sum insured")
    if p.get("prior_claims", 0) >= 3:
        score += 0.2
        flags.append(f"{p['prior_claims']} prior claims on this policy")
    missing = [doc for doc in REQUIRED_DOCS.get(claim_type, []) if doc not in documents]
    if missing:
        score += 0.15
        flags.append(f"Missing documents: {', '.join(missing)}")

    return {"score": round(min(score, 1.0), 2), "flags": flags or ["No risk signals"],
            "missing_documents": missing}


def calculate_payout(policy_id: str, amount: float) -> dict:
    res = lookup_policy(policy_id)
    if not res["found"]:
        return {"payout": 0, "error": res["error"]}
    p = res["policy"]
    remaining = p["sum_insured"] - p.get("claims_used", 0)
    payout = max(0, min(amount - p["deductible"], remaining))
    return {"payout": payout, "deductible": p["deductible"], "remaining_sum_insured": remaining}


def submit_decision(claim_id: str, decision: str, payout: float, reason: str) -> dict:
    decision = decision.upper()
    if decision not in {"APPROVE", "REJECT", "ESCALATE"}:
        return {"accepted": False, "error": "decision must be APPROVE, REJECT or ESCALATE"}
    if decision != "APPROVE":
        payout = 0
    return {"accepted": True, "claim_id": claim_id, "decision": decision,
            "payout": payout, "reason": reason}


TOOLS = {
    "lookup_policy": lookup_policy,
    "check_coverage": check_coverage,
    "fraud_check": fraud_check,
    "calculate_payout": calculate_payout,
    "submit_decision": submit_decision,
}

TOOL_SCHEMAS = [
    {
        "name": "lookup_policy",
        "description": "Fetch the insurance policy record by policy ID.",
        "input_schema": {"type": "object",
                         "properties": {"policy_id": {"type": "string"}},
                         "required": ["policy_id"]},
    },
    {
        "name": "check_coverage",
        "description": "Check whether the policy was active on the incident date and covers the claim type.",
        "input_schema": {"type": "object",
                         "properties": {"policy_id": {"type": "string"},
                                        "claim_type": {"type": "string"},
                                        "incident_date": {"type": "string", "description": "YYYY-MM-DD"}},
                         "required": ["policy_id", "claim_type", "incident_date"]},
    },
    {
        "name": "fraud_check",
        "description": "Score fraud risk (0 to 1) from policy age, amount, claim history and documents.",
        "input_schema": {"type": "object",
                         "properties": {"policy_id": {"type": "string"},
                                        "claim_type": {"type": "string"},
                                        "incident_date": {"type": "string"},
                                        "amount": {"type": "number"},
                                        "documents": {"type": "array", "items": {"type": "string"}}},
                         "required": ["policy_id", "claim_type", "incident_date", "amount", "documents"]},
    },
    {
        "name": "calculate_payout",
        "description": "Compute payable amount after deductible, capped at the remaining sum insured.",
        "input_schema": {"type": "object",
                         "properties": {"policy_id": {"type": "string"},
                                        "amount": {"type": "number"}},
                         "required": ["policy_id", "amount"]},
    },
    {
        "name": "submit_decision",
        "description": "Submit the final decision. Call this exactly once, as the last step.",
        "input_schema": {"type": "object",
                         "properties": {"claim_id": {"type": "string"},
                                        "decision": {"type": "string", "enum": ["APPROVE", "REJECT", "ESCALATE"]},
                                        "payout": {"type": "number"},
                                        "reason": {"type": "string"}},
                         "required": ["claim_id", "decision", "payout", "reason"]},
    },
]


def dispatch(name: str, args: dict) -> dict:
    fn = TOOLS.get(name)
    if not fn:
        return {"error": f"Unknown tool {name}"}
    try:
        return fn(**args)
    except Exception as e:  # return errors to the agent instead of crashing the loop
        return {"error": f"{type(e).__name__}: {e}"}
