# Gameday: mid-stream-cut-solo - PASS

The mid-stream-cut fault on a route with no fallback target (model chat-solo): every response from the primary breaks after 1500 bytes, and an open circuit has nowhere to send traffic. Measured: after three breaks the circuit opens and, with nowhere to fall back, the gateway answers 503 circuit_open. The status-code SLO pages on those 503s; the stream-completion SLO, built for this fault, sees only the one break per cooldown and stays quiet.

|                 |                                                               |
| --------------- | ------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=1500) on proxy ollama, downstream |
| Started         | 2026-12-13 12:50:29 UTC                                       |
| Fault injected  | 2026-12-13 12:51:14 UTC                                       |
| Fault removed   | 2026-12-13 12:52:44 UTC                                       |
| Fault duration  | 90s                                                           |
| Verdict         | **PASS**: every alert fired and cleared                       |
| Time resolution | 5s (poll interval)                                            |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                           | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| ------------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}`                        | +15s    | +25s   | +25s     | 25s (90s)       | 95s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx | 4xx | 5xx | Errors |
| -------- | -------- | --- | --- | --- | ------ |
| baseline | 40       | 38  | 0   | 0   | 0      |
| fault    | 90       | 0   | 0   | 87  | 0      |
| recovery | 88       | 84  | 0   | 4   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 40       | 38       | 2         | 0   | 0      | 0         | 1209 ms  | 1414 ms  |
| fault    | 90       | 0        | 3         | 87  | 0      | 0         | 47 ms    | 52 ms    |
| recovery | 88       | 84       | 0         | 4   | 0      | 0         | 1106 ms  | 1305 ms  |

What each SLI saw over the drill (210s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | 100.0%           |
| llm-gateway-stream-completion | 30.0%            |
| llm-gateway-ttft              | 100.0%           |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 107, 503: 93                                                                                                    |
| upstream errors by reason                 | connect: 0, mid_stream: 5                                                                                            |
| fallbacks by reason                       | breaker_open: 93, connect: 0                                                                                         |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 2 |
| 5s samples with the breaker open          | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 19                                                             |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -45s   | phase    | scenario mid-stream-cut-solo                                                                     |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] active                  |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-availability,severity=ticket] active      |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active              |
| -45s   | phase    | settled: target up, expected alerts quiet                                                        |
| -45s   | phase    | baseline for 45s under load (1 rps)                                                              |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream                          |
| +15s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} pending                       |
| +25s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] active          |
| +25s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} firing                        |
| +25s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} after 25s                        |
| +45s   | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] active                                |
| +90s   | recovery | fault removed                                                                                    |
| +95s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] cleared                 |
| +140s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] active                  |
| +160s  | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] cleared                               |
| +185s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] cleared         |
| +185s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} 95s after recovery               |
| +187s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream. The first alert reached Alertmanager after 25s; the last cleared 95s after the fault was removed. Verdict: pass.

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
