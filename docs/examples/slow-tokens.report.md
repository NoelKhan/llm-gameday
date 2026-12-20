# Gameday: slow-tokens - PASS

Tokens reach the gateway at about 7 per second instead of ~100: Toxiproxy caps the Ollama link at 2 kB/s, and each streamed token is about 270 bytes. This reproduces the symptom of a model that fell back to CPU or shares the GPU with a heavier job (slow generation after a normal first token) at the network layer, so the drill is repeatable. Nothing fails and nothing times out. Hypothesis: the tokens-per-second SLO (99% of streams above 10 tok/s) pages; status codes stay clean.

|                 |                                                          |
| --------------- | -------------------------------------------------------- |
| Fault           | toxiproxy bandwidth (rate=2) on proxy ollama, downstream |
| Started         | 2026-12-19 23:50:44 UTC                                  |
| Fault injected  | 2026-12-20 00:09:54 UTC                                  |
| Fault removed   | 2026-12-20 00:11:24 UTC                                  |
| Fault duration  | 90s                                                      |
| Verdict         | **PASS**: every alert fired and cleared                  |
| Time resolution | 5s (poll interval)                                       |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-tokens-per-second"}`              | +70s    | +80s   | +80s     | 80s (90s)       | 25s (150s)   | pass: fired and cleared in time         |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1148     | 1148 | 0   | 0   | 0      |
| fault    | 40       | 40   | 0   | 0   | 0      |
| recovery | 26       | 26   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1148     | 1148     | 0         | 0   | 0      | 0         | 360 ms   | 584 ms   |
| fault    | 40       | 40       | 0         | 0   | 0      | 0         | 250 ms   | 353 ms   |
| recovery | 26       | 26       | 0         | 0   | 0      | 0         | 49 ms    | 582 ms   |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | -                |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 100.0%           |

| Gateway counter (increase over the drill) | Value                                                   |
| ----------------------------------------- | ------------------------------------------------------- |
| requests by status code                   | 200: 98                                                 |
| upstream errors by reason                 | none                                                    |
| fallbacks by reason                       | none                                                    |
| breaker state changes by target           | proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                    |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                            |
| ------ | -------- | ------------------------------------------------------------------------------------------------ |
| -1150s | phase    | scenario slow-tokens                                                                             |
| -1140s | phase    | settled: target up, expected alerts quiet                                                        |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                            |
| +0s    | fault    | injected: toxiproxy bandwidth (rate=2) on proxy ollama, downstream                               |
| +70s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-tokens-per-second"} pending                  |
| +80s   | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-tokens-per-second,severity=page] active     |
| +80s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-tokens-per-second"} firing                   |
| +80s   | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-tokens-per-second"} after 80s                   |
| +90s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-tokens-per-second,severity=ticket] active |
| +90s   | recovery | fault removed                                                                                    |
| +115s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-tokens-per-second,severity=page] cleared    |
| +115s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-tokens-per-second"} 25s after recovery          |
| +115s  | phase    | verdict: pass (every alert fired and cleared)                                                    |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy bandwidth (rate=2) on proxy ollama, downstream. The first alert reached Alertmanager after 80s; the last cleared 25s after the fault was removed. Verdict: pass.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: toxiproxy bandwidth (rate=2) on proxy ollama, downstream.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
