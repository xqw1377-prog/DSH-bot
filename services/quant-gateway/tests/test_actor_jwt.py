"""ADR-002 Actor JWT：人写路径必须同时有服务身份与短期 Actor Assertion。"""

import json

from fastapi.testclient import TestClient

from quant_gateway import approval_store, storage
from quant_gateway.actor import (
    generate_test_keypair,
    reset_actor_jti_for_tests,
    sign_actor_jwt,
)
from quant_gateway.main import app

client = TestClient(app)
AUTH = {
    "QUANT_GATEWAY_API_KEYS": (
        "bff-secret/dsh-bff:read,write;"
        "crypto-bot-secret/crypto-bot:read,write"
    )
}


def _env(monkeypatch, tmp_path, public_pem: str, kid: str = "actor-1"):
    reset_actor_jti_for_tests()
    for key, value in AUTH.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DSH_ENV", "production")
    monkeypatch.setenv("QUANT_GATEWAY_DB", str(tmp_path / "actor.db"))
    monkeypatch.setenv("DSH_ACTOR_PUBLIC_KEY", public_pem)
    monkeypatch.setenv("DSH_ACTOR_KID", kid)
    approval_store.reset()
    storage.reset()


def _create_approval():
    created = client.post(
        "/v1/approvals",
        json={
            "market": "CRYPTO",
            "requested_by_bot": "crypto-bot",
            "subject_type": "risk_budget",
            "subject_id": "intent-actor",
        },
        headers={"X-API-Key": "crypto-bot-secret"},
    )
    assert created.status_code == 201, created.text
    return created.json()["approval_id"]


def _decide(private_pem, approval_id, roles, extra=None, kid="actor-1"):
    path = f"/v1/approvals/{approval_id}/decide"
    body = json.dumps({"decision": "APPROVED"}, separators=(",", ":")).encode()
    token = sign_actor_jwt(
        private_pem=private_pem,
        kid=kid,
        subject="https://iap.test user-1",
        roles=roles,
        method="POST",
        path=path,
        body=body,
        request_id="req-1",
        extra=extra,
    )
    return client.post(
        path,
        content=body,
        headers={
            "X-API-Key": "bff-secret",
            "X-Actor-Assertion": token,
            "Content-Type": "application/json",
        },
    )


def test_actor_jwt_approver_can_decide(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    approval_id = _create_approval()
    decided = _decide(private_pem, approval_id, ["Viewer", "Approver"])
    assert decided.status_code == 200, decided.text
    assert decided.json()["decided_by"] == "https://iap.test user-1"


def test_actor_jwt_missing_or_forged_body_fails(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    approval_id = _create_approval()
    missing = client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "APPROVED"},
        headers={"X-API-Key": "bff-secret"},
    )
    assert missing.status_code == 403
    path = f"/v1/approvals/{approval_id}/decide"
    token = sign_actor_jwt(
        private_pem=private_pem,
        kid="actor-1",
        subject="https://iap.test user-1",
        roles=["Approver"],
        method="POST",
        path=path,
        body=b'{"decision":"APPROVED"}',
        request_id="req-2",
        extra={"iss": "https://iap.test", "aud": "dsh-bot-console"},
    )
    iap = client.post(
        path,
        content=b'{"decision":"APPROVED"}',
        headers={
            "X-API-Key": "bff-secret",
            "X-Actor-Assertion": token,
            "Content-Type": "application/json",
        },
    )
    assert iap.status_code == 401


def test_actor_jwt_approver_cannot_emergency_stop(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    path = "/v1/markets/CRYPTO/emergency-stop"
    token = sign_actor_jwt(
        private_pem=private_pem,
        kid="actor-1",
        subject="https://iap.test approver-1",
        roles=["Viewer", "Approver"],
        method="POST",
        path=path,
        body=b"",
        request_id="req-3",
    )
    stopped = client.post(
        path,
        headers={"X-API-Key": "bff-secret", "X-Actor-Assertion": token},
    )
    assert stopped.status_code == 403


def test_actor_jwt_ignores_forged_decided_by(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    approval_id = _create_approval()
    path = f"/v1/approvals/{approval_id}/decide"
    body = json.dumps(
        {"decision": "APPROVED", "decided_by": "forged"},
        separators=(",", ":"),
    ).encode()
    token = sign_actor_jwt(
        private_pem=private_pem,
        kid="actor-1",
        subject="https://iap.test real-approver",
        roles=["Approver"],
        method="POST",
        path=path,
        body=body,
        request_id="req-4",
    )
    decided = client.post(
        path,
        content=body,
        headers={
            "X-API-Key": "bff-secret",
            "X-Actor-Assertion": token,
            "Content-Type": "application/json",
        },
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["decided_by"] == "https://iap.test real-approver"
    audit = client.get("/v1/audit", headers={"X-API-Key": "bff-secret"}).json()
    approved = [row for row in audit if row["action"] == "approval.approved"]
    assert approved
    assert approved[0]["service_principal"] == "dsh-bff"
    assert approved[0]["actor_principal"] == "https://iap.test real-approver"


def test_actor_jwt_expired_or_wrong_binding_fails(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    approval_id = _create_approval()
    path = f"/v1/approvals/{approval_id}/decide"
    body = b'{"decision":"APPROVED"}'
    expired = sign_actor_jwt(
        private_pem=private_pem,
        kid="actor-1",
        subject="https://iap.test user-1",
        roles=["Approver"],
        method="POST",
        path=path,
        body=body,
        request_id="req-expired",
        now=1_600_000_000,
    )
    resp = client.post(
        path,
        content=body,
        headers={
            "X-API-Key": "bff-secret",
            "X-Actor-Assertion": expired,
            "Content-Type": "application/json",
        },
    )
    assert resp.status_code == 401


def test_actor_jwt_jti_reuse_rejected(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    approval_id = _create_approval()
    path = f"/v1/approvals/{approval_id}/decide"
    body = b'{"decision":"APPROVED"}'
    token = sign_actor_jwt(
        private_pem=private_pem,
        kid="actor-1",
        subject="https://iap.test user-1",
        roles=["Approver"],
        method="POST",
        path=path,
        body=body,
        request_id="req-replay",
    )
    headers = {
        "X-API-Key": "bff-secret",
        "X-Actor-Assertion": token,
        "Content-Type": "application/json",
    }
    first = client.post(path, content=body, headers=headers)
    assert first.status_code == 200, first.text
    replay = client.post(path, content=body, headers=headers)
    assert replay.status_code == 401


def test_actor_jwt_without_service_key_is_401(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    approval_id = _create_approval()
    path = f"/v1/approvals/{approval_id}/decide"
    body = b'{"decision":"APPROVED"}'
    token = sign_actor_jwt(
        private_pem=private_pem,
        kid="actor-1",
        subject="https://iap.test user-1",
        roles=["Approver"],
        method="POST",
        path=path,
        body=body,
        request_id="req-nokey",
    )
    resp = client.post(
        path,
        content=body,
        headers={"X-Actor-Assertion": token, "Content-Type": "application/json"},
    )
    assert resp.status_code == 401


def test_production_without_actor_public_key_is_503(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, "")
    monkeypatch.delenv("DSH_ACTOR_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("DSH_ACTOR_PUBLIC_KEY_FILE", raising=False)
    approval_id = _create_approval()
    resp = client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "APPROVED"},
        headers={"X-API-Key": "bff-secret"},
    )
    assert resp.status_code == 503


def test_actor_jwt_loads_public_key_from_file(monkeypatch, tmp_path):
    private_pem, public_pem = generate_test_keypair()
    pub = tmp_path / "actor-1.pub.pem"
    pub.write_text(public_pem)
    _env(monkeypatch, tmp_path, "")
    monkeypatch.delenv("DSH_ACTOR_PUBLIC_KEY", raising=False)
    monkeypatch.setenv("DSH_ACTOR_PUBLIC_KEY_FILE", str(pub))
    approval_id = _create_approval()
    decided = _decide(private_pem, approval_id, ["Approver"])
    assert decided.status_code == 200, decided.text


def test_bot_writes_do_not_require_actor_jwt(monkeypatch, tmp_path):
    _, public_pem = generate_test_keypair()
    _env(monkeypatch, tmp_path, public_pem)
    created = client.post(
        "/v1/approvals",
        json={
            "market": "CRYPTO",
            "requested_by_bot": "crypto-bot",
            "subject_type": "risk_budget",
            "subject_id": "bot-no-actor",
        },
        headers={"X-API-Key": "crypto-bot-secret"},
    )
    assert created.status_code == 201, created.text
