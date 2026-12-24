# Gameday: flaky-stream - PASS

A middlebox between the gateway and Ollama resets every keep-alive connection after 25 kB (a per-connection byte cap, as some proxies and VPNs have). A 32-token answer is about 9 kB, so roughly every third response is cut after its first byte and the rest complete. The gateway cannot fall back once it has started streaming, and the breaks are spread out, so the breaker (3 consecutive failures) rarely opens. On the 1 h window alone this paged after 105 s against the 90 s budget (2026-12-20). Hypothesis: the 15 m / 20x page tier brings it inside the budget (the rules fire at 40 s in promtool, and scraping and notification added about 15 s before, so about 55 s), and stays quiet through the healthy baseline; the status-code SLO stays quiet because every cut response already went out as 200.

|                 |                                                                |
| --------------- | -------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=25000) on proxy ollama, downstream |
| Started         | 2026-12-24 05:00:40 UTC                                        |
| Fault injected  | 2026-12-24 05:19:50 UTC                                        |
| Fault removed   | 2026-12-24 05:21:20 UTC                                        |
| Fault duration  | 90s                                                            |
| Verdict         | **PASS**: every alert fired and cleared                        |
| Time resolution | 5s (poll interval)                                             |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}`              | +40s    | +50s   | +50s     | 50s (90s)       | 30s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1148     | 1148 | 0   | 0   | 0      |
| fault    | 91       | 62   | 0   | 0   | 0      |
| recovery | 30       | 30   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1148     | 1148     | 0         | 0   | 0      | 0         | 384 ms   | 529 ms   |
| fault    | 90       | 62       | 28        | 0   | 0      | 1         | 79 ms    | 524 ms   |
| recovery | 30       | 30       | 0         | 0   | 0      | 0         | 67 ms    | 83 ms    |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs both windows of a pair over their burn rate: 14.4x the budget on 1h/5m or 6x on 6h/30m, and for stream-completion also 20x on 15m/5m with at least 10 cut streams.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | 40.0%            |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                  |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 150                                                                                                               |
| upstream errors by reason                 | connect: 1, mid_stream: 28, status_429: 0, status_500: 0, status_502: 0, status_503: 0, status_504: 0, ttft_timeout: 0 |
| fallbacks by reason                       | connect: 0                                                                                                             |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0   |
| 5s samples with the breaker open          | none                                                                                                                   |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -1150s | phase    | scenario flaky-stream                                                                            |
| -1140s | phase    | settled: target up, expected alerts quiet                                                        |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                            |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream                         |
| +40s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} pending                  |
| +50s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] active     |
| +50s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} firing                   |
| +50s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} after 50s                   |
| +90s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active |
| +90s   | recovery | fault removed                                                                                    |
| +120s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] cleared    |
| +120s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} 30s after recovery          |
| +120s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream. The first alert reached Alertmanager after 50s; the last cleared 30s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
