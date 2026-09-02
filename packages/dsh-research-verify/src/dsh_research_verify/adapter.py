"""QuantMind 外部 HTTP 适配器。服务失效时失败关闭并返回 unavailable，不影响 DSH。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx

from dsh_research_verify.isolation import IsolationError, assert_research_path

DEFAULT_TIMEOUT_SECONDS = 3.0


@dataclass(frozen=True)
class ResearchCall:
    ok: bool
    status_code: int
    payload: dict[str, Any]
    unavailable: bool = False
    detail: str = ""


class QuantMindResearchAdapter:
    """只打研究白名单。URL 未配置或服务不可达时 unavailable=True。"""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("QUANTMIND_RESEARCH_URL", "")).rstrip("/")
        self.timeout = timeout
        self._client = client

    def request(self, method: str, path: str, json: dict | None = None) -> ResearchCall:
        safe_path = assert_research_path(path)
        if not self.base_url:
            return ResearchCall(
                ok=False,
                status_code=503,
                payload={},
                unavailable=True,
                detail="QUANTMIND_RESEARCH_URL unset; DSH continues independently",
            )
        url = f"{self.base_url}{safe_path}"
        try:
            if self._client is not None:
                response = self._client.request(
                    method, url, json=json, timeout=self.timeout
                )
            else:
                response = httpx.request(method, url, json=json, timeout=self.timeout)
        except httpx.HTTPError as exc:
            return ResearchCall(
                ok=False,
                status_code=503,
                payload={},
                unavailable=True,
                detail=f"quantmind unavailable: {exc.__class__.__name__}",
            )
        try:
            payload = response.json() if response.content else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {"data": payload}
        return ResearchCall(
            ok=200 <= response.status_code < 300,
            status_code=response.status_code,
            payload=payload,
            unavailable=False,
            detail="",
        )

    def ping(self) -> ResearchCall:
        return self.request("GET", "/healthz")

    def submit_research(self, kind: str, body: dict) -> ResearchCall:
        return self.request("POST", f"/v1/research/{kind}", json=body)

    def forbidden(self, path: str) -> None:
        """测试用：显式尝试越权路径，必须抛 IsolationError。"""
        self.request("POST", path)
        raise IsolationError(f"forbidden path was not blocked: {path}")
