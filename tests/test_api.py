import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as app_module

CLAIMS = Path(__file__).resolve().parent.parent / "data" / "claims"
KEY = "test-key-123"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("CLAIM_AGENT_API_KEY", KEY)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app_module._hits.clear()


@pytest.fixture
def client():
    return TestClient(app_module.app)


def claim(name="CLM-001", **over):
    return json.loads((CLAIMS / f"{name}.json").read_text()) | over


def post(client, body, key=KEY, mode="rules"):
    return client.post(f"/claims?mode={mode}", json=body, headers={"X-API-Key": key} if key else {})


def test_health_and_home(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.get("/")
    assert r.status_code == 200 and "Claim Automation Agent" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_valid_request(client):
    r = post(client, claim())
    assert r.status_code == 200
    assert r.json()["decision"]["decision"] == "APPROVE"


def test_requires_key(client):
    assert post(client, claim(), key=None).status_code == 401
    assert post(client, claim(), key="wrong").status_code == 401


def test_closed_when_no_key_configured(client, monkeypatch):
    monkeypatch.delenv("CLAIM_AGENT_API_KEY")
    assert post(client, claim()).status_code == 503


@pytest.mark.parametrize("over", [
    {"amount": -5}, {"amount": 0}, {"amount": 99_999_999},
    {"claim_type": "space_travel"}, {"incident_date": "2999-01-01"},
    {"claim_id": "<script>"}, {"documents": ["<img onerror=x>"]},
    {"description": "x" * 2001}, {"unexpected_field": 1},
])
def test_rejects_bad_input(client, over):
    assert post(client, claim(**over)).status_code == 422


def test_llm_mode_needs_ai_key(client):
    assert post(client, claim(), mode="llm").status_code == 400


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(app_module, "RATE_LIMIT", 3)
    codes = [post(client, claim()).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
