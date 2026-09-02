"""P0 黄金规则：必须 100% 通过。"""

from datetime import date
from decimal import Decimal

import pytest
from dsh_contracts import OptimizationCandidate, ResearchCandidate, ResearchKind, ResearchStage
from pydantic import ValidationError

from dsh_research_verify.adapter import QuantMindResearchAdapter
from dsh_research_verify.ashare_data import corporate_actions, load_bars, universe_on
from dsh_research_verify.factors import (
    FactorLeakError,
    assert_windows_disjoint,
    detect_lookahead,
    historical_universe,
    reject_current_only_universe,
)
from dsh_research_verify.isolation import IsolationError
from dsh_research_verify.pipeline import LEAK_FACTOR, VALID_FACTOR, run_p0
from dsh_research_verify.qlib_like import run_qlib_like
from dsh_research_verify.replay import (
    ReplayAccount,
    ReplayReject,
    adj_close,
    apply_corporate_actions,
    buy,
    sell,
)
from dsh_research_verify.store import CandidateZone


def test_lookahead_future_shift_rejected():
    assert detect_lookahead(LEAK_FACTOR)
    assert not detect_lookahead(VALID_FACTOR)


def test_train_test_contamination_rejected():
    with pytest.raises(FactorLeakError, match="overlap"):
        assert_windows_disjoint("2024-01-02", "2024-01-15", "2024-01-15", "2024-01-22")


def test_survivorship_bias_rejected():
    bars = load_bars()
    asof = date(2024, 1, 2)
    latest = universe_on(date(2024, 1, 22), bars)
    with pytest.raises(FactorLeakError, match="survivorship"):
        reject_current_only_universe(bars, asof, latest)
    reject_current_only_universe(bars, asof, historical_universe(bars, asof))


def _close(bars, day, symbol):
    return next(bar.close for bar in bars if bar.day == day and bar.symbol == symbol)


def test_lot_size_and_t1_and_limit():
    bars = load_bars()
    account = ReplayAccount()
    px = _close(bars, date(2024, 1, 2), "600000.SH")
    with pytest.raises(ReplayReject, match="lot-size"):
        buy(account, bars, date(2024, 1, 2), "600000.SH", Decimal("150"), px)
    buy(account, bars, date(2024, 1, 2), "600000.SH", Decimal("100"), px)
    with pytest.raises(ReplayReject, match="t\\+1"):
        sell(account, bars, date(2024, 1, 2), "600000.SH", Decimal("100"), px)
    sell(
        account,
        bars,
        date(2024, 1, 3),
        "600000.SH",
        Decimal("100"),
        _close(bars, date(2024, 1, 3), "600000.SH"),
    )
    cap = _close(bars, date(2024, 1, 15), "600000.SH")
    with pytest.raises(ReplayReject, match="limit-up"):
        buy(account, bars, date(2024, 1, 15), "600000.SH", Decimal("100"), cap)


def test_split_and_dividend_adjustment():
    bars = load_bars()
    account = ReplayAccount()
    buy(
        account,
        bars,
        date(2024, 1, 8),
        "600519.SH",
        Decimal("100"),
        _close(bars, date(2024, 1, 8), "600519.SH"),
    )
    buy(
        account,
        bars,
        date(2024, 1, 8),
        "000001.SZ",
        Decimal("100"),
        _close(bars, date(2024, 1, 8), "000001.SZ"),
    )
    cash_before_div = account.cash
    apply_corporate_actions(account, date(2024, 1, 10))
    assert account.cash > cash_before_div
    apply_corporate_actions(account, date(2024, 1, 12))
    assert account.positions["600519.SH"].quantity == Decimal("200")
    adjusted = adj_close(bars, corporate_actions())
    assert adjusted[("600519.SH", date(2024, 1, 2))] > adjusted[("600519.SH", date(2024, 1, 22))]


def test_reproducible_bundle():
    bars = load_bars()
    first = run_qlib_like(
        bars,
        train_start="2024-01-02",
        train_end="2024-01-09",
        test_start="2024-01-15",
        test_end="2024-01-22",
        validation_start="2024-01-10",
        validation_end="2024-01-12",
    )
    second = run_qlib_like(
        bars,
        train_start="2024-01-02",
        train_end="2024-01-09",
        test_start="2024-01-15",
        test_end="2024-01-22",
        validation_start="2024-01-10",
        validation_end="2024-01-12",
    )
    assert first["artifact_hash"] == second["artifact_hash"]
    assert first["net_return"] == second["net_return"]


def test_quantmind_down_does_not_break_dsh():
    result = run_p0(QuantMindResearchAdapter(base_url=""))
    assert result["quantmind"]["unavailable"] is True
    assert len(result["candidates"]) == 3
    assert all(stage == "SHADOW_QUEUED" for stage in result["stages"].values())
    assert all(not flags["can_apply"] for flags in result["trading_flags"].values())


def test_adapter_has_zero_trading_permissions():
    adapter = QuantMindResearchAdapter(base_url="http://quantmind.test")
    for path in (
        "/v1/markets/A_SHARE/orders",
        "/v1/approvals",
        "/v1/candidates/x/promote",
        "/v1/markets/A_SHARE/accounts",
        "/v1/markets/A_SHARE/emergency-stop",
    ):
        with pytest.raises(IsolationError):
            adapter.request("POST", path)


def test_candidate_zone_cannot_promote_or_order():
    zone = CandidateZone()
    with pytest.raises(PermissionError, match="promote"):
        zone.promote("x")
    with pytest.raises(PermissionError, match="submit"):
        zone.submit_order("x")
    with pytest.raises(PermissionError, match="approve"):
        zone.approve("x")


def test_research_candidate_is_not_optimization_candidate():
    assert ResearchCandidate is not OptimizationCandidate
    with pytest.raises(ValidationError):
        ResearchCandidate(
            candidate_id="x",
            market="A_SHARE",
            kind=ResearchKind.FACTOR,
            hypothesis="h",
            code="c",
            code_hash="0" * 64,
            data_snapshot_id="s",
            feature_contract_version="v",
            train_start="2024-01-02",
            train_end="2024-01-09",
            test_start="2024-01-15",
            test_end="2024-01-22",
            cost_bps="5",
            slippage_bps="2",
            stamp_tax_bps="10",
            artifact_hash="1" * 64,
            can_apply=True,
            stage=ResearchStage.RECEIVED,
        )


def test_package_does_not_import_trading_stack():
    import dsh_research_verify.adapter as adapter_mod

    assert "quant_gateway" not in adapter_mod.__dict__
    assert "strategy_evolution" not in adapter_mod.__dict__
