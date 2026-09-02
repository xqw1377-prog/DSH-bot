# QuantMind P0 许可证边界

状态：**AGPL 生产使用边界 HOLD**。本文件不是授权接入。

QuantMind 为 **AGPL-3.0**。当前仓库只允许 P0-A：外部复验框架与 DSH 自有契约。

允许（P0-A）：

- 定义 `ResearchCandidate` 与路径白名单适配器
- 用 **DSH 自有** A 股夹具与规则做门禁测试
- 在隔离环境记录 `QUANTMIND_RESEARCH_URL` 未配置时的失败关闭

禁止（许可证审查完成前，P0-B/P1 均不可破）：

- 把 QuantMind 源码复制进本仓库
- 吸收其模块、把其子目录当 submodule 并进运行时
- 修改其后再作为网络服务提供而不履行 AGPL 义务
- 将其执行权限接入 Gateway / 审批 / 策略晋级
- 宣传 QuantMind 已接入

候选必须带 `license_provenance=AGPL-3.0-external-only`。
