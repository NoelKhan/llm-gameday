# Contributing to llm-gameday

Issues and pull requests are welcome. Accepted pull requests may be applied upstream and synced
back, so your commit can land with a different hash. Please follow the
[code of conduct](CODE_OF_CONDUCT.md).

## Setup and checks

```bash
ci/run.sh --fast      # venv, ruff, scenario validation, rule checks, promtool tests, replay tests
ci/run.sh             # + the SLI trap on llm-gateway + fake-ollama (Go) and one live drill (Docker + Ollama)
```

The fast stage never touches Docker or a model: it replays recordings of real drills
(`tests/fixtures/*.jsonl`). If you change a scenario's timings, record new fixtures with
`make up && make drill SCENARIO=... && make down` and copy the run's `api-recording.jsonl` into
`tests/fixtures/`.

Don't edit `config/slo/` or `config/rules/drill/` by hand: change `slo/llm-gateway.yaml` and run
`make rules` (needs [slo-compiler](https://github.com/NoelKhan/slo-compiler)).
