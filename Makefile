# llm-gameday. Needs an llm-gateway checkout next to this folder (or LLM_GATEWAY_DIR), Docker and Ollama.
PY ?= .venv/bin/python
SLO_COMPILER ?= ../slo-compiler/.venv/bin/slo-compiler
SCENARIO ?= scenarios/mid-stream-cut.yaml

.PHONY: rules up down drill drills trap test ci ci-fast

# Recompile slo/llm-gateway.yaml with slo-compiler (pip install git+https://github.com/NoelKhan/slo-compiler),
# keep its rules and promtool tests in config/slo, then write the drill-mode copies.
rules:
	rm -rf .data/slo-out
	$(SLO_COMPILER) compile slo/llm-gateway.yaml -o .data/slo-out
	rm -rf config/slo/rules config/slo/tests
	cp -r .data/slo-out/rules .data/slo-out/tests config/slo/
	$(PY) -m llm_gameday rules

up:
	scripts/stack.sh up

down:
	scripts/stack.sh down

drill:
	$(PY) -m llm_gameday run $(SCENARIO) --record

drills:
	for s in scenarios/*.yaml; do $(PY) -m llm_gameday run $$s --record || true; done

trap:
	ci/e2e.sh $(PY) .data/trap

test:
	$(PY) -m pytest -q

ci:
	ci/run.sh

ci-fast:
	ci/run.sh --fast
