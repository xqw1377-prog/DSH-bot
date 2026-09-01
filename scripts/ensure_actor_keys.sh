#!/usr/bin/env bash
# 生成本地 Actor JWT 密钥与 CSRF secret。私钥只写 .data/keys（已 gitignore）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KEY_DIR="$ROOT/.data/keys"
PRIV="$KEY_DIR/actor-1.pem"
PUB="$KEY_DIR/actor-1.pub.pem"
CSRF="$KEY_DIR/csrf.secret"

mkdir -p "$KEY_DIR"
if [[ ! -f "$PRIV" || ! -f "$PUB" ]]; then
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$PRIV" >/dev/null 2>&1
  openssl pkey -in "$PRIV" -pubout -out "$PUB" >/dev/null 2>&1
  chmod 600 "$PRIV"
  chmod 644 "$PUB"
  echo "generated $PRIV and $PUB"
fi
if [[ ! -f "$CSRF" ]]; then
  openssl rand -hex 32 > "$CSRF"
  chmod 600 "$CSRF"
  echo "generated $CSRF"
fi

write_kv() {
  local file="$1" key="$2" value="$3"
  if [[ ! -f "$file" ]]; then
    printf '%s=%s\n' "$key" "$value" > "$file"
    return
  fi
  if grep -q "^${key}=" "$file"; then
    local tmp
    tmp="$(mktemp)"
    awk -v k="$key" -v v="$value" '
      BEGIN { done=0 }
      $0 ~ ("^" k "=") { print k "=" v; done=1; next }
      { print }
      END { if (!done) print k "=" v }
    ' "$file" > "$tmp"
    mv "$tmp" "$file"
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}

sync_env() {
  local file="$1"
  write_kv "$file" DSH_ACTOR_KID actor-1
  write_kv "$file" DSH_ACTOR_PRIVATE_KEY_FILE "$PRIV"
  write_kv "$file" DSH_ACTOR_PUBLIC_KEY_FILE "$PUB"
  write_kv "$file" DSH_CSRF_SECRET "$(tr -d '\n' < "$CSRF")"
  write_kv "$file" DSH_WEB_ORIGIN "${DSH_WEB_ORIGIN:-http://127.0.0.1:3000}"
}

if [[ ! -f "$ROOT/.env.local" && -f "$ROOT/.env.local.example" ]]; then
  cp "$ROOT/.env.local.example" "$ROOT/.env.local"
fi
sync_env "$ROOT/.env.local"
sync_env "$ROOT/apps/dsh-bot-web/.env.local"

echo "actor keys ready: kid=actor-1"
echo "  private=$PRIV"
echo "  public=$PUB"
echo "  csrf=$CSRF"
