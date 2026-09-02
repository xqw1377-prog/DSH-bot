"""Qlib 风格的 DSH 独立训练 / 推理 / 样本外含成本回测。

不引入 Qlib，不复制 QuantMind 训练代码。用自有夹具复验窗口、成本和可复现性。
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal

from dsh_research_verify.ashare_data import Bar, TRADING_DAYS, universe_on
from dsh_research_verify.factors import FactorLeakError, assert_windows_disjoint, momentum_5

COMMISSION_BPS = Decimal("5")
STAMP_TAX_BPS = Decimal("10")
SLIPPAGE_BPS = Decimal("2")


def _days_between(start: str, end: str) -> list[date]:
    lo = date.fromisoformat(start)
    hi = date.fromisoformat(end)
    return [day for day in TRADING_DAYS if lo <= day <= hi]


def _cost_rate() -> Decimal:
    return (COMMISSION_BPS + SLIPPAGE_BPS) / Decimal("10000")


def _stamp_rate() -> Decimal:
    return STAMP_TAX_BPS / Decimal("10000")


def rank_top(bars: list[Bar], day: date, names: list[str], n: int = 1) -> list[str]:
    scored: list[tuple[Decimal, str]] = []
    for symbol in names:
        value = momentum_5(bars, day, symbol)
        if value is not None:
            scored.append((value, symbol))
    scored.sort(reverse=True)
    return [item[1] for item in scored[:n]]


def cost_aware_nav(
    bars: list[Bar],
    days: list[date],
    pick_fn,
) -> dict[str, str]:
    """等权换仓，买入收佣金+滑点，卖出再加印花税。"""
    cash = Decimal("1000000")
    shares = Decimal("0")
    symbol: str | None = None
    peak = cash
    max_dd = Decimal("0")
    rets: list[Decimal] = []
    prev_nav = cash
    by_day: dict[date, dict[str, Bar]] = {}
    for bar in bars:
        by_day.setdefault(bar.day, {})[bar.symbol] = bar
    for day in days:
        names = universe_on(day, bars)
        pick = pick_fn(bars, day, names)
        chosen = pick[0] if pick else None
        px = by_day[day][chosen].close if chosen and chosen in by_day[day] else None
        if symbol and (chosen != symbol or px is None):
            last = by_day[day].get(symbol)
            if last and shares > 0:
                proceeds = shares * last.close
                cash += proceeds * (Decimal("1") - _cost_rate() - _stamp_rate())
            shares = Decimal("0")
            symbol = None
        if chosen and px is not None and symbol != chosen:
            affordable = (cash / (px * (Decimal("1") + _cost_rate()))).quantize(Decimal("1"))
            lot = (affordable // 100) * 100
            if lot > 0:
                notional = lot * px
                cash -= notional * (Decimal("1") + _cost_rate())
                shares = lot
                symbol = chosen
        nav = cash
        if symbol and shares > 0:
            nav += shares * by_day[day][symbol].close
        if prev_nav > 0:
            rets.append((nav / prev_nav) - Decimal("1"))
        prev_nav = nav
        if nav > peak:
            peak = nav
        if peak > 0:
            dd = (peak - nav) / peak
            if dd > max_dd:
                max_dd = dd
    total = (prev_nav / Decimal("1000000")) - Decimal("1")
    return {
        "net_return": str(total.quantize(Decimal("0.000001"))),
        "max_drawdown": str(max_dd.quantize(Decimal("0.000001"))),
        "n_days": str(len(days)),
        "end_nav": str(prev_nav.quantize(Decimal("0.01"))),
    }


def equal_weight_baseline(bars: list[Bar], days: list[date]) -> dict[str, str]:
    def pick(_bars, day, names):
        return names[:1] if names else []

    return cost_aware_nav(bars, days, pick)


def momentum_candidate(bars: list[Bar], days: list[date]) -> dict[str, str]:
    return cost_aware_nav(bars, days, rank_top)


def run_qlib_like(
    bars: list[Bar],
    *,
    train_start: str,
    train_end: str,
    test_start: str,
    test_end: str,
    validation_start: str | None = None,
    validation_end: str | None = None,
) -> dict[str, str]:
    assert_windows_disjoint(
        train_start,
        train_end,
        test_start,
        test_end,
        validation_start,
        validation_end,
    )
    train_days = _days_between(train_start, train_end)
    test_days = _days_between(test_start, test_end)
    if not train_days or not test_days:
        raise FactorLeakError("empty train or test window")
    # 训练窗只用来拟合/确认因子可计算，推理与评分只在样本外
    for day in train_days:
        for symbol in universe_on(day, bars):
            momentum_5(bars, day, symbol)
    oos = momentum_candidate(bars, test_days)
    base = equal_weight_baseline(bars, test_days)
    bundle = {
        "train_start": train_start,
        "train_end": train_end,
        "test_start": test_start,
        "test_end": test_end,
        "cost_bps": str(COMMISSION_BPS),
        "slippage_bps": str(SLIPPAGE_BPS),
        "stamp_tax_bps": str(STAMP_TAX_BPS),
        "oos": oos,
        "baseline": base,
    }
    digest = hashlib.sha256(
        json.dumps(bundle, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    oos = {**oos, "baseline_net_return": base["net_return"], "artifact_hash": digest}
    return oos


def explain_vs_baseline(oos: dict[str, str]) -> str:
    cand = Decimal(oos["net_return"])
    base = Decimal(oos["baseline_net_return"])
    if cand > base:
        return (
            f"momentum top-1 beat equal-weight after costs "
            f"({cand} vs {base}); still not a promotion signal"
        )
    return (
        f"momentum did not beat baseline after costs "
        f"({cand} vs {base}); keep in candidate zone"
    )
