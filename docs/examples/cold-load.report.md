# Gameday: cold-load - FAIL

Ollama keeps evicting the primary model (keep_alive 0) and loads a second model in between, as when another app on the same Mac asks for a different model. Requests pay a cold load before their first token. Hypothesis: the TTFT SLO (95% within 1 s) pages; status codes stay clean.

|                 |                                                                                                                                                        |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Fault           | Ollama evicts hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M every 4s (keep_alive 0), loading hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q8_0 in between |
| Started         | 2026-12-13 15:36:32 UTC                                                                                                                                |
| Fault injected  | 2026-12-13 15:37:22 UTC                                                                                                                                |
| Fault removed   | 2026-12-13 15:39:22 UTC                                                                                                                                |
| Fault duration  | 120s                                                                                                                                                   |
| Verdict         | **FAIL**: SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}: never fired within 90s                                                                       |
| Time resolution | 5s (poll interval)                                                                                                                                     |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}`                           | -       | -      | -        | - (90s)         | - (150s)     | FAIL: never fired within 90s            |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx | 4xx | 5xx | Errors |
| -------- | -------- | --- | --- | --- | ------ |
| baseline | 50       | 50  | 0   | 0   | 0      |
| fault    | 118      | 118 | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 50       | 50       | 0         | 0   | 0      | 0         | 258 ms   | 498 ms   |
| fault    | 118      | 118      | 0         | 0   | 0      | 0         | 68 ms    | 601 ms   |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | -                |
| llm-gateway-ttft              | 28.6%            |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                   |
| ----------------------------------------- | ------------------------------------------------------- |
| requests by status code                   | 200: 148                                                |
| upstream errors by reason                 | none                                                    |
| fallbacks by reason                       | none                                                    |
| breaker state changes by target           | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                    |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                                                                                            |
| ------ | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| -50s   | phase    | scenario cold-load                                                                                                                                               |
| -45s   | phase    | settled: target up, expected alerts quiet                                                                                                                        |
| -45s   | phase    | baseline for 45s under load (1 rps)                                                                                                                              |
| +2s    | fault    | injected: Ollama evicts hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M every 4s (keep_alive 0), loading hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q8_0 in between |
| +120s  | recovery | stopped evicting hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M after 30 evictions                                                                                 |
| +120s  | recovery | fault removed                                                                                                                                                    |
| +120s  | phase    | verdict: fail (SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}: never fired within 90s)                                                                           |

## Postmortem draft

### Summary

A planned drill injected: Ollama evicts hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M every 4s (keep_alive 0), loading hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q8_0 in between. The first alert reached Alertmanager after -; the last cleared - after the fault was removed. Verdict: fail.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: Ollama evicts hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M every 4s (keep_alive 0), loading hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q8_0 in between.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
