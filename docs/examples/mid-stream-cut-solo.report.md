# Gameday: mid-stream-cut-solo - PASS

The mid-stream-cut fault on a route with no fallback target (model chat-solo): every response from the primary breaks after 1500 bytes, and an open circuit has nowhere to send traffic. Measured: after three breaks the circuit opens and, with nowhere to fall back, the gateway answers 503 circuit_open. The status-code SLO pages on those 503s; the stream-completion SLO, built for this fault, sees only the one break per cooldown and stays quiet, its 15 m / 20x tier included: the breaks stay under both the 20% share and the 10-event guard.

|                 |                                                               |
| --------------- | ------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=1500) on proxy ollama, downstream |
| Started         | 2026-12-23 03:34:48 UTC                                       |
| Fault injected  | 2026-12-23 03:53:58 UTC                                       |
| Fault removed   | 2026-12-23 03:55:28 UTC                                       |
| Fault duration  | 90s                                                           |
| Verdict         | **PASS**: every alert fired and cleared                       |
| Time resolution | 5s (poll interval)                                            |

> **Added by hand:** the new 15 m tier stayed quiet, not even pending, although the 5 m ratio of cut
> streams peaked at 51%. Both of its other conditions held it back: the 15 m ratio peaked at 11% (it needs
> over 20%) and the count at 4.6 (it needs 10). The status-code page fired once and stayed on. Before:
> 50 s to page and 100 s to clear (2026-12-20).

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                           | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| ------------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}`                        | +45s    | +55s   | +55s     | 55s (90s)       | 110s (150s)  | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1148     | 1148 | 0   | 0   | 0      |
| fault    | 90       | 0    | 0   | 84  | 0      |
| recovery | 110      | 101  | 0   | 9   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1148     | 1148     | 0         | 0   | 0      | 0         | 397 ms   | 507 ms   |
| fault    | 90       | 0        | 6         | 84  | 0      | 0         | 76 ms    | 209 ms   |
| recovery | 110      | 101      | 0         | 9   | 0      | 0         | 80 ms    | 521 ms   |

What each SLI saw over the drill (240s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs both windows of a pair over their burn rate: 14.4x the budget on 1h/5m or 6x on 6h/30m, and for stream-completion also 20x on 15m/5m with at least 10 cut streams.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | 100.0%           |
| llm-gateway-stream-completion | 50.8%            |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                    |
| ----------------------------------------- | -------------------------------------------------------- |
| requests by status code                   | 200: 145, 503: 92                                        |
| upstream errors by reason                 | mid_stream: 4                                            |
| fallbacks by reason                       | breaker_open: 92                                         |
| breaker state changes by target           | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 2  |
| 5s samples with the breaker open          | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 19 |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                       |
| ------ | -------- | ------------------------------------------------------------------------------------------- |
| -1150s | phase    | scenario mid-stream-cut-solo                                                                |
| -1140s | phase    | settled: target up, expected alerts quiet                                                   |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                       |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream                     |
| +45s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} pending                  |
| +55s   | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] active                           |
| +55s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] active     |
| +55s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} firing                   |
| +55s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} after 55s                   |
| +75s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-availability,severity=ticket] active |
| +90s   | recovery | fault removed                                                                               |
| +165s  | alert    | Alertmanager: LLMGatewayFallbackSustained[severity=ticket] cleared                          |
| +200s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-availability,severity=page] cleared    |
| +200s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-availability"} 110s after recovery         |
| +200s  | phase    | verdict: pass (every alert fired and cleared)                                               |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=1500) on proxy ollama, downstream. The first alert reached Alertmanager after 55s; the last cleared 110s after the fault was removed. Verdict: pass.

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
