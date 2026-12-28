#!/usr/bin/env bash
set -euo pipefail

OPTS="/data/options.json"
opt() {
  local key="$1" def="${2:-}"
  if [[ -f "$OPTS" ]]; then
    jq -r --arg k "$key" --arg d "$def" 'if (.[$k] // "") == "" then $d else (.[$k] | tostring) end' "$OPTS"
  else
    printf '%s' "$def"
  fi
}

export STUDIO_HOST="0.0.0.0"
export STUDIO_PORT="8749"
export HUB_PORT="8765"
export UU340_DATA_DIR="/data/uu340"
export SHELFKIT_DB="/data/shelfkit.db"
export UU340_AUTO_HUB="$(opt auto_start_hub true)"
export UU340_HUB_MODE="$(opt hub_mode wifi)"
export UU340_HUB_WIFI_HOST="$(opt hub_wifi_host uu340.local)"
export UU340_HUB_PORT="$(opt hub_usb_port "")"
export FLEET_PUBLIC_URL="$(opt fleet_public_url "")"

mkdir -p "$UU340_DATA_DIR"

CF_TOKEN="$(opt cloudflare_tunnel_token "")"
CF_PID=""

cleanup() {
  if [[ -n "$CF_PID" ]]; then
    kill "$CF_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT TERM INT

if [[ -n "$CF_TOKEN" ]]; then
  echo "[UU340 Studio] Starting Cloudflare Tunnel..."
  TUNNEL_TOKEN="$CF_TOKEN" /usr/local/bin/cloudflared tunnel --no-autoupdate run &
  CF_PID=$!
else
  echo "[UU340 Studio] cloudflare_tunnel_token not set; serving on HA Ingress + LAN :8749/:8765."
fi

echo "[UU340 Studio] Launching Studio on :${STUDIO_PORT} (auto_hub=${UU340_AUTO_HUB}, mode=${UU340_HUB_MODE}, host=${UU340_HUB_WIFI_HOST})"
exec python3 -u /app/uu340_studio.py --host 0.0.0.0 --mode idle
