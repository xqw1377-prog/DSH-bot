"""独立风控验证 HTTP。供 start-local / smoke 以独立进程调用。

无交易凭据。live 不在此开放。
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from dsh_contracts import Market, StrategyCandidate, StrategyStage
from dsh_risk_auditor.auditor import RiskAuditor

app = FastAPI(
    title="DSH Risk Auditor",
    description="独立风控验证 HTTP。无交易凭据。",
    version="0.1.0",
)

_auditor = RiskAuditor()
_audits: dict[str, dict] = {}


class AuditPromotionRequest(BaseModel):
    candidate_id: str
    market: str
    strategy_id: str
    strategy_version: str
    from_stage: str
    to_stage: str
    evidence_refs: list[str]
    evidence_hash: str = ""
    approval_id: str | None = None


@app.get("/healthz")
@app.get("/health")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "dsh-risk-auditor"}


@app.post("/v1/audit-promotion")
def audit_promotion(req: AuditPromotionRequest) -> dict:
    candidate = StrategyCandidate(
        candidate_id=req.candidate_id,
        market=Market(req.market),
        strategy_id=req.strategy_id,
        strategy_version=req.strategy_version,
        stage=StrategyStage(req.from_stage),
        updated_at=datetime.now(UTC),
    )
    verdict = _auditor.evaluate_promotion(candidate, req.evidence_refs)
    audit_id = str(uuid4())
    payload = {
        "audit_id": audit_id,
        "strategy_version": req.strategy_version,
        "evidence_hash": req.evidence_hash,
        "approved": verdict.approved,
        "verdict": "PASS" if verdict.approved else "FAIL",
        "reason": verdict.reason,
    }
    _audits[audit_id] = payload
    return payload


@app.get("/v1/audits/{audit_id}")
def get_audit(audit_id: str) -> dict:
    row = _audits.get(audit_id)
    if row is None:
        raise HTTPException(status_code=404, detail="audit not found")
    return row
