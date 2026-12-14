# Roadmap

## v1 (done)

- OpenSLO file for llm-gateway (availability, stream completion, TTFT, tokens/s) compiled by
  slo-compiler, drill rules x20, hand-written fallback and TTFT p95 tickets with promtool tests.
- Faults: Toxiproxy toxics (`limit_data` for mid-stream cuts), proxy down, Ollama eviction.
- Five scenarios with must-fire and must-stay-quiet alerts; streaming load that counts truncated
  answers; findings from Prometheus per drill; record/replay fixtures of the real runs.
- The SLI trap as a deterministic e2e stage on fake-ollama.

## v2

- TTFT against the burn-rate pair at several eviction rates and traffic levels, to find where a
  cold-load storm starts to page (both measured runs, 1.5B and 7B, did not).
- Per-route TTFT SLOs (a 7B route and a 1.5B route need different thresholds). The TTFT p95
  ticket (`LLMGatewayTTFTHigh`, v1) covers cold loads meanwhile; slo-compiler could generate a
  "target missed now" ticket like it for every latency SLO.
- A combined "bad answer" SLI (5xx + mid-stream breaks) once slo-compiler supports grouped SLIs.
- A breaker-flapping scenario: a primary that fails intermittently, counting open/half-open cycles.
- Flight-recorder traces of the failing requests (OTLP from the gateway to llm-flight-recorder).
- Memory pressure past the model budget, with hard caps so the Mac does not hang.
- A write-up: "SLOs for LLMs: the failure modes your burn-rate alerts miss".
