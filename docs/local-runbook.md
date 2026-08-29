# 本机双市场持续值守

DSH 只做 Shadow / Paper 只读控制面。它可以 24/7 盯着你已经在跑的两套量化系统，但**不替代**它们，也**不开放 live**。

## 一句话启动（Windows）

关终端后仍保持控制面 + 两市 Shadow Bot 运行：

```powershell
copy .env.shadow.example .env.shadow   # 首次：填 DSH_CRYPTO_STATE_JSON
.\scripts\start-continuous-ops.ps1
```

查状态 / 停止：

```powershell
.\scripts\start-continuous-ops.ps1 -Command status
python scripts/run_continuous_ops.py status
.\scripts\start-continuous-ops.ps1 -Command stop
```

注册 DSH 自有计划任务（登录时拉起；**不要**复用 6celue 的 task）：

```powershell
.\scripts\register-continuous-ops-task.ps1            # 默认 AtLogOn
.\scripts\register-continuous-ops-task.ps1 -Trigger startup
.\scripts\register-continuous-ops-task.ps1 -Unregister
```

Git Bash / POSIX 廉价对照（无共享 EXIT trap）：

```bash
bash scripts/start-continuous-ops.sh
bash scripts/start-continuous-ops.sh status
```

调试占住当前控制台：`.\scripts\start-continuous-ops.ps1 -Foreground`。

交互式一次性桥（关窗口即停）仍是 `.\scripts\start-shadow-bridge.ps1`。

## 故障域

| 域 | DSH 拉起的进程 | 探活 | 失败影响 |
| --- | --- | --- | --- |
| control-plane | Gateway :8001、risk-policy :8003、projection :8004 | HTTP `/healthz` | 只影响 DSH 控制面 |
| crypto | `export_crypto_snapshot` 循环 + `run_crypto_bot --mode shadow` | `DSH_CRYPTO_STATE_JSON` 新鲜度 | 只让 Crypto 失败关闭 |
| a-share | `export_ashare_snapshot` 循环 + `run_a_stock_bot --mode shadow` | ZISU `127.0.0.1:8765` HTTP | 只让 A 股失败关闭 |

三域各自进程组与退避重启。Crypto 崩了不会停 A 股，反之亦然。`status.json` 里 `isolated=true`、`coupled=false`。

控制台 `/` 与投影 `GET /v1/bots/overview` 在值守写入 status 后会多一块「双系统值守」与 `ops` 字段。顶部模式仍是 `SHADOW`，没有可操作的 `LIVE`。

## DSH 不会启动 / 不会做的事

| 禁止 | 谁负责 |
| --- | --- |
| 6celue `start_live14.ps1` / `restart_live14.ps1` / 其计划任务 | 6celue 自己 |
| 抓 Streamlit `:8501` | 禁止。只读 `state_live/state.json` |
| 改 6celue / ZISU 仓库 | 禁止 |
| 读 `zisu.db`、开券商会话 | 禁止。A 股只 HTTP |
| `DSH_CRYPTO_MODE=live` / `DSH_A_SHARE_MODE=live` | 启动失败关闭 |
| Paper 写路径（`DSH_LOCAL_PAPER=1`） | 值守路径拒绝 |
| 下单、审批写、统一账本 | 禁止 |

`QUANT_GATEWAY_READ_ONLY` 必须为 `1`。

## 上游怎么自己跑（DSH 只监视）

**Crypto / 6celue**：用 6celue 自己的 Task Scheduler 或 `start_live14.ps1` 保持 `C:\Users\xqw13\6celue_v5\state_live\state.json` 更新。`.env.shadow` 里：

```text
DSH_CRYPTO_STATE_JSON=C:\Users\xqw13\6celue_v5\state_live\state.json
```

文件过期（默认 90s，`DSH_SNAPSHOT_STALE_SECONDS`）= Crypto 源不健康，只失败关闭 Crypto。

**A 股 / ZISU**：ZISU 仓库里的 paper HTTP cockpit（`restart: unless-stopped`）监听 `127.0.0.1:8765`。示例（在 **ZISU** 目录，不是 DSH）：

```powershell
cd C:\Users\xqw13\ZISU
docker compose up -d
```

DSH 只访问：

- `http://127.0.0.1:8765/api/paper/wallet`
- `http://127.0.0.1:8765/api/trade/screen`
- `http://127.0.0.1:8765/api/cockpit`

8765 挂了只标 A 股不健康。不要让 DSH 去启 live 券商。

## 状态文件

默认 `.data/continuous-ops/status.json`，包含：各域 up/down、源健康、最近快照年龄、重启次数、`isolated` / `coupled`。
