"""P0 证据报告。

通过的是 DSH 隔离与复验框架（P0-A），不是 QuantMind 真实能力复验（P0-B）。
"""

from __future__ import annotations

from pathlib import Path

from dsh_research_verify.pipeline import run_p0

REPORT_PATH = Path(__file__).resolve().parents[4] / "docs" / "research" / "quantmind-p0-evidence.md"

STATUS_FREEZE = {
    "framework": "P0-A PASS",
    "real_capability": "P0-B NO-EVIDENCE",
    "p1": "P1 HOLD",
    "quantmind_access_base": "PASS",
    "real_verify": "NOT-DONE",
    "value_proof": "NO-EVIDENCE",
    "enter_p1": "NO-GO",
    "trading_permission": "DENIED",
}


def render(result: dict) -> str:
    oos = result["oos"]
    qm = result["quantmind"]
    qm_line = (
        f"本次环境未连接真实 QuantMind：{qm['detail']}"
        if qm["unavailable"]
        else "适配器可达，但仍无 RD-Agent/Qlib/回放对照证据。"
    )
    return f"""# QuantMind P0 证据报告

**通过的是“DSH隔离与复验框架”，不是“QuantMind真实能力复验”。**

冻结状态：

```text
{STATUS_FREEZE["framework"]} / {STATUS_FREEZE["real_capability"]} / {STATUS_FREEZE["p1"]}

QuantMind接入基础：{STATUS_FREEZE["quantmind_access_base"]}
真实能力复验：{STATUS_FREEZE["real_verify"]}
巨大价值证明：{STATUS_FREEZE["value_proof"]}
进入P1：{STATUS_FREEZE["enter_p1"]}
交易权限：{STATUS_FREEZE["trading_permission"]}
```

日期：2026-09-02。本文件不是接入公告，禁止宣传 QuantMind 已接入。

## 验收对照

| 验收项 | 判断 |
| --- | --- |
| `ResearchCandidate` 隔离契约 | PASS |
| QuantMind 无订单/审批/晋级权限 | PASS |
| DSH 独立复验框架 | PASS |
| 候选失败后不激活 | PASS |
| 真实 RD-Agent 因子实验 | NO-EVIDENCE |
| 真实 Qlib 训练与推理 | NO-EVIDENCE |
| QuantMind 真实回放结果对照 | NO-EVIDENCE |
| QuantMind 是否带来研究增益 | NO-EVIDENCE |
| AGPL 生产使用边界 | HOLD |

{qm_line}

## P0-A 已证明（框架）

现有测试只证明：候选契约、权限隔离、未来函数检查、A 股规则夹具有效。
产物来自 **DSH 自有夹具与门禁**，不是 QuantMind 生产线。

候选：`{', '.join(result['candidates'])}`
阶段：`{result['stages']}`
交易旗标（必须全假）：`{result['trading_flags']}`

夹具样本外（含成本）：净收益 `{oos.get('net_return')}`，基线 `{oos.get('baseline_net_return')}`，回撤 `{oos.get('max_drawdown')}`。

动量未胜过等权 **不是失败**：说明门禁没有为“接入成功”放水。
它也 **不能** 证明 QuantMind 有价值，因为该候选不是真实 QuantMind 生成。

## P0-B 未做（真实能力）

下一刀仍属 P0，不是 P1：

1. 固定 QuantMind 源码版本、镜像摘要和依赖锁。
2. 用我们的 A 股数据真正跑一次 RD-Agent 因子生成。
3. 将生成代码和实验包交给 DSH 检查未来函数并独立重放。
4. 真正跑一次 Qlib 训练、推理和样本外含成本评估。
5. 将真实输出经 `QuantMindResearchAdapter` 转成 `ResearchCandidate`。
6. 对照 QuantMind 结果与 DSH 复验差异及可解释性。
7. 至少一个比简单基线更稳定的真实候选，才能讨论 P1。

## 许可证

AGPL-3.0 生产使用边界：**HOLD**。见 `docs/research/quantmind-p0-license-boundary.md`。
未复制 QuantMind 源码。候选 `license_provenance=AGPL-3.0-external-only`。

## P1

**NO-GO。** 禁止复制其代码、自动写入晋级链、授予 Gateway 下单、改正在运行的 Shadow/Paper。
"""


def write_report(path: Path | None = None) -> Path:
    target = path or REPORT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(run_p0()), encoding="utf-8")
    return target
