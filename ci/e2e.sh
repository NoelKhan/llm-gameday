#!/usr/bin/env bash
# The SLI trap, deterministically: real llm-gateway and fake-ollama binaries, no model, no Docker.
# Usage: ci/e2e.sh PYTHON OUT_DIR. Prints SKIP: when there is no llm-gateway checkout or no Go.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
PY=${1:?python}
OUT=${2:?out dir}
mkdir -p "$OUT" && OUT=$(cd "$OUT" && pwd)
GW_DIR=${LLM_GATEWAY_DIR:-$PWD/../llm-gateway}
if [ ! -d "$GW_DIR/cmd/fake-ollama" ]; then echo "SKIP: no llm-gateway checkout at $GW_DIR"; exit 0; fi
# shellcheck source=/dev/null
. "$GW_DIR/ci/goenv.sh"
if [ -z "${GO:-}" ]; then echo "SKIP: Go not found"; exit 0; fi
BIN=$OUT/bin
mkdir -p "$BIN"
(cd "$GW_DIR" && "$GO" build -o "$BIN/llm-gateway" ./cmd/llm-gateway && "$GO" build -o "$BIN/fake-ollama" ./cmd/fake-ollama) || exit 1

cfg=$OUT/e2e-gateway.yaml
{ echo "db: $OUT/e2e.sqlite"; cat config/e2e-gateway.yaml; } >"$cfg"
pids=()
# shellcheck disable=SC2329  # runs from the EXIT trap
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null; done; wait 2>/dev/null; }
trap cleanup EXIT
wait_up() { for _ in $(seq 100); do curl -fs "$1" >/dev/null 2>&1 && return 0; sleep 0.1; done; echo "FAIL: $1 did not come up"; exit 1; }

"$BIN/fake-ollama" -addr 127.0.0.1:18435 >"$OUT/fake.log" 2>&1 & pids+=($!)
KEY=$("$BIN/llm-gateway" keys add -config "$cfg" -name e2e) || exit 1
"$BIN/llm-gateway" serve -config "$cfg" >"$OUT/gateway.log" 2>&1 & pids+=($!)
wait_up http://127.0.0.1:18435/api/version
wait_up http://127.0.0.1:18189/metrics
"$PY" -m llm_gameday.trap http://127.0.0.1:18189 "$KEY" | tee "$OUT/trap.md"
exit "${PIPESTATUS[0]}"
