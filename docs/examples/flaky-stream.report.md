# Gameday: flaky-stream - PASS

A middlebox between the gateway and Ollama resets every keep-alive connection after 25 kB (a per-connection byte cap, as some proxies and VPNs have). A 32-token answer is about 9 kB, so roughly every third response is cut after its first byte and the rest complete. The gateway cannot fall back once it has started streaming, and the breaks are spread out, so the breaker (3 consecutive failures) rarely opens. On the 1 h window alone this paged after 105 s against the 90 s budget (2026-12-20). Hypothesis: the 15 m / 20x page tier brings it inside the budget (the rules fire at 40 s in promtool, and scraping and notification added about 15 s before, so about 55 s), and stays quiet through the healthy baseline; the status-code SLO stays quiet because every cut response already went out as 200.

|                 |                                                                |
| --------------- | -------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=25000) on proxy ollama, downstream |
| Started         | 2026-12-23 02:52:20 UTC                                        |
| Fault injected  | 2026-12-23 03:11:25 UTC                                        |
| Fault removed   | 2026-12-23 03:12:55 UTC                                        |
| Fault duration  | 90s                                                            |
| Verdict         | **PASS**: every alert fired and cleared                        |
| Time resolution | 5s (poll interval)                                             |

> **The page flapped. Added by hand from this run's timeline; the verdict above does not show it.** The
> page reached Alertmanager at +60 s, cleared at +65 s and came back at +85 s, while the fault ran until
> +90 s. The runner checks that an alert fires in time and clears after recovery, not that it stays on.
>
> The cause is the 5 m window (15 s in a drill). At one request a second it sees about 10 requests, and
> two cuts in ten is 20%, which is not over 20%. This run did not save the 5 m ratio, but the cut counts
> recovered from the 15 m series show two cuts in that window for two evaluations in a row, then three.
> The other conditions held: 15 m ratio 30% (needs over 20%), 13.5 cut streams (needs 10). The 1 h and 6 h
> pairs were still under their thresholds. The dip lasted about 10 s; the other 10 s was the alert's
> `for` running again.
>
> Predicted before the run: about 55 s. Before the 15 m tier: 105 s, a fail (2026-12-20).

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}`              | +50s    | +60s   | +60s     | 60s (90s)       | 15s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1144     | 1144 | 0   | 0   | 0      |
| fault    | 89       | 61   | 0   | 0   | 0      |
| recovery | 15       | 15   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1144     | 1144     | 0         | 0   | 0      | 0         | 245 ms   | 509 ms   |
| fault    | 86       | 61       | 25        | 0   | 0      | 3         | 73 ms    | 280 ms   |
| recovery | 15       | 15       | 0         | 0   | 0      | 0         | 73 ms    | 75 ms    |

What each SLI saw over the drill (120s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs both windows of a pair over their burn rate: 14.4x the budget on 1h/5m or 6x on 6h/30m, and for stream-completion also 20x on 15m/5m with at least 10 cut streams.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | 40.0%            |
| llm-gateway-ttft              | 0.2%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 118                                                                                                             |
| upstream errors by reason                 | connect: 2, mid_stream: 26                                                                                           |
| fallbacks by reason                       | connect: 2                                                                                                           |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                                                                                 |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -1145s | phase    | scenario flaky-stream                                                                            |
| -1140s | phase    | settled: target up, expected alerts quiet                                                        |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                            |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream                         |
| +50s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} pending                  |
| +60s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] active     |
| +60s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} firing                   |
| +60s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} after 60s                   |
| +65s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] cleared    |
| +85s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] active     |
| +90s   | recovery | fault removed                                                                                    |
| +100s  | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active |
| +105s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] cleared    |
| +105s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} 15s after recovery          |
| +105s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream. The first alert reached Alertmanager after 60s; the last cleared 15s after the fault was removed. Verdict: pass.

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
