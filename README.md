# llm-gameday

Chaos drills for a local LLM stack: [llm-gateway](https://github.com/NoelKhan/llm-gateway) in front
of Ollama. **Which burn-rate alerts page when the slow dependency is a model, and which stay silent?**

It points [gameday-in-a-box](https://github.com/NoelKhan/gameday-in-a-box)'s drill engine at the
gateway instead of a web API, and adds faults that only LLM serving has: a stream that breaks after
its first byte, a dead primary with a fallback route, and a model evicted from memory. The alerts
come from an OpenSLO file compiled by [slo-compiler](https://github.com/NoelKhan/slo-compiler)
into tested burn-rate rules on the gateway's own metrics. Each drill asserts which alert must fire,
which must stay quiet, and how fast, and writes a report with TTD, TTR and what users actually got.

## What the drills found

Real runs on an M4 Mac (24 GB) with Ollama on the host and Prometheus, Alertmanager and Toxiproxy
in Docker. Alert windows are compressed x20 (1h becomes 3m). Load is one streamed chat request a
second. Full reports: [docs/examples/](docs/examples/).

| Scenario              | Fault                                       | Pages?                                 | Users got                                   | Alert that fired (TTD / TTR)                    |
| --------------------- | ------------------------------------------- | -------------------------------------- | ------------------------------------------- | ----------------------------------------------- |
| `mid-stream-cut`      | every primary response cut after 1500 bytes | **no page** (stream SLO too)           | ~6% of answers cut off, the rest via backup | `LLMGatewayFallbackSustained` 45s / 60s         |
| `mid-stream-cut-solo` | the same, on a route with no fallback       | status-code SLO, on the breaker's 503s | 3 answers cut, then 97% `503 circuit_open`  | `SLOErrorBudgetBurnPage` availability 25s / 95s |
| `primary-down`        | primary refuses connections                 | no page, by design                     | every answer, from the fallback target      | `LLMGatewayFallbackSustained` 40s / 60s         |
| `cold-load`           | primary evicted every 4 s for 2 min         | **no page** (TTFT SLO too)             | every answer; TTFT p95 498 → 601 ms         | none                                            |
| `cold-load-7b`        | 7B primary evicted every 8 s                | **no page** (TTFT SLO too)             | every answer; TTFT p95 0.2 s → 1.1-4.5 s    | `LLMGatewayTTFTHigh` 53s / 55s                  |

### With a full history (2026-12-20)

The runs above started on an empty Prometheus after 45 s of traffic. These ones start after 19
minutes of normal traffic, so the 6 h window (18 min at drill scale) is full when the fault lands,
and the TTFT and tokens-per-second objectives are 99% instead of 95% (findings 9 and 10).

| Scenario              | Fault                                | Users got                                  | Alert that fired (TTD / TTR)                               | Result                |
| --------------------- | ------------------------------------ | ------------------------------------------ | ---------------------------------------------------------- | --------------------- |
| `slow-upstream`       | 2 s added to every upstream response | every answer; TTFT p95 0.5 s → 2.2 s       | `SLOErrorBudgetBurnPage` ttft 55s / 95s                    | pass                  |
| `slow-tokens`         | Ollama link capped at 2 kB/s         | every answer, at about 7 tokens per second | `SLOErrorBudgetBurnPage` tokens-per-second 80s / 25s       | pass                  |
| `mid-stream-cut-solo` | every response cut, no fallback      | 4 answers cut, then `503 circuit_open`     | `SLOErrorBudgetBurnPage` availability 50s / 100s           | pass                  |
| `cold-load-7b`        | 7B primary evicted every 8 s         | every answer; TTFT p95 0.2 s → 1.1 s       | `LLMGatewayTTFTHigh` 45s / 55s                             | pass                  |
| `flaky-stream`        | connections reset after 25 kB        | 33 of 104 answers cut, all status 200      | `SLOErrorBudgetBurnPage` stream-completion **105s** / 20s  | **fail** (budget 90s) |
| `flaky-stream-half`   | connections reset after 18 kB        | 38 of 89 answers cut, all status 200       | `SLOErrorBudgetBurnPage` stream-completion **90.2s** / 20s | **fail** (budget 90s) |

### With a faster page for cut streams (2026-12-23)

The two failures above led to an extra page window on the stream-completion SLO: over 20% of streams
cut across both 15 m and 5 m, with at least 10 cut. The thresholds come from
[detection-time and false-page tables](https://github.com/NoelKhan/slo-compiler/blob/main/docs/fast-page-tier.md),
and the predictions were committed before the drills ran. The faults and the 90 s budget are unchanged.

| Scenario              | Users got                              | Page              | Before (TTD / TTR)    | Predicted               | Now (TTD / TTR) | Result                                      |
| --------------------- | -------------------------------------- | ----------------- | --------------------- | ----------------------- | --------------- | ------------------------------------------- |
| `flaky-stream`        | 25 of 86 answers cut, all status 200   | stream-completion | 105s / 20s, **fail**  | about 55 s              | **60s** / 15s   | pass, but **the page flapped** (finding 11) |
| `flaky-stream-half`   | 40 of 90 answers cut, all status 200   | stream-completion | 90.2s / 20s, **fail** | about 50 s              | **45s** / 25s   | pass, page stayed on                        |
| `mid-stream-cut-solo` | 6 answers cut, then `503 circuit_open` | availability      | 50s / 100s, pass      | stream-completion quiet | 55s / 110s      | pass, stream-completion stayed quiet        |

One run each. No alert was even pending in any of the three 19-minute baselines (about 1,150
requests each). No stream was cut in them either, so that shows a healthy stack stays quiet, not that the
page tolerates a low rate of cuts. The false-page tables cover that on paper only.

### With the page held and the counters starting at zero (2026-12-24)

Findings 11 and 12 led to two more changes: the stream-completion page is held for 5 m (15 s in a drill)
after its condition clears, and llm-gateway exports its error counters at zero from the start. Same faults,
same budgets, [predictions written first](docs/held-page-predictions.md).

| Scenario              | Users got                              | Page              | Before (TTD / TTR) | Predicted    | Now (TTD / TTR) | Result                                  |
| --------------------- | -------------------------------------- | ----------------- | ------------------ | ------------ | --------------- | --------------------------------------- |
| `flaky-stream`        | 28 of 90 answers cut, all status 200   | stream-completion | 60s / 15s, flapped | 55-60s / 30s | **50s** / 30s   | pass, the page dipped but **stayed on** |
| `flaky-stream-half`   | 36 of 90 answers cut, all status 200   | stream-completion | 45s / 25s          | 40-45s / 40s | 45s / 30s       | pass, page stayed on                    |
| `mid-stream-cut-solo` | 6 answers cut, then `503 circuit_open` | availability      | 55s / 110s         | 55s / 110s   | 55s / 100s      | pass, stream-completion stayed quiet    |

One run each again. In `flaky-stream` the condition cleared about 3 s before the fault was removed and came
back within 10 s. Prometheus marks such an alert with `keepFiringSince`, so the recording shows that only the
hold kept the page on. A replay test pins it. The gateway counted at least as many cuts as the clients saw
in every run, so none was lost this time.

The question going in was the SLI trap: a stream that breaks mid-way was already sent with status
200, so an availability SLO on `gateway_requests_total{code=~"5.."}` cannot see it, and only
`gateway_upstream_errors_total{reason="mid_stream"}` can. The first drill was written to show the
stream-completion SLO paging where the status-code SLO stays silent. **It failed**, and the
reasons are the findings:

1. **The circuit breaker decides which SLI pages, not the SLI.** After 3 breaks the circuit opens.
   With a fallback target, traffic moves to it and one half-open trial every 30 s is cut again:
   about 6% of answers break, the stream-completion SLI peaks at 38% on its 15 s window and stays
   far below 14.4x on the 3 m one. Nothing pages, at any traffic level: the breaks are a fixed
   count per cooldown, so their share falls as traffic grows. Without a fallback, the open circuit
   answers `503`, and the _status-code_ SLO pages in 25 s on those 503s while the stream-completion
   SLO, built for this fault, stays quiet.
2. **Neither SLI alone counts what users saw.** The e2e stage (fake-ollama, no model) shows it
   exactly: 6 of 10 answers were bad, the status-code SLI counted 3 (the 503s) and the
   stream-completion SLI counted the other 3 (the breaks). The right SLI is their sum. slo-compiler
   takes one `bad` selector, so this needs grouped SLIs (its v2).
3. **A client hanging up tripped the breaker.** The first drill's gateway log showed `context
canceled` counted as a `mid_stream` upstream error and a breaker failure. Three impatient
   clients could cut a healthy backend off for 30 s. Fixed in llm-gateway with a test
   (`TestClientHangupIsNotAnUpstreamFailure`).
4. **Recovery outlasts the fault.** With no fallback, users kept getting 503s for up to one
   cooldown (30 s) after the backend was fixed, until a half-open trial succeeded. The page's TTR
   (95 s) includes it.
5. **A neighbour's model is a fault too.** Midway through, another app on the same Mac loaded
   `qwen2.5:7b` into the same Ollama. With no fault injected, baseline TTFT p50 went from 68 ms to
   1.1 s and the TTFT SLO (95% within 1 s) paged. The `cold-load` drill could not get a clean
   baseline while it ran, so it was rerun later on an idle Ollama.
6. **Evicting a small model is not an incident.** `cold-load` evicted the 1.5B Q4 primary every
   4 s for 2 minutes (30 evictions) on an otherwise idle Ollama. It expected the TTFT page. It got
   nothing: the model reloads from the page cache in about half a second, so most cold starts
   still beat the 1 s threshold. Client TTFT p95 went from 498 ms to 601 ms, the TTFT SLI peaked
   at 29% on its 15 s window (a page needs 72% on both windows of a pair), and every request
   returned 200. That run is kept as a failing replay test.
7. **A cold load costs one request per eviction, so it never pages.** `cold-load-7b` evicted
   `qwen2.5:7b` every 8 s (a reload takes ~3 s) and loaded `mistral:7b-instruct` in between.
   Users felt it: TTFT p95 went from 185 ms to 4.5 s. Nothing paged, because exactly one request
   per eviction was slow (15 evictions, 15 slow requests) and the next ones found the model warm.
   At 4 requests per eviction the slow share peaked at 50% on the 15 s window, short of 72%. The
   bad share is 1 / (requests per eviction), so more traffic hides it, the same shape as the
   breaker's one trial per cooldown in finding 1. A ratio SLO with a 95% target pages only if
   almost every request is cold; a TTFT p95 panel shows this fault at once.

   So llm-gameday adds a hand-written ticket next to the SLO, `LLMGatewayTTFTHigh`: TTFT p95 per
   target over the last minute above the SLO's own 1 s threshold, for 30 s. It means "more than 5%
   of requests are missing the target right now", whatever the budget says. On the rerun it fired
   in 53 s and cleared 55 s after the fault, with both pages quiet. Its first version used 2 s,
   taken from the 4.5 s run, and missed the next run, where reloads took 1-2 s (p95 1.1 s); that
   run is a failing replay test too. promtool tests pin both shapes and keep one cold start in
   thirty quiet.

8. **Two requests in flight on a 7B break a 1 s TTFT SLO with no fault at all.** The first 7B
   attempt ran two requests at once. Ollama served them one at a time, half of them queued for
   about a second, and the TTFT page fired 25 s into the baseline. The drill aborted as a false
   positive, and that run is kept as a replay test too. The second run used one request at a
   time (0.5 rps). A TTFT threshold is a property of the model and its concurrency, not of the
   gateway.
9. **A 95% SLO cannot page fast.** A page needs 14.4x burn, which for a 95% target means 72% bad
   over an hour. `slow-upstream` first ran against that target: every stream was 2 s late, and the
   TTFT page never fired in 90 s. Even a total breach takes about 43 production minutes to page.
   The TTFT and tokens-per-second objectives are now 99%, where a total breach needs about 9
   minutes, and both page inside the budget.
10. **A drill on an empty Prometheus flatters the alerts.** With a minute of history, the long
    windows hold little but the fault, so partial faults page far sooner than they would in
    production. `mid-stream-cut-solo` paged in 25 s that way and in 50 s with a full history. One
    stream in six cut paged in 55 s on a fresh stack; with a full history even one in three took
    105 s (35 production minutes) and missed its 90 s budget. `flaky-stream-half` cut 43% and paged
    at 90.2 s, a miss too. An hour of good traffic has to be outweighed first, so no partial
    break we tried paged in time. The 15 m window added on 2026-12-23 closes that gap at about one
    stream in three and above. At 20% cut and below nothing changed: by calculation the page still
    takes 45 production minutes or more.
11. **The faster page flaps at low traffic.** In `flaky-stream` it fired at 60 s, cleared at 65 s and
    came back at 85 s, with the fault still on. The drill passed, because the runner checks when an
    alert fires and clears, not whether it stays on. The minimum of 10 cut streams was not the cause: the
    count held at 13.5 and the 15 m ratio at 30%. It was the 5 m window, 15 s in a drill, which
    sees about 10 requests at one a second: two cuts instead of three is 20%, and the page needs over
    20%. The dip lasted about 10 s, and the alert's `for` ran again after it. With 44% cut the page stayed
    on, but that fault cuts streams almost regularly; random cuts at that rate would dip in about one
    window in nine. A drill at 1 request a second has the window counts of 1 request every 20 s in
    production, so expect this on quiet services. At 1 request a second the 5 m window holds 300
    requests. By calculation, not measurement, a dip is then under 1 in 10,000 windows at 30% cut, but
    still about 1 in 5 at 22%. The thresholds were not changed afterwards. Since 2026-12-24 the page is held for 5 m
    after its condition clears (`pageKeepFiringFor`, 15 s in a drill), so most such dips no longer clear
    it: the next `flaky-stream` run dipped too, and the page stayed on. It also clears that much later
    after a real recovery.
12. **A counter that starts at its first failure hides its first failures.** llm-gateway did not export
    `gateway_upstream_errors_total{reason="mid_stream"}` until the first stream is cut, and Prometheus
    cannot see an increase in a series that has just appeared. So every cut before the first scrape that
    saw the new series was lost: one in each flaky-stream run, two of six in `mid-stream-cut-solo`. It applied to the runs before and after alike. Fixed in
    llm-gateway with a test: for every target in a route, the counters now start at zero.

## Quick start

You need Docker, Ollama on `:11434` with the two Qwen2.5-1.5B GGUF models in
`config/gateway.yaml` (plus `qwen2.5:7b` and `mistral:7b-instruct` for `cold-load-7b`), Python 3.10+, Go, and an [llm-gateway](https://github.com/NoelKhan/llm-gateway) checkout next to this
folder (`git clone https://github.com/NoelKhan/llm-gateway ../llm-gateway`) or `LLM_GATEWAY_DIR`
pointing at one. The replay tests (`ci/run.sh --fast`) need none of that.

```bash
ci/run.sh --fast                                  # venv, lint, rule checks, replay tests
make up                                           # toxiproxy, prometheus, alertmanager + gateway
make drill SCENARIO=scenarios/mid-stream-cut.yaml # one drill, report in runs/<stamp>-<name>/
make down
make trap                                         # the SLI trap on fake-ollama, no Docker or model
```

## A scenario

```yaml
name: mid-stream-cut
load: { rps: 1, model: chat, max_tokens: 32, workers: 2 } # streamed chat through the gateway
baseline: 45s
fault:
  type: toxic # or proxy_down, latency, ollama_evict (model, every, also_load)
  proxy: ollama
  toxic: limit_data
  attributes: { bytes: 1500 }
  hold_max: 2m
expect:
  - alert: LLMGatewayFallbackSustained
    fires_within: 90s
    resolves_within: 120s
  - alert: SLOErrorBudgetBurnPage
    labels: { slo: llm-gateway-stream-completion }
    fires_within: 90s
    quiet: true # must NOT reach Alertmanager in the first 90s
```

## How it fits together

```
load (ChatLoad) ──> llm-gateway :18188 ──> proxied :21434 (Toxiproxy, Docker) ──> Ollama :11434
                         │            └──> direct ───────────────────────────────> Ollama :11434
                         └── /metrics <── Prometheus :29090 (drill rules) ──> Alertmanager :29093
runner (gameday-in-a-box) polls both, injects the fault, records every API call
```

- `slo/llm-gateway.yaml`: four SLOs. Availability (5xx status codes) and stream completion
  (`reason="mid_stream"`) are two answers to "did the user get an answer?"; TTFT (99% within 1 s)
  and a tokens-per-second floor (99% above 10 tok/s) cover speed. Stream completion alone has the
  faster 15 m page, because a cut stream cannot fall back and no other alert sees it.
- `config/slo/`: slo-compiler's rules and its promtool tests, verbatim. `config/rules/drill/`:
  the same rules with windows divided by 20. `config/rules/llm-gameday.rules.yml`: the hand-written
  fallback ticket, because a working fallback keeps every user-facing SLO green.
- `src/llm_gameday/`: LLM faults (`toxic`, `ollama_evict`), a streaming load that counts a 200
  without `[DONE]` as truncated, the findings collected from Prometheus after each drill, and the
  CLI. The runner, clients, record/replay and report come from gameday-in-a-box.

## CI

`ci/run.sh --fast` (and the GitHub workflow) runs ruff, scenario validation, a staleness check of
the drill rules, promtool checks and slo-compiler's promtool tests, then pytest. The replay tests
run recordings of the real drills above through the runner on a fake clock, including the failed
first run. The full `ci/run.sh` adds `e2e` (builds llm-gateway and fake-ollama and runs the SLI
trap) and `drill` (one live `mid-stream-cut` with deadlines doubled). Both skip cleanly without
Go, Docker, Ollama or the models.

## Honest limits

- Drill rules divide the windows by 20 but not the minimum of 10 cut streams, so at 1 request a second
  that minimum weighs as it would at 1 every 20 s in production. It could delay a drill's page by about
  one cut. It did not here: the count passed 10 at the same evaluation as the ratio passed 20%.
- One Mac, one Ollama shared with whatever else runs on it. Another app's 7B model moved TTFT by
  more than any injected fault did. The `cold-load` drills ran on an idle Ollama, one eviction
  rate each (4 s for the 1.5B, 8 s for the 7B), at one traffic level.
- One TTFT SLO covers every route. The 7B route needed its own load (one request at a time) to
  have a clean baseline under the 1 s threshold the 1.5B routes use.
- Drill mode is a model of production timing: 5 s polls, x20 windows. The 30 s breaker cooldown is
  not compressed, so breaker effects look larger next to the alert windows than they would in
  production.
- The ticket alerts fire as a side effect of short Prometheus history (the 3d window holds only
  minutes). The reports show them; the scenarios don't assert on them.
- Memory pressure past the 16 GB model budget is not drilled: it can hang the whole Mac.
- No flight-recorder traces yet: the reports link counters and the gateway log, not spans.

## Layout

```
compose.yaml          toxiproxy, prometheus, alertmanager   scenarios/      the drills
config/               gateway, prometheus, alertmanager, toxiproxy, slo/ (compiled), rules/ (drill + hand)
slo/llm-gateway.yaml  SLO source                            src/llm_gameday/ faults, load, findings, trap, cli
scripts/stack.sh      up/down (builds and runs the gateway) tests/          unit + replay tests, fixtures
ci/                   run.sh, e2e.sh, drill.sh               docs/examples/  reports from real drills
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md).
[ROADMAP.md](ROADMAP.md) lists what is next. MIT licence.
