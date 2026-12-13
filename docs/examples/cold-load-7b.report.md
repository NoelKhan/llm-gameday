# Gameday: cold-load-7b - FAIL

cold-load with a 7B primary. The 1.5B run did not page: that model reloads in about half a second. Here Ollama evicts qwen2.5:7b every 8 s and loads mistral:7b-instruct in between, as when another app on the same Mac asks for its own 7B model. Hypothesis: a 7B reload takes seconds, so most requests miss the 1 s TTFT threshold and the TTFT SLO pages; status codes stay clean (a reload stays under the 8 s first-token timeout). The load is one request at a time: with two in flight, Ollama serves the 7B one at a time and the queued request alone misses 1 s (the first attempt paged in its baseline).

|                 |                                                                                          |
| --------------- | ---------------------------------------------------------------------------------------- |
| Fault           | Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between |
| Started         | 2026-12-13 15:56:28 UTC                                                                  |
| Fault injected  | 2026-12-13 15:57:13 UTC                                                                  |
| Fault removed   | 2026-12-13 15:59:13 UTC                                                                  |
| Fault duration  | 120s                                                                                     |
| Verdict         | **FAIL**: SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}: never fired within 90s         |
| Time resolution | 5s (poll interval)                                                                       |

## Alerts

Time to detect (TTD) runs from fault start to the first poll that finds the alert active in Alertmanager. Time to recover (TTR) runs from fault removal to the first poll where it is gone from Alertmanager and no longer firing in Prometheus.

| Alert                                                                      | Pending | Firing | Notified | TTD (budget)    | TTR (budget) | Result                                  |
| -------------------------------------------------------------------------- | ------- | ------ | -------- | --------------- | ------------ | --------------------------------------- |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}`                           | -       | -      | -        | - (90s)         | - (150s)     | FAIL: never fired within 90s            |
| `SLOErrorBudgetBurnPage{slo="llm-gateway-availability"}` (must stay quiet) | -       | -      | -        | - (watched 90s) | -            | pass: stayed quiet for 90s, as expected |

## Load

| Phase    | Requests | 2xx | 4xx | 5xx | Errors |
| -------- | -------- | --- | --- | --- | ------ |
| baseline | 23       | 23  | 0   | 0   | 0      |
| fault    | 42       | 42  | 0   | 0   | 0      |

## LLM findings

What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 and stopped early. TTFT is measured by the client.

| Phase    | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |
| -------- | -------- | -------- | --------- | --- | ------ | --------- | -------- | -------- |
| baseline | 23       | 23       | 0         | 0   | 0      | 0         | 72 ms    | 185 ms   |
| fault    | 42       | 42       | 0         | 0   | 0      | 0         | 176 ms   | 4544 ms  |

What each SLI saw over the drill (150s, from just before the fault): the highest 5m-window error ratio (15s at drill scale). A page needs 14.4x the budget on both windows of a pair.

| SLO                           | Peak error ratio |
| ----------------------------- | ---------------- |
| llm-gateway-availability      | -                |
| llm-gateway-stream-completion | -                |
| llm-gateway-ttft              | 50.0%            |
| llm-gateway-tokens-per-second | 0.0%             |

| Gateway counter (increase over the drill) | Value                 |
| ----------------------------------------- | --------------------- |
| requests by status code                   | 200: 56               |
| upstream errors by reason                 | none                  |
| fallbacks by reason                       | none                  |
| breaker state changes by target           | proxied/qwen2.5:7b: 0 |
| 5s samples with the breaker open          | none                  |

## Timeline

Offsets are from fault injection.

| Offset | Kind     | Event                                                                                              |
| ------ | -------- | -------------------------------------------------------------------------------------------------- |
| -45s   | phase    | scenario cold-load-7b                                                                              |
| -45s   | alert    | Alertmanager: SLOErrorBudgetBurnTicket[slo=llm-gateway-ttft,severity=ticket] active                |
| -45s   | phase    | settled: target up, expected alerts quiet                                                          |
| -45s   | phase    | baseline for 45s under load (0.5 rps)                                                              |
| +3s    | fault    | injected: Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between |
| +120s  | recovery | stopped evicting qwen2.5:7b after 15 evictions                                                     |
| +120s  | recovery | fault removed                                                                                      |
| +121s  | phase    | verdict: fail (SLOErrorBudgetBurnPage{slo="llm-gateway-ttft"}: never fired within 90s)             |

## Postmortem draft

### Summary

A planned drill injected: Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between. The first alert reached Alertmanager after -; the last cleared - after the fault was removed. Verdict: fail.

### Impact

_Who or what was affected and for how long (see the load table above)._

### Detection

_Did the right alert fire? Was it fast enough for the user impact? Was anything noisy?_

### Response and recovery

_What would the on-call person do with this alert and its runbook? Would it have worked?_

### Root cause

Injected on purpose: Ollama evicts qwen2.5:7b every 8s (keep_alive 0), loading mistral:7b-instruct in between.

### What went well / what to improve

-

### Action items

| Action | Owner | Due |
| ------ | ----- | --- |
|        |       |     |
