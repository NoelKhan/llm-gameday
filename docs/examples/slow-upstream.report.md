# Gameday: slow-upstream - PASS

Every response from Ollama reaches the gateway 2 s late, as when the model host sits behind a congested or far-away link. The route's ttft_timeout is 8 s, so a 2 s delay never triggers the fallback: the gateway waits and every stream starts late. Hypothesis: the TTFT SLO (99% of streams start within 1 s) pages; status codes stay clean.

|                 |                                                              |
| --------------- | ------------------------------------------------------------ |
| Fault           | toxiproxy latency (latency=2000) on proxy ollama, downstream |
| Started         | 2026-12-19 23:28:28 UTC                                      |
| Fault injected  | 2026-12-19 23:47:33 UTC                                      |
| Fault removed   | 2026-12-19 23:49:04 UTC                                      |
| Fault duration  | 90s                                                          |
| Verdict         | **PASS**: every alert fired and cleared                      |
| Time resolution | 5s (poll interval)                                           |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}`                           | +45s    | +55s   | +55s     | 55s (90s)       | 95s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1142     | 1142 | 0   | 0   | 0      |
| fault    | 74       | 74   | 0   | 0   | 0      |
| recovery | 95       | 95   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1142     | 1142     | 0         | 0   | 0      | 0         | 342 ms   | 545 ms   |
| fault    | 74       | 74       | 0         | 0   | 0      | 0         | 2080 ms  | 2158 ms  |
| recovery | 95       | 95       | 0         | 0   | 0      | 0         | 83 ms    | 188 ms   |

What each SLI saw over the drill (210s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | -                |
| llm-gateway-ttft              | 100.0%           |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                   |
| ----------------------------------------- | ------------------------------------------------------- |
| requests by status code                   | 200: 192                                                |
| upstream errors by reason                 | none                                                    |
| fallbacks by reason                       | none                                                    |
| breaker state changes by target           | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                    |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                               |
| ------ | -------- | ----------------------------------------------------------------------------------- |
| -1145s | phase    | scenario slow-upstream                                                              |
| -1140s | phase    | settled: target up, expected alerts quiet                                           |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                               |
| +0s    | fault    | injected: toxiproxy latency (latency=2000) on proxy ollama, downstream              |
| +45s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"} pending                  |
| +50s   | alert    | Alertmanager: LLMGatewayTTFTHigh[severity=ticket] active                            |
| +55s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] active     |
| +55s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"} firing                   |
| +55s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"} after 55s                   |
| +75s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active |
| +90s   | recovery | fault removed                                                                       |
| +155s  | alert    | Alertmanager: LLMGatewayTTFTHigh[severity=ticket] cleared                           |
| +185s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] cleared    |
| +185s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"} 95s after recovery          |
| +186s  | phase    | verdict: pass (every alert fired and cleared)                                       |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy latency (latency=2000) on proxy ollama, downstream. The first alert reached Alertmanager after 55s; the last cleared 95s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: toxiproxy latency (latency=2000) on proxy ollama, downstream.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
