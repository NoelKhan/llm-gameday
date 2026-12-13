# Roadmap

## v1 (done)

- OpenSLO file for llm-gateway (availability, stream completion, TTFT, tokens/s) compiled by
  slo-compiler, drill rules x20, a hand-written fallback ticket.
- Faults: Toxiproxy toxics (`limit_data` for mid-stream cuts), proxy down, Ollama eviction.
- Four scenarios (cold-load measured: a 1.5B eviction does not page) with must-fire and must-stay-quiet alerts; streaming load that counts truncated
  answers; findings from Prometheus per drill; record/replay fixtures of the real runs.
- The SLI trap as a deterministic e2e stage on fake-ollama.

## v2

- `cold-load` with a 7B primary, where a reload takes seconds rather than ~0.5 s (the 1.5B run
  did not page), and TTFT against the burn-rate pair at several eviction rates.
- A combined "bad answer" SLI (5xx + mid-stream breaks) once slo-compiler supports grouped SLIs.
- A breaker-flapping scenario: a primary that fails intermittently, counting open/half-open cycles.
- Flight-recorder traces of the failing requests (OTLP from the gateway to llm-flight-recorder).
- Memory pressure past the model budget, with hard caps so the Mac does not hang.
- A write-up: "SLOs for LLMs: the failure modes your burn-rate alerts miss".
