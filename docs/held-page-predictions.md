# Predictions for the held page (written before the drills, 2026-12-24)

Two changes since the 2026-12-23 runs: the stream-completion page is held for 5 m after its condition
clears (`pageKeepFiringFor`, 15 s at drill scale), and llm-gateway exports its error counters at zero
from the start (findings 11 and 12). The faults and budgets are unchanged.

| Scenario              | Page              | Last run (TTD / TTR) | Predicted TTD                     | Predicted TTR | Flap                                                                   |
| --------------------- | ----------------- | -------------------- | --------------------------------- | ------------- | ---------------------------------------------------------------------- |
| `flaky-stream`        | stream-completion | 60s / 15s, flapped   | 55-60 s (one more cut is counted) | about 30 s    | none; the simulation still gives about 6-16% of runs                   |
| `flaky-stream-half`   | stream-completion | 45s / 25s            | 40-45 s                           | about 40 s    | none                                                                   |
| `mid-stream-cut-solo` | availability      | 55s / 110s           | about 55 s                        | about 110 s   | none; stream-completion stays quiet, with one or two more cuts counted |

**One run without a flap proves little.** The same simulation gives a 40-50% chance of no flap in
`flaky-stream` without the hold. The proof that a dip no longer clears the page is the promtool test in
slo-compiler (`test_a_dip_does_not_clear_the_page`), which fails without the hold. The drills check the
cost, and that nothing else changed.

## What happened (drills run 2026-12-24, 16:00-17:05, after the text above was committed)

| Scenario              | TTD / TTR    | Against the prediction                                                              |
| --------------------- | ------------ | ----------------------------------------------------------------------------------- |
| `flaky-stream`        | 50 s / 30 s  | paged 5 s sooner than the range; cleared as predicted; dipped once and did not flap |
| `flaky-stream-half`   | 45 s / 30 s  | paged as predicted; cleared 10 s sooner                                             |
| `mid-stream-cut-solo` | 55 s / 100 s | paged as predicted; cleared 10 s sooner; stream-completion stayed quiet             |

Times are read off a 5 s poll, so a difference of one step means little. The drills turned out to prove more
than expected about the hold: in `flaky-stream` Prometheus reported the page as `keepFiringSince` while the
fault was still on. Without the hold that dip would have cleared it. It is still one dip in one run, and the
simulation still expects a flap in some runs.
