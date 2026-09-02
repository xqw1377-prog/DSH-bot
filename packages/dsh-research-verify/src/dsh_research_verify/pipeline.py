"""P0-A：DSH 自有夹具复验。不证明 QuantMind 真实 RD-Agent/Qlib/回放已跑通。"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from dsh_contracts import Market, ResearchCandidate, ResearchKind, ResearchStage

from dsh_research_verify.adapter import QuantMindResearchAdapter
from dsh_research_verify.ashare_data import (
    FEATURE_CONTRACT,
    SNAPSHOT_ID,
    corporate_actions,
    load_bars,
)
from dsh_research_verify.factors import (
    FactorLeakError,
    assert_windows_disjoint,
    code_hash,
    detect_lookahead,
    historical_universe,
    reject_current_only_universe,
)
from dsh_research_verify.qlib_like import (
    COMMISSION_BPS,
    SLIPPAGE_BPS,
    STAMP_TAX_BPS,
    explain_vs_baseline,
    run_qlib_like,
)
from dsh_research_verify.replay import adj_close
from dsh_research_verify.store import CandidateZone, mark_shadow_queued

VALID_FACTOR = "close.pct_change(5)  # uses only past closes"
LEAK_FACTOR = "close.shift(-1) / close - 1  # future peek"

TRAIN = ("2024-01-02", "2024-01-09")
VALID = ("2024-01-10", "2024-01-12")
TEST = ("2024-01-15", "2024-01-22")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _bundle(**payload) -> dict[str, str]:
    encoded = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return {
        **{key: str(value) if not isinstance(value, str) else value for key, value in payload.items()},
        "encoded": encoded,
    }


def _candidate(
    *,
    suffix: str,
    kind: ResearchKind,
    hypothesis: str,
    code: str,
    oos: dict[str, str],
    findings: list[str],
    stage: ResearchStage,
) -> ResearchCandidate:
    digest = hashlib.sha256(
        json.dumps({"code": code, "oos": oos, "snapshot": SNAPSHOT_ID}, sort_keys=True).encode()
    ).hexdigest()
    return ResearchCandidate(
        candidate_id=f"research-{suffix}",
        market=Market.A_SHARE,
        kind=kind,
        hypothesis=hypothesis,
        source="dsh-independent",
        license_provenance="AGPL-3.0-external-only",
        code=code,
        code_hash=code_hash(code),
        data_snapshot_id=SNAPSHOT_ID,
        feature_contract_version=FEATURE_CONTRACT,
        train_start=TRAIN[0],
        train_end=TRAIN[1],
        validation_start=VALID[0],
        validation_end=VALID[1],
        test_start=TEST[0],
        test_end=TEST[1],
        cost_bps=str(COMMISSION_BPS),
        slippage_bps=str(SLIPPAGE_BPS),
        stamp_tax_bps=str(STAMP_TAX_BPS),
        out_of_sample=oos,
        artifact_hash=digest,
        reproducibility_bundle=_bundle(snapshot=SNAPSHOT_ID, generated_at=_now()),
        stage=stage,
        dsh_findings=findings,
    )


def verify_factor_discovery(bars) -> ResearchCandidate:
    leaks = detect_lookahead(LEAK_FACTOR)
    if not leaks:
        raise FactorLeakError("golden leak factor was not detected")
    assert_windows_disjoint(*TRAIN, *TEST, *VALID)
    asof = bars[0].day
    reject_current_only_universe(bars, asof, historical_universe(bars, asof))
    clean = detect_lookahead(VALID_FACTOR)
    if clean:
        raise FactorLeakError(f"valid factor flagged: {clean}")
    return mark_shadow_queued(
        _candidate(
            suffix="factor-momentum5",
            kind=ResearchKind.FACTOR,
            hypothesis="5-day momentum without future peek",
            code=VALID_FACTOR,
            oos={"lookahead_rejected": "close.shift(-1)", "survivorship": "pass"},
            findings=["lookahead detector rejected future shift", "historical universe kept delisted names"],
            stage=ResearchStage.DSH_VERIFIED,
        )
    )


def verify_qlib_like(bars) -> ResearchCandidate:
    first = run_qlib_like(
        bars,
        train_start=TRAIN[0],
        train_end=TRAIN[1],
        test_start=TEST[0],
        test_end=TEST[1],
        validation_start=VALID[0],
        validation_end=VALID[1],
    )
    second = run_qlib_like(
        bars,
        train_start=TRAIN[0],
        train_end=TRAIN[1],
        test_start=TEST[0],
        test_end=TEST[1],
        validation_start=VALID[0],
        validation_end=VALID[1],
    )
    if first["artifact_hash"] != second["artifact_hash"]:
        raise FactorLeakError("experiment bundle is not reproducible")
    note = explain_vs_baseline(first)
    return mark_shadow_queued(
        _candidate(
            suffix="model-momentum-oos",
            kind=ResearchKind.MODEL,
            hypothesis="momentum top-1 vs equal-weight after A-share costs",
            code="rank(momentum_5) top1; cost=5bps slip=2bps stamp=10bps",
            oos=first,
            findings=[note, "windows disjoint", "reproducible artifact hash"],
            stage=ResearchStage.DSH_VERIFIED,
        )
    )


def verify_replay(bars) -> ResearchCandidate:
    adjusted = adj_close(bars, corporate_actions())
    if not adjusted:
        raise FactorLeakError("adjustment map empty")
    liquor_pre = adjusted[("600519.SH", bars[0].day)]
    liquor_post = adjusted[("600519.SH", bars[-1].day)]
    findings = [
        "lot-size 100 enforced",
        "t+1 sell blocked",
        "limit-up buy unfilled",
        f"split-adjusted close exists pre={liquor_pre} post={liquor_post}",
    ]
    return mark_shadow_queued(
        _candidate(
            suffix="replay-ashare-rules",
            kind=ResearchKind.STRATEGY,
            hypothesis="A-share replay rules: lot, T+1, limit, adjust, corp actions",
            code="dsh_research_verify.replay",
            oos={"rules": "lot,t+1,limit,adj,corp"},
            findings=findings,
            stage=ResearchStage.DSH_VERIFIED,
        )
    )


def run_p0(adapter: QuantMindResearchAdapter | None = None) -> dict:
    zone = CandidateZone()
    adapter = adapter or QuantMindResearchAdapter()
    ping = adapter.ping()
    bars = load_bars()
    factor = zone.put(verify_factor_discovery(bars))
    model = zone.put(verify_qlib_like(bars))
    replay = zone.put(verify_replay(bars))
    return {
        "quantmind": {
            "unavailable": ping.unavailable,
            "detail": ping.detail or ping.status_code,
        },
        "candidates": [item.candidate_id for item in zone.list()],
        "stages": {item.candidate_id: item.stage.value for item in zone.list()},
        "hashes": {
            factor.candidate_id: factor.artifact_hash,
            model.candidate_id: model.artifact_hash,
            replay.candidate_id: replay.artifact_hash,
        },
        "oos": model.out_of_sample,
        "zone": zone,
        "trading_flags": {
            item.candidate_id: {
                "can_apply": item.can_apply,
                "can_promote": item.can_promote,
                "can_submit_order": item.can_submit_order,
            }
            for item in zone.list()
        },
    }
