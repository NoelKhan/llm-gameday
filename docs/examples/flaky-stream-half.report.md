# Gameday: flaky-stream-half - FAIL

flaky-stream with a tighter byte cap: the middlebox resets every keep-alive connection after 18 kB instead of 25 kB. A 32-token answer is about 9 kB, so roughly every second response is cut after its first byte. flaky-stream (about one in three cut) pages, but after 105 s against a 90 s budget: with a full hour of history a 33% break rate has to burn for about 26 production minutes before the 1 h window reaches 14.4x. Hypothesis: at about 50% the stream-completion SLO pages inside 90 s; the status-code SLO stays quiet because every cut response already went out as 200.

|                 |                                                                                                    |
| --------------- | -------------------------------------------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=18000) on proxy ollama, downstream                                     |
| Started         | 2026-12-20 09:03:21 UTC                                                                            |
| Fault injected  | 2026-12-20 09:22:31 UTC                                                                            |
| Fault removed   | 2026-12-20 09:24:01 UTC                                                                            |
| Fault duration  | 90s                                                                                                |
| Verdict         | **FAIL**: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}: fired after 90s, budget 90s |
| Time resolution | 5s (poll interval)                                                                                 |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}`              | +80s    | +90s   | +90s     | 90s (90s)       | 20s (150s)   | FAIL: fired after 90s, budget 90s       |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1144     | 1144 | 0   | 0   | 0      |
| fault    | 90       | 51   | 0   | 0   | 0      |
| recovery | 19       | 19   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1144     | 1144     | 0         | 0   | 0      | 0         | 92 ms    | 494 ms   |
| fault    | 89       | 51       | 38        | 0   | 0      | 1         | 74 ms    | 495 ms   |
| recovery | 19       | 19       | 0         | 0   | 0      | 0         | 73 ms    | 77 ms    |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | 50.0%            |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 150                                                                                                             |
| upstream errors by reason                 | connect: 0, mid_stream: 37                                                                                           |
| fallbacks by reason                       | connect: 0                                                                                                           |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                                                                                 |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                                    |
| ------ | -------- | -------------------------------------------------------------------------------------------------------- |
| -1150s | phase    | scenario flaky-stream-half                                                                               |
| -1140s | phase    | settled: target up, expected alerts quiet                                                                |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                                    |
| -1120s | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] active                          |
| -1110s | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-ttft,severity=page] cleared                         |
| -1085s | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active                      |
| -990s  | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] cleared                     |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=18000) on proxy ollama, downstream                                 |
| +80s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} pending                          |
| +90s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] active             |
| +90s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} firing                           |
| +90s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} after 90s                           |
| +90s   | recovery | fault removed                                                                                            |
| +95s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active         |
| +110s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] cleared            |
| +110s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} 20s after recovery                  |
| +110s  | phase    | verdict: fail (SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}: fired after 90s, budget 90s) |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=18000) on proxy ollama, downstream. The first alert reached Alertmanager after 90s; the last cleared 20s after the fault was removed. Verdict: fail.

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
