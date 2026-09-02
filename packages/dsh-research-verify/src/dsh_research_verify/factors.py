"""RD-Agent 风格因子复验：防未来函数、幸存者偏差、训练测试污染。

不运行微软 RD-Agent，也不复制 QuantMind 实现。DSH 独立检查因子表达式与窗口。
"""

from __future__ import annotations

import ast
import hashlib
import re
from datetime import date
from decimal import Decimal

from dsh_research_verify.ashare_data import Bar, bars_by_symbol, universe_on

LOOKAHEAD_PATTERNS = (
    r"shift\s*\(\s*-\s*\d+",
    r"close_next",
    r"tomorrow",
    r"future_return",
    r"t\s*\+\s*1",
)


class FactorLeakError(ValueError):
    """因子使用了未来数据或污染了样本外窗口。"""


def detect_lookahead(code: str) -> list[str]:
    findings: list[str] = []
    for pattern in LOOKAHEAD_PATTERNS:
        if re.search(pattern, code, flags=re.IGNORECASE):
            findings.append(f"lookahead pattern: {pattern}")
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return findings
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute):
                name = func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            if name == "shift" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub):
                    findings.append("ast shift(-n) future peek")
    return findings


def assert_windows_disjoint(
    train_start: str,
    train_end: str,
    test_start: str,
    test_end: str,
    validation_start: str | None = None,
    validation_end: str | None = None,
) -> None:
    train = (date.fromisoformat(train_start), date.fromisoformat(train_end))
    test = (date.fromisoformat(test_start), date.fromisoformat(test_end))
    if train[1] >= test[0]:
        raise FactorLeakError("train window overlaps or touches test window")
    if validation_start and validation_end:
        valid = (date.fromisoformat(validation_start), date.fromisoformat(validation_end))
        if valid[0] <= train[1] or valid[1] >= test[0]:
            raise FactorLeakError("validation window contaminates train or test")


def historical_universe(bars: list[Bar], day: date) -> list[str]:
    return universe_on(day, bars)


def reject_current_only_universe(
    bars: list[Bar],
    asof: date,
    proposed: list[str],
) -> None:
    """用复验日仍上市的名字回填历史截面，构成幸存者偏差。"""
    required = set(universe_on(asof, bars))
    latest_listed = {
        bar.symbol for bar in bars if bar.day == max(item.day for item in bars) and bar.listed
    }
    if set(proposed) == latest_listed and required - latest_listed:
        raise FactorLeakError("survivorship bias: dropped historically listed names")
    if required - set(proposed):
        raise FactorLeakError(
            f"universe missing historical names: {sorted(required - set(proposed))}"
        )


def momentum_5(bars: list[Bar], day: date, symbol: str) -> Decimal | None:
    """合法因子：只用 t 及更早的收盘价。"""
    series = [bar for bar in bars_by_symbol(bars).get(symbol, []) if bar.day <= day]
    if len(series) < 6:
        return None
    prev = series[-6].close
    if prev == 0:
        return None
    return (series[-1].close / prev) - Decimal("1")


def leaked_next_close(bars: list[Bar], day: date, symbol: str) -> Decimal | None:
    """非法因子：偷看下一根 K 线。仅用于黄金反例。"""
    series = [bar for bar in bars_by_symbol(bars).get(symbol, []) if bar.day >= day]
    if len(series) < 2:
        return None
    return (series[1].close / series[0].close) - Decimal("1")


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()
