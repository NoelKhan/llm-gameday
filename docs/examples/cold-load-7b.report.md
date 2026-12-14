# Gameday: cold-load-7b - PASS

cold-load with a 7B primary. The 1.5B run did not page: that model reloads in about half a second. Here Ollama evicts qwen2.5:7b every 8 s and loads mistral:7b-instruct in between, as when another app on the same Mac asks for its own 7B model. The first run disproved "the TTFT SLO pages": each eviction makes one request slow, so the bad share is 1 / (requests per eviction) and stays below a page while TTFT p95 goes from ~0.2 s to ~4.5 s. Hypothesis now: the TTFT p95 ticket (LLMGatewayTTFTHigh) catches it, and no page fires. The load is one request at a time: with two in flight, Ollama serves the 7B one at a time and the queued request alone misses 1 s (the first attempt paged in its baseline).

|                 |                                                                                          |
| --------------- | ---------------------------------------------------------------------------------------- |
| Fault           | Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between |
| Started         | 2026-12-14 04:20:17 UTC                                                                  |
| Fault injected  | 2026-12-14 04:21:07 UTC                                                                  |
| Fault removed   | 2026-12-14 04:22:40 UTC                                                                  |
| Fault duration  | 93s                                                                                      |
| Verdict         | **PASS**: every alert fired and cleared                                                  |
| Time resolution | 5s (poll interval)                                                                       |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `LLMGatewayTTFTHigh{target="proxied/qwen2.5:7b"}`                          | +21s    | +53s   | +53s     | 53s (90s)       | 55s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}` (must stay quiet)         | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx | 4xx | 5xx | Errors |
| -------- | -------- | --- | --- | --- | ------ |
| baseline | 25       | 25  | 0   | 0   | 0      |
| fault    | 45       | 45  | 0   | 0   | 0      |
| recovery | 27       | 27  | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 25       | 25       | 0         | 0   | 0      | 0         | 184 ms   | 200 ms   |
| fault    | 45       | 45       | 0         | 0   | 0      | 0         | 177 ms   | 1112 ms  |
| recovery | 27       | 27       | 0         | 0   | 0      | 0         | 184 ms   | 205 ms   |

What each SLI saw over the drill (180s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | -                |
| llm-gateway-ttft              | 50.0%            |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                 |
| ----------------------------------------- | --------------------- |
| requests by status code                   | 200: 87               |
| upstream errors by reason                 | none                  |
| fallbacks by reason                       | none                  |
| breaker state changes by target           | proxied/qwen2.5:7b: 0 |
| 5s samples with the breaker open          | none                  |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                              |
| ------ | -------- | -------------------------------------------------------------------------------------------------- |
| -50s   | phase    | scenario cold-load-7b                                                                              |
| -45s   | phase    | settled: target up, expected alerts quiet                                                          |
| -45s   | phase    | baseline for 45s under load (0.5 rps)                                                              |
| +2s    | fault    | injected: Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between |
| +21s   | alert    | Prometheus: LLMGatewayTTFTHigh{target="proxied/qwen2.5:7b"} pending                                |
| +53s   | alert    | Alertmanager: LLMGatewayTTFTHigh[severity=ticket] active                                           |
| +53s   | alert    | Prometheus: LLMGatewayTTFTHigh{target="proxied/qwen2.5:7b"} firing                                 |
| +53s   | alert    | detected LLMGatewayTTFTHigh{target="proxied/qwen2.5:7b"} after 53s                                 |
| +69s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active                |
| +93s   | recovery | stopped evicting qwen2.5:7b after 12 evictions                                                     |
| +93s   | recovery | fault removed                                                                                      |
| +148s  | alert    | Alertmanager: LLMGatewayTTFTHigh[severity=ticket] cleared                                          |
| +148s  | alert    | resolved LLMGatewayTTFTHigh{target="proxied/qwen2.5:7b"} 55s after recovery                        |
| +148s  | phase    | verdict: pass (every alert fired and cleared)                                                      |

## Postmortem draft

### Summary

A planned drill injected: Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between. The first alert reached Alertmanager after 53s; the last cleared 55s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
