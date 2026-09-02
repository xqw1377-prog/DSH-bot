"""DSH 自有 A 股复验夹具。不依赖 QuantDB / QuantMind 数据包。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal


TRADING_DAYS = (
    date(2024, 1, 2),
    date(2024, 1, 3),
    date(2024, 1, 4),
    date(2024, 1, 5),
    date(2024, 1, 8),
    date(2024, 1, 9),
    date(2024, 1, 10),
    date(2024, 1, 11),
    date(2024, 1, 12),
    date(2024, 1, 15),
    date(2024, 1, 16),
    date(2024, 1, 17),
    date(2024, 1, 18),
    date(2024, 1, 19),
    date(2024, 1, 22),
)

SNAPSHOT_ID = "dsh-ashare-p0-202401"
FEATURE_CONTRACT = "ashare-bar-v0"


@dataclass(frozen=True)
class Bar:
    day: date
    symbol: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    listed: bool
    suspended: bool
    limit_up: Decimal
    limit_down: Decimal


@dataclass(frozen=True)
class CorporateAction:
    day: date
    symbol: str
    kind: str  # SPLIT | DIVIDEND | DELIST
    ratio: Decimal
    cash: Decimal


def next_trading_day(day: date) -> date:
    for item in TRADING_DAYS:
        if item > day:
            return item
    return day + timedelta(days=1)


def _bar(
    day: date,
    symbol: str,
    close: Decimal,
    *,
    listed: bool = True,
    suspended: bool = False,
    prev_close: Decimal | None = None,
) -> Bar:
    prev = prev_close if prev_close is not None else close
    return Bar(
        day=day,
        symbol=symbol,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=1_000_000,
        listed=listed,
        suspended=suspended,
        limit_up=(prev * Decimal("1.10")).quantize(Decimal("0.01")),
        limit_down=(prev * Decimal("0.90")).quantize(Decimal("0.01")),
    )


def corporate_actions() -> tuple[CorporateAction, ...]:
    return (
        CorporateAction(
            day=date(2024, 1, 10),
            symbol="000001.SZ",
            kind="DIVIDEND",
            ratio=Decimal("1"),
            cash=Decimal("1.00"),
        ),
        CorporateAction(
            day=date(2024, 1, 12),
            symbol="600519.SH",
            kind="SPLIT",
            ratio=Decimal("2"),
            cash=Decimal("0"),
        ),
        CorporateAction(
            day=date(2024, 1, 18),
            symbol="000001.SZ",
            kind="DELIST",
            ratio=Decimal("1"),
            cash=Decimal("0"),
        ),
    )


def load_bars() -> list[Bar]:
    """构造含涨跌停、分红、拆股、退市的确定性日线。"""
    bars: list[Bar] = []
    bank = Decimal("10.00")
    liquor = Decimal("100.00")
    retail = Decimal("20.00")
    for day in TRADING_DAYS:
        listed_retail = day <= date(2024, 1, 18)
        if day == date(2024, 1, 15):
            bank_close = (bank * Decimal("1.10")).quantize(Decimal("0.01"))
        else:
            bank_close = (bank + Decimal("0.05")).quantize(Decimal("0.01"))
        if day == date(2024, 1, 12):
            liquor_close = (liquor / Decimal("2")).quantize(Decimal("0.01"))
        else:
            liquor_close = (liquor + Decimal("0.20")).quantize(Decimal("0.01"))
        if day == date(2024, 1, 10):
            retail_close = (retail - Decimal("1.00")).quantize(Decimal("0.01"))
        else:
            retail_close = (retail + Decimal("0.10")).quantize(Decimal("0.01"))
        bars.append(_bar(day, "600000.SH", bank_close, prev_close=bank))
        bars.append(_bar(day, "600519.SH", liquor_close, prev_close=liquor))
        bars.append(
            _bar(
                day,
                "000001.SZ",
                retail_close,
                listed=listed_retail,
                prev_close=retail,
            )
        )
        bank, liquor, retail = bank_close, liquor_close, retail_close
    return bars


def universe_on(day: date, bars: list[Bar]) -> list[str]:
    """历史截面宇宙：当日已上市即纳入，含后来退市的名字（防幸存者偏差）。"""
    return sorted({
        bar.symbol for bar in bars if bar.day == day and bar.listed
    })


def bars_by_symbol(bars: list[Bar]) -> dict[str, list[Bar]]:
    grouped: dict[str, list[Bar]] = {}
    for bar in bars:
        grouped.setdefault(bar.symbol, []).append(bar)
    for rows in grouped.values():
        rows.sort(key=lambda item: item.day)
    return grouped
