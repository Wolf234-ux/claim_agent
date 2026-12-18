import json
from datetime import date
from pathlib import Path

from claim_agent import process_claim as _process
from claim_agent.agent import LATE_FILING_DAYS, check_filing_delay

TODAY = date(2026, 12, 18)  # fixed "today" so the tests don't change with the calendar


def process_claim(claim, **kw):
    return _process(claim, today=TODAY, **kw)

CLAIMS = Path(__file__).resolve().parent.parent / "data" / "claims"


def load(name):
    return json.loads((CLAIMS / f"{name}.json").read_text())


def test_valid_claim_is_approved():
    d = process_claim(load("CLM-001"))["decision"]
    assert d["decision"] == "APPROVE"
    assert d["payout"] == 80000  # 85000 - 5000 deductible


def test_risky_claim_is_escalated():
    d = process_claim(load("CLM-002"))["decision"]
    assert d["decision"] == "ESCALATE"
    assert d["payout"] == 0


def test_expired_policy_is_rejected():
    d = process_claim(load("CLM-003"))["decision"]
    assert d["decision"] == "REJECT"


def test_unknown_policy_is_rejected():
    claim = load("CLM-001") | {"policy_id": "POL-9999"}
    assert process_claim(claim)["decision"]["decision"] == "REJECT"


# ---- late filing rule ----
def test_late_claim_is_escalated():
    claim = load("CLM-001") | {"incident_date": "2026-10-15"}  # 64 days before TODAY
    d = process_claim(claim)["decision"]
    assert d["decision"] == "ESCALATE" and d["payout"] == 0
    assert "64 days" in d["reason"]


def test_exactly_on_the_limit_is_not_late():
    assert check_filing_delay("2026-11-18", TODAY) == {"late": False, "days_since_incident": 30, "limit_days": 30}
    assert check_filing_delay("2026-11-17", TODAY)["late"] is True  # 31 days


def test_late_check_runs_after_coverage():
    # expired policy is still REJECTed (coverage fails first), not escalated as late
    assert process_claim(load("CLM-003"))["decision"]["decision"] == "REJECT"


def test_late_check_appears_in_trace():
    tools = [t["tool"] for t in process_claim(load("CLM-001"))["trace"]]
    assert tools == ["check_coverage", "check_filing_delay", "fraud_check", "calculate_payout", "submit_decision"]
