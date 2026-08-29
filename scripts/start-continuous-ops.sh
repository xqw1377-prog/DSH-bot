#!/usr/bin/env bash
# POSIX 廉价对照：分离启动值守进程。没有共享 EXIT trap，不杀其它故障域。
# 不启动 6celue live14，不碰 zisu.db，不开放 live。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# shellcheck disable=SC1091
source "$ROOT/scripts/lib/load_env.sh"

ENV_FILE="${ENV_FILE:-$ROOT/.env.shadow}"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "missing $ENV_FILE" >&2
  exit 1
fi
load_env "$ENV_FILE"

if [[ "${DSH_CRYPTO_MODE:-}" == "live" || "${DSH_A_SHARE_MODE:-}" == "live" ]]; then
  echo "continuous-ops refuses live" >&2
  exit 1
fi
if [[ "${QUANT_GATEWAY_READ_ONLY:-}" != "1" ]]; then
  echo "QUANT_GATEWAY_READ_ONLY must be 1" >&2
  exit 1
fi
if [[ "${DSH_LOCAL_PAPER:-}" == "1" ]]; then
  echo "DSH_LOCAL_PAPER must be 0" >&2
  exit 1
fi

export DSH_CRYPTO_MODE=shadow
export DSH_A_SHARE_MODE=shadow
export DSH_LOCAL_PAPER=0

OPS_DIR="${DSH_OPS_DIR:-$ROOT/.data/continuous-ops}"
mkdir -p "$OPS_DIR"
export DSH_OPS_DIR="$OPS_DIR"
export DSH_OPS_STATUS_FILE="${DSH_OPS_STATUS_FILE:-$OPS_DIR/status.json}"

if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
PYTHON="${DSH_OPS_PYTHON:-python3}"
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON="$ROOT/.venv/bin/python"
fi

CMD="${1:-start}"
if [[ "$CMD" == "status" || "$CMD" == "stop" ]]; then
  exec "$PYTHON" "$ROOT/scripts/run_continuous_ops.py" "$CMD"
fi

# 刻意不注册 EXIT trap。值守进程自己按域停止子进程。
if [[ -f "$OPS_DIR/supervisor.pid" ]]; then
  old="$(cat "$OPS_DIR/supervisor.pid" || true)"
  if [[ -n "${old:-}" ]] && kill -0 "$old" 2>/dev/null; then
    echo "already running pid=$old"
    exit 0
  fi
fi

nohup "$PYTHON" "$ROOT/scripts/run_continuous_ops.py" start \
  >>"$OPS_DIR/supervisor.out.log" 2>>"$OPS_DIR/supervisor.err.log" &
echo $! >"$OPS_DIR/launcher.pid"
echo "continuous-ops detached pid=$!"
echo "status: $0 status"
