#!/usr/bin/env python3
"""双市场持续值守入口：独立故障域，关终端后仍保持 Shadow 运行。

用法：
    python scripts/run_continuous_ops.py start
    python scripts/run_continuous_ops.py status
    python scripts/run_continuous_ops.py stop

不启动 6celue live14，不启动券商会话，不开放 live。
QUANT_GATEWAY_READ_ONLY 必须为 1。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packages" / "dsh-runtime" / "src"))

from dsh_runtime.continuous_ops import (
    ContinuousOpsSupervisor,
    OpsConfig,
    default_pythonpath,
    ensure_shadow_env,
    load_dotenv,
    pid_alive,
    read_status,
    request_stop,
    refuse_live,
)


def _prepare_env() -> OpsConfig:
    load_dotenv(ROOT / ".env.shadow", override=False)
    ensure_shadow_env()
    os.environ["DSH_CRYPTO_MODE"] = "shadow"
    os.environ["DSH_A_SHARE_MODE"] = "shadow"
    os.environ["DSH_LOCAL_PAPER"] = "0"
    os.environ["QUANT_GATEWAY_READ_ONLY"] = "1"
    os.environ["PYTHONPATH"] = default_pythonpath(ROOT)
    config = OpsConfig.from_env(ROOT)
    os.environ["DSH_OPS_STATUS_FILE"] = str(config.status_path)
    os.environ["DSH_OPS_DIR"] = str(config.status_path.parent)
    if config.snapshot_dir:
        config.snapshot_dir.mkdir(parents=True, exist_ok=True)
    config.status_path.parent.mkdir(parents=True, exist_ok=True)
    if not os.environ.get("DSH_CRYPTO_STATE_JSON"):
        raise SystemExit("DSH_CRYPTO_STATE_JSON is required")
    return config


def cmd_start() -> int:
    refuse_live()
    config = _prepare_env()
    if config.pid_path.is_file():
        try:
            existing = int(config.pid_path.read_text(encoding="utf-8").strip())
        except ValueError:
            existing = 0
        if existing and pid_alive(existing) and existing != os.getpid():
            print(json.dumps({"already_running": True, "pid": existing}, ensure_ascii=False))
            return 0
    config.pid_path.write_text(str(os.getpid()), encoding="utf-8")
    if config.stop_path.is_file():
        try:
            config.stop_path.unlink()
        except OSError:
            pass
    supervisor = ContinuousOpsSupervisor(config)
    print(
        json.dumps(
            {
                "event": "continuous-ops-start",
                "pid": os.getpid(),
                "status_file": str(config.status_path),
                "isolated": True,
                "coupled": False,
                "mode": "SHADOW",
                "does_not_start": [
                    "6celue live14",
                    "6celue Task Scheduler",
                    "zisu.db",
                    "broker session",
                    "live",
                ],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    try:
        supervisor.run_forever()
    finally:
        supervisor.stop_all()
        try:
            if config.pid_path.is_file() and config.pid_path.read_text(encoding="utf-8").strip() == str(
                os.getpid()
            ):
                config.pid_path.unlink()
        except OSError:
            pass
    return 0


def cmd_status() -> int:
    load_dotenv(ROOT / ".env.shadow", override=False)
    config = OpsConfig.from_env(ROOT)
    payload = read_status(config.status_path)
    running = False
    if config.pid_path.is_file():
        try:
            pid = int(config.pid_path.read_text(encoding="utf-8").strip())
        except ValueError:
            pid = 0
        running = bool(pid and pid_alive(pid))
        payload["supervisor_pid"] = pid
    payload["supervisor"] = "up" if running else "down"
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_stop() -> int:
    load_dotenv(ROOT / ".env.shadow", override=False)
    config = OpsConfig.from_env(ROOT)
    request_stop(config)
    print(json.dumps({"event": "continuous-ops-stop-requested"}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "status", "stop"))
    args = parser.parse_args()
    if args.command == "start":
        return cmd_start()
    if args.command == "status":
        return cmd_status()
    return cmd_stop()


if __name__ == "__main__":
    sys.exit(main())
