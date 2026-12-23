# Gameday: flaky-stream-half - PASS

flaky-stream with a tighter byte cap: the middlebox resets every keep-alive connection after 18 kB instead of 25 kB. A 32-token answer is about 9 kB, so roughly every second response is cut after its first byte. On the 1 h window alone this paged after 90.2 s against the 90 s budget (2026-12-20, 43% cut). Hypothesis: the 15 m / 20x page tier brings it inside the budget (35 s in promtool, plus about 15 s as before, so about 50 s), and stays quiet through the healthy baseline; the status-code SLO stays quiet because every cut response already went out as 200.

|                 |                                                                |
| --------------- | -------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=18000) on proxy ollama, downstream |
| Started         | 2026-12-23 03:13:24 UTC                                        |
| Fault injected  | 2026-12-23 03:32:34 UTC                                        |
| Fault removed   | 2026-12-23 03:34:05 UTC                                        |
| Fault duration  | 90s                                                            |
| Verdict         | **PASS**: every alert fired and cleared                        |
| Time resolution | 5s (poll interval)                                             |

> **Added by hand:** the page stayed on from +45 s until after recovery. The 5 m ratio, saved in this run,
> was 40% to 50% from +15 s until the fault was removed; after that the 1 h pair kept the page on until
> +115 s. The byte cap cuts streams almost regularly. Random cuts at the same rate would dip to 20% in about
> one such window in nine, so one steady run does not show that this cut rate never flaps. Predicted before the run: about 50 s. Before the 15 m tier: 90.2 s, a fail
> (2026-12-20).

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}`              | +35s    | +45s   | +45s     | 45s (90s)       | 25s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1148     | 1148 | 0   | 0   | 0      |
| fault    | 90       | 50   | 0   | 0   | 0      |
| recovery | 26       | 26   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1148     | 1148     | 0         | 0   | 0      | 0         | 378 ms   | 510 ms   |
| fault    | 90       | 50       | 40        | 0   | 0      | 0         | 80 ms    | 528 ms   |
| recovery | 26       | 26       | 0         | 0   | 0      | 0         | 80 ms    | 527 ms   |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs both windows of a pair over their burn rate: 14.4x the budget on 1h/5m or 6x on 6h/30m, and for stream-completion also 20x on 15m/5m with at least 10 cut streams.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | 50.0%            |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                   |
| ----------------------------------------- | ------------------------------------------------------- |
| requests by status code                   | 200: 151                                                |
| upstream errors by reason                 | mid_stream: 41                                          |
| fallbacks by reason                       | none                                                    |
| breaker state changes by target           | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                    |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -1150s | phase    | scenario flaky-stream-half                                                                       |
| -1140s | phase    | settled: target up, expected alerts quiet                                                        |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                            |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=18000) on proxy ollama, downstream                         |
| +35s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} pending                  |
| +45s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] active     |
| +45s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} firing                   |
| +45s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} after 45s                   |
| +90s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active |
| +90s   | recovery | fault removed                                                                                    |
| +115s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] cleared    |
| +115s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} 25s after recovery          |
| +116s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=18000) on proxy ollama, downstream. The first alert reached Alertmanager after 45s; the last cleared 25s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: toxiproxy limit_data (bytes=18000) on proxy ollama, downstream.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
