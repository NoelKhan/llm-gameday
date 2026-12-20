# Gameday: mid-stream-cut-solo - PASS

The mid-stream-cut fault on a route with no fallback target (model chat-solo): every response from the primary breaks after 1500 bytes, and an open circuit has nowhere to send traffic. Measured: after three breaks the circuit opens and, with nowhere to fall back, the gateway answers 503 circuit_open. The status-code SLO pages on those 503s; the stream-completion SLO, built for this fault, sees only the one break per cooldown and stays quiet.

|                 |                                                               |
| --------------- | ------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=1500) on proxy ollama, downstream |
| Started         | 2026-12-20 00:33:03 UTC                                       |
| Fault injected  | 2026-12-20 00:52:08 UTC                                       |
| Fault removed   | 2026-12-20 00:53:39 UTC                                       |
| Fault duration  | 90s                                                           |
| Verdict         | **PASS**: every alert fired and cleared                       |
| Time resolution | 5s (poll interval)                                            |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                           | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| ------------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}`                        | +40s    | +50s   | +50s     | 50s (90s)       | 100s (150s)  | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1144     | 1143 | 0   | 0   | 0      |
| fault    | 90       | 0    | 0   | 86  | 0      |
| recovery | 100      | 93   | 0   | 7   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1144     | 1143     | 1         | 0   | 0      | 0         | 362 ms   | 584 ms   |
| fault    | 90       | 0        | 4         | 86  | 0      | 0         | 53 ms    | 149 ms   |
| recovery | 100      | 93       | 0         | 7   | 0      | 0         | 81 ms    | 528 ms   |

What each SLI saw over the drill (210s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | 100.0%           |
| llm-gateway-stream-completion | 10.0%            |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                    |
| ----------------------------------------- | -------------------------------------------------------- |
| requests by status code                   | 200: 115, 503: 93                                        |
| upstream errors by reason                 | mid_stream: 2                                            |
| fallbacks by reason                       | breaker_open: 93                                         |
| breaker state changes by target           | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 2  |
| 5s samples with the breaker open          | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 19 |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                       |
| ------ | -------- | ------------------------------------------------------------------------------------------- |
| -1145s | phase    | scenario mid-stream-cut-solo                                                                |
| -1140s | phase    | settled: target up, expected alerts quiet                                                   |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                       |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream                     |
| +40s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} pending                  |
| +45s   | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] active                           |
| +50s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] active     |
| +50s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} firing                   |
| +50s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} after 50s                   |
| +70s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-availability,severity=ticket] active |
| +90s   | recovery | fault removed                                                                               |
| +160s  | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] cleared                          |
| +190s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] cleared    |
| +190s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} 100s after recovery         |
| +191s  | phase    | verdict: pass (every alert fired and cleared)                                               |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream. The first alert reached Alertmanager after 50s; the last cleared 100s after the fault was removed. Verdict: pass.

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
