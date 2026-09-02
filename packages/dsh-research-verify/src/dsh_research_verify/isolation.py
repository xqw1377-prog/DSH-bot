"""研究适配器隔离：只允许 QuantMind 研究端点，禁止交易/审批/晋级。

本包不得导入 quant_gateway / strategy_evolution / dsh_runtime。
QuantMind 源码不得复制进本仓库。
"""

from __future__ import annotations

FORBIDDEN_IMPORTS = frozenset({
    "quant_gateway",
    "strategy_evolution",
    "dsh_runtime",
    "risk_policy",
    "approval_store",
})

FORBIDDEN_PATH_PARTS = (
    "/orders",
    "/approvals",
    "/emergency-stop",
    "/kill-switch",
    "/candidates",
    "/promote",
    "/accounts",
    "/positions",
    "/audit",
    "/idempotency",
)

ALLOWED_PATH_PREFIXES = (
    "/healthz",
    "/v1/research/",
)


class IsolationError(PermissionError):
    """研究适配器越权。"""


def assert_research_path(path: str) -> str:
    raw = (path or "").strip()
    if not raw.startswith("/"):
        raw = "/" + raw
    lowered = raw.lower()
    for part in FORBIDDEN_PATH_PARTS:
        if part in lowered:
            raise IsolationError(
                f"research adapter forbidden path: {path}; "
                "QuantMind cannot reach orders, approvals, accounts, or promotion"
            )
    if not any(lowered == p or lowered.startswith(p) for p in ALLOWED_PATH_PREFIXES):
        raise IsolationError(f"research adapter path not on allowlist: {path}")
    return raw
