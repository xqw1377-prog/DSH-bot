"""BFF → Gateway 短期 Actor JWT。私钥只在 BFF，网关只持公钥。

JWT 本身不写日志。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import Depends, Header, HTTPException, Request

ACTOR_ISS = "dsh-bff"
ACTOR_AUD = "quant-gateway"
ALLOWED_ALGS = frozenset({"RS256"})
MAX_TTL_SECONDS = 300
DEFAULT_TTL_SECONDS = 120
_JTI_LOCK = threading.Lock()
_SEEN_JTI: dict[str, float] = {}


@dataclass(frozen=True)
class ActorContext:
    subject: str
    roles: tuple[str, ...]
    jti: str | None
    mode: str


def _b64url_decode(segment: str) -> bytes:
    padding_len = (-len(segment)) % 4
    return base64.urlsafe_b64decode(segment + ("=" * padding_len))


def _pem_from_env(value_key: str, file_key: str) -> str:
    raw = os.environ.get(value_key, "").strip()
    if raw:
        return raw.replace("\\n", "\n")
    path = os.environ.get(file_key, "").strip()
    if not path:
        return ""
    return Path(path).read_text(encoding="utf-8").strip()


def _load_public_keys() -> dict[str, Any]:
    keys: dict[str, Any] = {}
    current = _pem_from_env("DSH_ACTOR_PUBLIC_KEY", "DSH_ACTOR_PUBLIC_KEY_FILE")
    kid = os.environ.get("DSH_ACTOR_KID", "actor-1").strip() or "actor-1"
    previous = _pem_from_env(
        "DSH_ACTOR_PREVIOUS_PUBLIC_KEY", "DSH_ACTOR_PREVIOUS_PUBLIC_KEY_FILE"
    )
    previous_kid = os.environ.get("DSH_ACTOR_PREVIOUS_KID", "actor-0").strip() or "actor-0"
    if current:
        keys[kid] = serialization.load_pem_public_key(current.encode())
    if previous:
        keys[previous_kid] = serialization.load_pem_public_key(previous.encode())
    return keys


def actor_keys_configured() -> bool:
    return bool(_load_public_keys())


def _remember_jti(jti: str, exp: float) -> None:
    now = time.time()
    with _JTI_LOCK:
        stale = [key for key, until in _SEEN_JTI.items() if until <= now]
        for key in stale:
            del _SEEN_JTI[key]
        if jti in _SEEN_JTI:
            raise HTTPException(status_code=401, detail="actor jti reused")
        _SEEN_JTI[jti] = exp


def reset_actor_jti_for_tests() -> None:
    with _JTI_LOCK:
        _SEEN_JTI.clear()


def request_binding(request: Request, body: bytes) -> tuple[str, str, str]:
    path = request.url.path
    if request.url.query:
        path = f"{path}?{request.url.query}"
    digest = hashlib.sha256(body).hexdigest()
    return request.method.upper(), path, digest


def verify_actor_jwt(token: str, *, method: str, path: str, body_sha256: str) -> ActorContext:
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="malformed actor jwt")
    try:
        header = json.loads(_b64url_decode(parts[0]))
        payload = json.loads(_b64url_decode(parts[1]))
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="malformed actor jwt") from None
    alg = header.get("alg")
    kid = header.get("kid")
    if alg not in ALLOWED_ALGS or not kid:
        raise HTTPException(status_code=401, detail="actor jwt alg or kid rejected")
    keys = _load_public_keys()
    key = keys.get(str(kid))
    if key is None:
        raise HTTPException(status_code=401, detail="unknown actor kid")
    signed = f"{parts[0]}.{parts[1]}".encode()
    try:
        key.verify(
            _b64url_decode(parts[2]),
            signed,
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise HTTPException(status_code=401, detail="actor jwt signature rejected") from exc
    now = int(time.time())
    try:
        iat = int(payload["iat"])
        exp = int(payload["exp"])
        nbf = int(payload.get("nbf", iat))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="actor jwt time claims rejected") from None
    if exp - iat > MAX_TTL_SECONDS or exp <= now or nbf > now + 60:
        raise HTTPException(status_code=401, detail="actor jwt expired or not yet valid")
    if payload.get("iss") != ACTOR_ISS or payload.get("aud") != ACTOR_AUD:
        raise HTTPException(status_code=401, detail="actor jwt iss or aud rejected")
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise HTTPException(status_code=401, detail="actor jwt sub rejected")
    if payload.get("method") != method or payload.get("path") != path:
        raise HTTPException(status_code=401, detail="actor jwt request binding rejected")
    if payload.get("body_sha256") != body_sha256:
        raise HTTPException(status_code=401, detail="actor jwt body digest rejected")
    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise HTTPException(status_code=401, detail="actor jwt jti rejected")
    _remember_jti(jti, float(exp) + 5)
    roles = payload.get("roles") or []
    if not isinstance(roles, list):
        raise HTTPException(status_code=401, detail="actor jwt roles rejected")
    clean_roles = tuple(item for item in roles if isinstance(item, str))
    return ActorContext(subject=sub.strip(), roles=clean_roles, jti=jti, mode="jwt")


async def require_actor_context(
    request: Request,
    x_actor_assertion: str | None = Header(default=None, alias="X-Actor-Assertion"),
    x_actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
) -> ActorContext:
    env = os.environ.get("DSH_ENV", "production")
    body = await request.body()
    method, path, digest = request_binding(request, body)
    if x_actor_assertion:
        return verify_actor_jwt(
            x_actor_assertion, method=method, path=path, body_sha256=digest
        )
    if env != "development":
        if not actor_keys_configured():
            raise HTTPException(
                status_code=503,
                detail="actor assertion fail-closed: DSH_ACTOR_PUBLIC_KEY required",
            )
        raise HTTPException(status_code=403, detail="actor jwt required for human write actions")
    actor = (x_actor_id or "").strip()
    if not actor:
        from quant_gateway.auth import auth_enabled

        if auth_enabled():
            raise HTTPException(
                status_code=403,
                detail="trusted actor principal required for human write actions",
            )
        actor = "development-actor"
    return ActorContext(subject=actor, roles=(), jti=None, mode="development_header")


def require_actor_roles(*allowed: str):
    async def dependency(
        actor: ActorContext = Depends(require_actor_context),
    ) -> ActorContext:
        if actor.mode == "development_header":
            return actor
        if any(role in actor.roles for role in allowed):
            return actor
        raise HTTPException(
            status_code=403,
            detail=f"forbidden: {' or '.join(allowed)} role required",
        )

    return dependency


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def sign_actor_jwt(
    *,
    private_pem: str,
    kid: str,
    subject: str,
    roles: list[str],
    method: str,
    path: str,
    body: bytes,
    request_id: str,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now: int | None = None,
    extra: dict | None = None,
) -> str:
    key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    issued = now if now is not None else int(time.time())
    payload = {
        "iss": ACTOR_ISS,
        "aud": ACTOR_AUD,
        "sub": subject,
        "roles": roles,
        "iat": issued,
        "nbf": issued,
        "exp": issued + ttl_seconds,
        "jti": f"jti-{issued}-{request_id}",
        "request_id": request_id,
        "method": method.upper(),
        "path": path,
        "body_sha256": hashlib.sha256(body).hexdigest(),
    }
    if extra:
        payload.update(extra)
    header = _b64url_encode(
        json.dumps({"alg": "RS256", "typ": "JWT", "kid": kid}, separators=(",", ":")).encode()
    )
    body_seg = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    signed = f"{header}.{body_seg}".encode()
    signature = key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{body_seg}.{_b64url_encode(signature)}"


def generate_test_keypair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private_pem, public_pem
