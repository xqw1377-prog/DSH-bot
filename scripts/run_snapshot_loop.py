#!/usr/bin/env python3
"""单市场只读快照循环。Crypto 与 A 股必须分进程跑，互不共用 trap。

live 不可选。不启动 6celue live14，不读 zisu.db。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packages" / "dsh-snapshot-bridge" / "src"))
sys.path.insert(0, str(ROOT / "packages" / "dsh-runtime" / "src"))

from dsh_runtime.continuous_ops import StopLoop, load_dotenv, refuse_live


def main() -> int:
    load_dotenv(ROOT / ".env.shadow")
    refuse_live()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=("CRYPTO", "A_SHARE"), required=True)
    parser.add_argument("--every", type=float, default=15.0)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    from dsh_snapshot_bridge import export_ashare_snapshot, export_crypto_snapshot

    export = export_crypto_snapshot if args.market == "CRYPTO" else export_ashare_snapshot

    def cycle() -> dict:
        payload = export()
        return {
            "market": args.market,
            "data_fresh": payload.get("data_fresh"),
            "degraded": payload.get("degraded"),
            "account_id": payload.get("account_id"),
        }

    if args.once:
        print(json.dumps(cycle(), ensure_ascii=False), flush=True)
        return 0

    interval = max(args.every, 1.0)
    failures = 0
    while True:
        started = time.monotonic()
        try:
            result = cycle()
            failures = 0
            result["_loop"] = {
                "status": "ok",
                "duration_seconds": round(time.monotonic() - started, 1),
            }
            print(json.dumps(result, ensure_ascii=False), flush=True)
            time.sleep(interval)
        except KeyboardInterrupt:
            raise
        except StopLoop:
            return 0
        except Exception as exc:  # noqa: BLE001 单轮异常不杀死循环
            failures += 1
            wait = min(interval * min(failures, 10), interval * 10)
            print(
                json.dumps(
                    {
                        "market": args.market,
                        "_loop": {
                            "status": "error",
                            "error": f"{type(exc).__name__}: {exc}",
                            "next_interval_seconds": wait,
                        },
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            try:
                time.sleep(wait)
            except StopLoop:
                return 0


if __name__ == "__main__":
    if os.environ.get("DSH_CRYPTO_MODE") == "live" or os.environ.get("DSH_A_SHARE_MODE") == "live":
        raise SystemExit("snapshot loop refuses live")
    sys.exit(main())
