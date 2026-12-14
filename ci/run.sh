#!/usr/bin/env bash
# shellcheck disable=SC2329  # stage_* functions are called indirectly
# llm-gameday local CI. Usage: ci/run.sh [--fast]   (STAGES=a,b to pick stages)
#   fast : preflight, static, unit (replays recorded live drills; no Docker, no model)
#   full : fast + e2e (the SLI trap on llm-gateway + fake-ollama; needs Go) + drill (one live
#          drill on Docker + Ollama). e2e and drill print SKIP: when their tools are missing.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
FAST=0
for a in "$@"; do
  case "$a" in
    --fast) FAST=1 ;;
    -h|--help) sed -n 3,6p "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 64 ;;
  esac
done
if [ -n "${STAGES:-}" ]; then
  IFS=',' read -r -a RUN_STAGES <<<"$STAGES"
elif [ "$FAST" = 1 ]; then
  RUN_STAGES=(preflight static unit)
else
  RUN_STAGES=(preflight static unit e2e drill)
fi

RUN_ID="$(date +%Y%m%d-%H%M%S)"
OUT="$ROOT/.data/ci/$RUN_ID"
mkdir -p "$OUT"
PY="${LLM_GAMEDAY_PYTHON:-$ROOT/.venv/bin/python}"
BASE_PY="${LLM_GAMEDAY_BASE_PYTHON:-}"
if [ -z "$BASE_PY" ]; then
  for c in /usr/local/bin/python3.13 python3; do
    if command -v "$c" >/dev/null 2>&1; then BASE_PY=$c; break; fi
  done
fi
GAMEDAY_GIT_URL="git+https://github.com/NoelKhan/gameday-in-a-box@main"
export PYTHONPYCACHEPREFIX="$ROOT/.data/pycache"
export PIP_CACHE_DIR="$ROOT/.data/pip-cache"
RESULTS=()
FAILED=0

find_promtool() {
  if command -v promtool >/dev/null; then command -v promtool; return 0; fi
  local d=$ROOT common
  while [ "$d" != / ]; do
    [ -x "$d/.local-ci/tools/bin/promtool" ] && { echo "$d/.local-ci/tools/bin/promtool"; return 0; }
    d=$(dirname "$d")
  done
  common=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  [ -x "$(dirname "$common")/.local-ci/tools/bin/promtool" ] && echo "$(dirname "$common")/.local-ci/tools/bin/promtool"
}

# The drill engine, from the same commit when this folder lives in Self-made: the sibling folder
# if it is checked out, else extracted from git (local-ci's gate checks out one project only).
# A standalone copy (the public repository) installs it from GitHub.
install_gameday() {
  if [ -n "${GAMEDAY_SRC:-}" ]; then
    "$PY" -m pip install -q "$GAMEDAY_SRC"
  elif [ -f "$ROOT/../gameday-in-a-box/pyproject.toml" ]; then
    "$PY" -m pip install -q -e "$ROOT/../gameday-in-a-box"
  elif git -C "$ROOT" cat-file -e HEAD:gameday-in-a-box/pyproject.toml 2>/dev/null; then
    local dep="$ROOT/.data/deps/gameday-in-a-box"
    rm -rf "$dep" && mkdir -p "$dep"
    git -C "$(git -C "$ROOT" rev-parse --show-toplevel)" archive --format=tar HEAD:gameday-in-a-box \
      | tar -x -C "$dep" || return 1
    echo "gameday-in-a-box extracted from $(git -C "$ROOT" rev-parse --short HEAD)"
    "$PY" -m pip install -q "$dep"
  else
    "$PY" -m pip install -q "gameday-in-a-box @ $GAMEDAY_GIT_URL"
  fi
}

stage_preflight() {
  if [ ! -x "$PY" ]; then
    echo "creating .venv from $BASE_PY"
    "$BASE_PY" -m venv "$ROOT/.venv" || return 1
    PY="$ROOT/.venv/bin/python"
  fi
  "$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version; print(sys.version)' || return 1
  if ! "$PY" -c 'import gameday, llm_gameday, pytest, yaml' 2>/dev/null || [ ! -x "$ROOT/.venv/bin/ruff" ]; then
    install_gameday || return 1
    "$PY" -m pip install -q -e "${ROOT}[dev]" || return 1
  fi
}

stage_static() {
  "$PY" -m ruff check src tests || return 1
  "$PY" -m llm_gameday validate scenarios/*.yaml || return 1
  "$PY" -m llm_gameday rules --check || return 1
  local promtool
  promtool=$(find_promtool)
  if [ -n "$promtool" ]; then
    "$promtool" check rules config/slo/rules/*.rules.yml config/rules/drill/*.rules.yml config/rules/llm-gameday.rules.yml || return 1
    "$promtool" check config --syntax-only config/prometheus.yml || return 1
    # slo-compiler's generated tests: every alert fires on its scenario and stays quiet otherwise
    (cd config/slo/tests && "$promtool" test rules ./*.test.yml) || return 1
    (cd config/rules/tests && "$promtool" test rules ./*.test.yml) || return 1
  else
    echo "promtool not found; rule checks skipped"
  fi
  # The committed rules must match what slo-compiler makes of slo/llm-gateway.yaml.
  local sc=""
  if [ -x "$ROOT/../slo-compiler/.venv/bin/slo-compiler" ]; then sc="$ROOT/../slo-compiler/.venv/bin/slo-compiler"
  elif command -v slo-compiler >/dev/null; then sc=slo-compiler; fi
  if [ -n "$sc" ]; then
    rm -rf "$OUT/slo-out"
    "$sc" compile slo/llm-gateway.yaml -o "$OUT/slo-out" >/dev/null || return 1
    if ! diff -r "$OUT/slo-out/rules" config/slo/rules || ! diff -r "$OUT/slo-out/tests" config/slo/tests; then
      echo "config/slo is stale: run make rules"; return 1
    fi
    echo "config/slo matches slo-compiler output"
  else
    echo "slo-compiler not found; compiled-rules check skipped"
  fi
  if command -v shellcheck >/dev/null; then shellcheck ci/*.sh scripts/*.sh; else echo "shellcheck not installed; skipped"; fi
}

stage_unit() {
  "$PY" -m pytest -q -p no:cacheprovider
}

stage_e2e() {
  "$ROOT/ci/e2e.sh" "$PY" "$OUT/e2e"
}

stage_drill() {
  "$ROOT/ci/drill.sh" "$PY" "$OUT"
}

for s in "${RUN_STAGES[@]}"; do
  if ! declare -F "stage_$s" >/dev/null; then echo "unknown stage: $s" >&2; exit 64; fi
  printf '== %s\n' "$s"
  start=$(date +%s)
  stage_"$s" >"$OUT/$s.log" 2>&1
  rc=$?
  dur=$(( $(date +%s) - start ))
  status=pass
  if [ $rc -eq 0 ] && grep -q '^SKIP:' "$OUT/$s.log"; then status=skip; fi
  if [ $rc -ne 0 ]; then status=fail; FAILED=1; fi
  tail -n 3 "$OUT/$s.log" | sed 's/^/   /'
  printf '   -> %s (%ss)\n' "$status" "$dur"
  RESULTS+=("$s|$status|$dur")
  [ $rc -ne 0 ] && break
done

{
  echo "# llm-gameday CI $RUN_ID"
  echo
  echo "| stage | result | seconds |"
  echo "|---|---|---|"
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; echo "| $n | $st | $d |"; done
  if [ -f "$OUT/e2e/trap.md" ]; then echo; echo "SLI trap: e2e/trap.md"; fi
  if [ -f "$OUT/drill/report.md" ]; then echo; echo "Drill report: drill/report.md"; fi
} >"$OUT/report.md"
{
  printf '{"run":"%s","ok":%s,"stages":[' "$RUN_ID" "$([ $FAILED = 0 ] && echo true || echo false)"
  sep=""
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; printf '%s{"name":"%s","result":"%s","seconds":%s}' "$sep" "$n" "$st" "$d"; sep=","; done
  printf ']}\n'
} >"$OUT/report.json"
echo "report: $OUT/report.md"
exit $FAILED
