#!/usr/bin/env bash
# llm-gameday stack: Toxiproxy, Prometheus and Alertmanager in Docker, llm-gateway on the host.
#   scripts/stack.sh up | down | status
# Needs Docker, Ollama on :11434 with the models in config/gateway.yaml, and an llm-gateway
# checkout (../llm-gateway or LLM_GATEWAY_DIR) plus Go to build it.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
DATA=$ROOT/.data/gateway
GW_DIR=${LLM_GATEWAY_DIR:-$ROOT/../llm-gateway}
COMPOSE=(docker compose -p llm-gameday -f "$ROOT/compose.yaml")
PIDFILE=$DATA/gateway.pid

gateway_up() {
  mkdir -p "$DATA"
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "gateway already running (pid $(cat "$PIDFILE"))"
    return 0
  fi
  [ -d "$GW_DIR/cmd/llm-gateway" ] || { echo "llm-gateway not found at $GW_DIR (set LLM_GATEWAY_DIR)" >&2; return 1; }
  # shellcheck source=/dev/null
  . "$GW_DIR/ci/goenv.sh"
  [ -n "${GO:-}" ] || { echo "Go not found" >&2; return 1; }
  (cd "$GW_DIR" && "$GO" build -o "$DATA/llm-gateway" ./cmd/llm-gateway)
  if [ ! -s "$DATA/key" ]; then
    "$DATA/llm-gateway" keys add -config "$ROOT/config/gateway.yaml" -name gameday >"$DATA/key"
  fi
  "$DATA/llm-gateway" serve -config "$ROOT/config/gateway.yaml" >>"$DATA/gateway.log" 2>&1 &
  echo $! >"$PIDFILE"
  for _ in $(seq 1 50); do
    curl -fsS -o /dev/null http://127.0.0.1:18188/metrics && { echo "gateway up on :18188"; return 0; }
    sleep 0.2
  done
  echo "gateway did not start; see $DATA/gateway.log" >&2
  return 1
}

gateway_down() {
  if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true
    rm -f "$PIDFILE"
  fi
}

case "${1:-}" in
  up)
    "${COMPOSE[@]}" up -d
    gateway_up
    ;;
  down)
    gateway_down
    "${COMPOSE[@]}" down -v
    ;;
  status)
    "${COMPOSE[@]}" ps
    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then echo "gateway pid $(cat "$PIDFILE")"; else echo "gateway down"; fi
    ;;
  *)
    sed -n 2,5p "$0"
    exit 64
    ;;
esac
