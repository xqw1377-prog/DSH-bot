# QuantMind P0 证据报告

**通过的是“DSH隔离与复验框架”，不是“QuantMind真实能力复验”。**

冻结状态：

```text
P0-A PASS / P0-B NO-EVIDENCE / P1 HOLD

QuantMind接入基础：PASS
真实能力复验：NOT-DONE
巨大价值证明：NO-EVIDENCE
进入P1：NO-GO
交易权限：DENIED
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

本次环境未连接真实 QuantMind：QUANTMIND_RESEARCH_URL unset; DSH continues independently

## P0-A 已证明（框架）

现有测试只证明：候选契约、权限隔离、未来函数检查、A 股规则夹具有效。
产物来自 **DSH 自有夹具与门禁**，不是 QuantMind 生产线。

候选：`research-factor-momentum5, research-model-momentum-oos, research-replay-ashare-rules`
阶段：`{'research-factor-momentum5': 'SHADOW_QUEUED', 'research-model-momentum-oos': 'SHADOW_QUEUED', 'research-replay-ashare-rules': 'SHADOW_QUEUED'}`
交易旗标（必须全假）：`{'research-factor-momentum5': {'can_apply': False, 'can_promote': False, 'can_submit_order': False}, 'research-model-momentum-oos': {'can_apply': False, 'can_promote': False, 'can_submit_order': False}, 'research-replay-ashare-rules': {'can_apply': False, 'can_promote': False, 'can_submit_order': False}}`

夹具样本外（含成本）：净收益 `0.021001`，基线 `0.021282`，回撤 `0.000699`。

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
