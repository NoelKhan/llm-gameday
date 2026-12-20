# Gameday: flaky-stream - FAIL

A middlebox between the gateway and Ollama resets every keep-alive connection after 25 kB (a per-connection byte cap, as some proxies and VPNs have). A 32-token answer is about 9 kB, so roughly every third response is cut after its first byte and the rest complete. (A 45 kB cap, about one in six cut, paged in 55 s on a fresh stack; with a full hour of history that rate needs about 54 production minutes, ~160 s at drill scale, so it cannot meet a 90 s budget.) The gateway cannot fall back once it has started streaming, and the breaks are spread out, so the breaker (3 consecutive failures) rarely opens. Hypothesis: the stream-completion SLO pages; the status-code SLO stays quiet because every cut response already went out as 200.

|                 |                                                                                                     |
| --------------- | --------------------------------------------------------------------------------------------------- |
| Fault           | toxiproxy limit_data (bytes=25000) on proxy ollama, downstream                                      |
| Started         | 2026-12-20 00:11:51 UTC                                                                             |
| Fault injected  | 2026-12-20 00:30:56 UTC                                                                             |
| Fault removed   | 2026-12-20 00:32:41 UTC                                                                             |
| Fault duration  | 105s                                                                                                |
| Verdict         | **FAIL**: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}: fired after 105s, budget 90s |
| Time resolution | 5s (poll interval)                                                                                  |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}`              | +95s    | +105s  | +105s    | 105s (90s)      | 20s (150s)   | FAIL: fired after 105s, budget 90s      |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx  | 4xx | 5xx | Errors |
| -------- | -------- | ---- | --- | --- | ------ |
| baseline | 1144     | 1144 | 0   | 0   | 0      |
| fault    | 105      | 71   | 0   | 0   | 0      |
| recovery | 20       | 20   | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 1144     | 1144     | 0         | 0   | 0      | 0         | 393 ms   | 591 ms   |
| fault    | 104      | 71       | 33        | 0   | 0      | 1         | 46 ms    | 52 ms    |
| recovery | 20       | 20       | 0         | 0   | 0      | 0         | 43 ms    | 46 ms    |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | 40.0%            |
| llm-gateway-ttft              | 0.0%             |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                                                                                                                |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| requests by status code                   | 200: 150                                                                                                             |
| upstream errors by reason                 | connect: 0, mid_stream: 33                                                                                           |
| fallbacks by reason                       | connect: 0                                                                                                           |
| breaker state changes by target           | direct/hf.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0, proxied/hf.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M: 0 |
| 5s samples with the breaker open          | none                                                                                                                 |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                                     |
| ------ | -------- | --------------------------------------------------------------------------------------------------------- |
| -1145s | phase    | scenario flaky-stream                                                                                     |
| -1140s | phase    | settled: target up, expected alerts quiet                                                                 |
| -1140s | phase    | baseline for 1140s under load (1 rps)                                                                     |
| +0s    | fault    | injected: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream                                  |
| +95s   | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} pending                           |
| +100s  | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-stream-completion,severity=ticket] active          |
| +105s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] active              |
| +105s  | alert    | Prometheus: SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} firing                            |
| +105s  | alert    | detected SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} after 105s                           |
| +105s  | recovery | fault removed                                                                                             |
| +125s  | alert    | Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] cleared             |
| +125s  | alert    | resolved SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"} 20s after recovery                   |
| +125s  | phase    | verdict: fail (SLOErrorBudgetBurnPage{slo="llm-gateway-stream-completion"}: fired after 105s, budget 90s) |

## Postmortem draft

### Summary

A planned drill injected: toxiproxy limit_data (bytes=25000) on proxy ollama, downstream. The first alert reached Alertmanager after 105s; the last cleared 20s after the fault was removed. Verdict: fail.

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
