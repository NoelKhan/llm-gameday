# Gameday: mid-stream-cut - PASS

Toxiproxy closes every connection to the primary after 1500 bytes: headers and a few tokens get through, then the stream breaks. The gateway has already sent 200 and cannot fall back. Measured: the breaker opens after the first breaks, traffic falls back, and one half-open trial per 30s cooldown is cut again. About 6% of answers break at 1 rps and no SLO pages; only the fallback ticket fires. (The first run expected a stream-completion page; see tests/test_replay.py.)

|                 |                                                               |
| --------------- | ------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=1500) on proxy ollama, downstream |
| Started         | 2026-12-13 12:46:11 UTC                                       |
| Fault injected  | 2026-12-13 12:46:56 UTC                                       |
| Fault removed   | 2026-12-13 12:48:26 UTC                                       |
| Fault duration  | 90s                                                           |
| Verdict         | **PASS**: every alert fired and cleared                       |
| Time resolution | 5s (poll interval)                                            |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                           | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| ------------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `LLMGatewayFallbackSustained`                                                   | +15s    | +45s   | +45s     | 45s (90s)       | 60s (120s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet)      | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx | 4xx | 5xx | Errors |
| -------- | -------- | --- | --- | --- | ------ |
| baseline | 42       | 40  | 0   | 0   | 0      |
| fault    | 151      | 74  | 0   | 0   | 0      |
| recovery | 56       | 54  | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 42       | 40       | 2         | 0   | 0      | 0         | 1128 ms  | 1425 ms  |
| fault    | 77       | 74       | 3         | 0   | 0      | 74        | 1219 ms  | 1522 ms  |
| recovery | 54       | 54       | 0         | 0   | 0      | 2         | 1160 ms  | 1346 ms  |

What each SLI saw over the drill (180s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | 0.0%             |
| llm-gateway-stream-completion | 37.5%            |
| llm-gateway-ttft              | 100.0%           |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 157, 503: 0                                                                                                     |
| upstream errors by reason                 | connect: 0, mid_stream: 5                                                                                            |
| fallbacks by reason                       | breaker_open: 78, connect: 0                                                                                         |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 2 |
| 5s samples with the breaker open          | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 18                                                             |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -45s   | phase    | scenario mid-stream-cut                                                                          |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-availability,severity=ticket] active      |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active              |
| -45s   | phase    | settled: target up, expected alerts quiet                                                        |
| -45s   | phase    | baseline for 45s under load (1 rps)                                                              |
| -25s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] active                  |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream                          |
| +15s   | alert    | Prometheus: LLMGatewayFallbackSustained pending                                                  |
| +45s   | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] active                                |
| +45s   | alert    | Prometheus: LLMGatewayFallbackSustained firing                                                   |
| +45s   | alert    | detected LLMGatewayFallbackSustained after 45s                                                   |
| +90s   | recovery | fault removed                                                                                    |
| +150s  | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] cleared                               |
| +150s  | alert    | resolved LLMGatewayFallbackSustained 60s after recovery                                          |
| +153s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream. The first alert reached Alertmanager after 45s; the last cleared 60s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
