"""A 股回放规则：整手、T+1、涨跌停、后复权、公司行为。DSH 自有实现。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from dsh_research_verify.ashare_data import (
    Bar,
    CorporateAction,
    bars_by_symbol,
    corporate_actions,
    next_trading_day,
)


class ReplayReject(ValueError):
    """回放拒单。"""


@dataclass
class Position:
    quantity: Decimal = Decimal("0")
    available_from: date | None = None
    cost: Decimal = Decimal("0")


@dataclass
class ReplayAccount:
    cash: Decimal = Decimal("1000000")
    positions: dict[str, Position] = field(default_factory=dict)


def adj_close(bars: list[Bar], actions: tuple[CorporateAction, ...]) -> dict[tuple[str, date], Decimal]:
    """后复权收盘价：拆股乘比例，分红加回现金。"""
    grouped = bars_by_symbol(bars)
    adjusted: dict[tuple[str, date], Decimal] = {}
    action_map = {(item.day, item.symbol): item for item in actions}
    for symbol, series in grouped.items():
        factor = Decimal("1")
        cash_add = Decimal("0")
        for bar in reversed(series):
            action = action_map.get((bar.day, symbol))
            price = (bar.close + cash_add) * factor
            adjusted[(symbol, bar.day)] = price
            if action and action.kind == "SPLIT":
                factor *= action.ratio
            elif action and action.kind == "DIVIDEND":
                cash_add += action.cash
    return adjusted


def _bar_on(bars: list[Bar], day: date, symbol: str) -> Bar:
    for bar in bars:
        if bar.day == day and bar.symbol == symbol:
            return bar
    raise ReplayReject(f"no bar {symbol} {day}")


def buy(account: ReplayAccount, bars: list[Bar], day: date, symbol: str, qty: Decimal, price: Decimal) -> None:
    if qty <= 0 or qty % 100 != 0:
        raise ReplayReject("lot-size: A-share buy must be multiples of 100")
    bar = _bar_on(bars, day, symbol)
    if not bar.listed or bar.suspended:
        raise ReplayReject("not tradable")
    if price > bar.limit_up:
        raise ReplayReject("limit-up: cannot buy above cap")
    if price >= bar.limit_up and price == bar.close == bar.limit_up:
        raise ReplayReject("limit-up: buy unfilled at cap")
    notional = qty * price
    commission = notional * Decimal("0.0005")
    if account.cash < notional + commission:
        raise ReplayReject("insufficient cash")
    account.cash -= notional + commission
    pos = account.positions.setdefault(symbol, Position())
    pos.quantity += qty
    pos.cost = price
    pos.available_from = next_trading_day(day)


def sell(account: ReplayAccount, bars: list[Bar], day: date, symbol: str, qty: Decimal, price: Decimal) -> None:
    pos = account.positions.get(symbol)
    if pos is None or pos.quantity < qty:
        raise ReplayReject("no position")
    if pos.available_from is not None and day < pos.available_from:
        raise ReplayReject("t+1: cannot sell shares bought today")
    if qty % 100 != 0:
        raise ReplayReject("lot-size: A-share sell must be multiples of 100")
    bar = _bar_on(bars, day, symbol)
    if price < bar.limit_down:
        raise ReplayReject("limit-down: cannot sell below floor")
    notional = qty * price
    commission = notional * Decimal("0.0005")
    stamp = notional * Decimal("0.001")
    account.cash += notional - commission - stamp
    pos.quantity -= qty
    if pos.quantity == 0:
        del account.positions[symbol]


def apply_corporate_actions(account: ReplayAccount, day: date) -> None:
    for action in corporate_actions():
        if action.day != day:
            continue
        pos = account.positions.get(action.symbol)
        if pos is None:
            continue
        if action.kind == "SPLIT":
            pos.quantity *= action.ratio
            pos.cost = (pos.cost / action.ratio).quantize(Decimal("0.01"))
        elif action.kind == "DIVIDEND":
            account.cash += pos.quantity * action.cash
        elif action.kind == "DELIST":
            raise ReplayReject("delisted name cannot trade after delist date")
