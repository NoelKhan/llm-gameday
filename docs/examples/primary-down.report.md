# Gameday: primary-down - PASS

The primary backend refuses connections (the Toxiproxy proxy is disabled). The gateway falls back to the second target before the first byte, so users still get answers. Hypothesis: no SLO pages, the fallback ticket fires, and the breaker cycles open / half-open every 30s.

|                 |                                                                                   |
| --------------- | --------------------------------------------------------------------------------- |
| Fault           | toxiproxy proxy ollama disabled (dependency refuses connections, API answers 5xx) |
| Started         | 2026-12-13 12:36:35 UTC                                                           |
| Fault injected  | 2026-12-13 12:38:35 UTC                                                           |
| Fault removed   | 2026-12-13 12:40:06 UTC                                                           |
| Fault duration  | 90s                                                                               |
| Verdict         | **PASS**: every alert fired and cleared                                           |
| Time resolution | 5s (poll interval)                                                                |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                           | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| ------------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `LLMGatewayFallbackSustained`                                                   | +10s    | +40s   | +40s     | 40s (90s)       | 60s (120s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet)      | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx | 4xx | 5xx | Errors |
| -------- | -------- | --- | --- | --- | ------ |
| baseline | 111      | 108 | 0   | 0   | 0      |
| fault    | 146      | 73  | 0   | 0   | 0      |
| recovery | 56       | 54  | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 109      | 108      | 1         | 0   | 0      | 2         | 1099 ms  | 1408 ms  |
| fault    | 73       | 73       | 0         | 0   | 0      | 73        | 1226 ms  | 1589 ms  |
| recovery | 54       | 54       | 0         | 0   | 0      | 2         | 1190 ms  | 1430 ms  |

What each SLI saw over the drill (162s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | 0.0%             |
| llm-gateway-stream-completion | 11.1%            |
| llm-gateway-ttft              | 100.0%           |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 137, 503: 0                                                                                                     |
| upstream errors by reason                 | connect: 2, mid_stream: 1                                                                                            |
| fallbacks by reason                       | breaker_open: 75, connect: 2                                                                                         |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 2 |
| 5s samples with the breaker open          | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 19                                                             |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -120s  | phase    | scenario primary-down                                                                            |
| -120s  | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] active                                |
| -120s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] active          |
| -120s  | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-availability,severity=ticket] active      |
| -120s  | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active |
| -80s   | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] cleared                               |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] cleared         |
| -45s   | phase    | settled: target up, expected alerts quiet                                                        |
| -45s   | phase    | baseline for 45s under load (1 rps)                                                              |
| -10s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active              |
| +0s    | fault    | injected: toxiproxy proxy ollama disabled (dependency refuses connections, API answers 5xx)      |
| +10s   | alert    | Prometheus: LLMGatewayFallbackSustained pending                                                  |
| +40s   | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] active                                |
| +40s   | alert    | Prometheus: LLMGatewayFallbackSustained firing                                                   |
| +40s   | alert    | detected LLMGatewayFallbackSustained after 40s                                                   |
| +75s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] active                  |
| +90s   | recovery | fault removed                                                                                    |
| +150s  | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] cleared                               |
| +150s  | alert    | resolved LLMGatewayFallbackSustained 60s after recovery                                          |
| +153s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy proxy ollama disabled (dependency refuses connections, API answers 5xx). The first alert reached Alertmanager after 40s; the last cleared 60s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: toxiproxy proxy ollama disabled (dependency refuses connections, API answers 5xx).

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
