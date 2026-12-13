#!/usr/bin/env bash
# Optional CI stage: one live drill (mid-stream-cut) with every deadline doubled, on a fresh
# stack that is always torn down. Prints SKIP: and exits 0 when it cannot run.
#   LLM_GAMEDAY_SKIP_DRILL=1  skip on purpose
set -uo pipefail
PY=$1
OUT=$2
cd "$(dirname "$0")/.." || exit 1
SCENARIO=${LLM_GAMEDAY_CI_SCENARIO:-scenarios/mid-stream-cut.yaml}
GW_DIR=${LLM_GATEWAY_DIR:-$PWD/../llm-gateway}
OLLAMA=${OLLAMA_URL:-http://127.0.0.1:11434}

if [ "${LLM_GAMEDAY_SKIP_DRILL:-0}" = 1 ]; then echo "SKIP: LLM_GAMEDAY_SKIP_DRILL=1"; exit 0; fi
if ! command -v docker >/dev/null || ! docker info >/dev/null 2>&1; then echo "SKIP: Docker not reachable"; exit 0; fi
if [ ! -d "$GW_DIR/cmd/llm-gateway" ]; then echo "SKIP: no llm-gateway checkout at $GW_DIR"; exit 0; fi
tags=$(curl -fsS -m 3 "$OLLAMA/api/tags" 2>/dev/null) || { echo "SKIP: Ollama not reachable at $OLLAMA"; exit 0; }
while read -r m; do
  case "$tags" in *"\"$m\""*) ;; *) echo "SKIP: Ollama model $m not pulled"; exit 0 ;; esac
done < <("$PY" - "$SCENARIO" <<'EOF'
import sys, yaml
route = yaml.safe_load(open(sys.argv[1]))["load"]["model"]
for r in yaml.safe_load(open("config/gateway.yaml"))["routes"]:
    if r["model"] == route:
        for t in r["targets"]:
            print(t["model"])
EOF
)
if docker ps --format '{{.Names}}' | grep -q '^llm-gameday-'; then
  echo "SKIP: an llm-gameday stack is already running (scripts/stack.sh down first)"; exit 0
fi

trap 'scripts/stack.sh down >/dev/null 2>&1' EXIT
scripts/stack.sh up || exit 1
"$PY" -m llm_gameday run "$SCENARIO" --timeout-scale 2 --record --out "$OUT/drill-runs"
rc=$?
run_dir=$(find "$OUT/drill-runs" -mindepth 1 -maxdepth 1 -type d | head -n 1)
if [ -n "$run_dir" ]; then
  mkdir -p "$OUT/drill" && cp "$run_dir"/* "$OUT/drill/"
  sed -n '1,25p' "$OUT/drill/report.md"
fi
exit $rc
