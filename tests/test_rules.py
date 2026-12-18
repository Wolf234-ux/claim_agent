import json
from pathlib import Path

from claim_agent import process_claim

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
