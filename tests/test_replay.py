"""Replay real drills (recorded against the live stack with `llm-gameday run --record`) on a fake clock.

The recordings pin the Prometheus, Alertmanager, Toxiproxy and Ollama API shapes and the timings the
drills measured. The first run is kept as it failed: it is the hypothesis the drills disproved.
"""

import dataclasses
import json

import pytest
import yaml
from conftest import FIXTURES, SCENARIOS
from gameday.clients import Alertmanager, Docker, Grafana, Prometheus, Toxiproxy
from gameday.runner import Runner
from gameday.transport import FakeClock, ReplayTransport

from llm_gameday import findings
from llm_gameday import scenarios as scen
from llm_gameday.faults import Ollama, build


def as_recorded(name: str, baseline: float = 45):
    """A shipped scenario as it was when its fixture was recorded: the 2026-12-13 runs used a 45 s
    baseline on a fresh stack; the scenarios now warm up for 19 min first."""
    return dataclasses.replace(scen.load(SCENARIOS / f"{name}.yaml").base, baseline=baseline)


def replay(fixture: str, scenario):
    clock = FakeClock()
    t = ReplayTransport.load(FIXTURES / fixture, clock)
    holder = {}
    inj = build(
        scenario.fault,
        Toxiproxy(t, "http://x"),
        Docker(dry=True),
        Ollama(t, "http://x"),
        lambda k, m: holder["r"].log(k, m),
    )
    prom = Prometheus(t, "http://x")
    runner = Runner(scenario, prom, Alertmanager(t, "http://x"), Grafana(t, ""), inj, clock, echo=lambda _m: None)
    holder["r"] = runner
    result = runner.run()
    return result, findings.collect(prom, result.to_dict())


def test_first_run_kept_as_it_failed():
    """Hypothesis: a stream cut on every response pages the stream-completion SLO. With a fallback
    target the breaker opened after the first breaks and let one trial through every 30s, so the
    stream-completion page never fired. The status-code SLO stayed quiet, as expected."""
    doc = scen.load(SCENARIOS / "mid-stream-cut.yaml")
    old = scen.parse(
        {
            "name": "mid-stream-cut",
            "load": {"rps": 2, "model": "chat"},
            "baseline": "45s",
            "fault": {"type": "toxic", "proxy": "ollama", "toxic": "limit_data", "attributes": {"bytes": 1500}},
            "expect": [
                {
                    "alert": "SLOErrorBudgetBurnPage",
                    "labels": {"slo": "llm-gateway-stream-completion"},
                    "fires_within": "90s",
                    "resolves_within": "150s",
                },
                {
                    "alert": "SLOErrorBudgetBurnPage",
                    "labels": {"slo": "llm-gateway-availability"},
                    "fires_within": "90s",
                    "quiet": True,
                },
            ],
        }
    )
    assert doc.base.fault.params == old.base.fault.params
    r, _ = replay("mid-stream-cut-first-run.jsonl", old.base.scaled(1))
    assert r.verdict == "fail"
    completion, availability = r.outcomes
    assert completion.notified_at is None and completion.pending_at is not None
    assert "never fired within 90s" in completion.reason
    assert availability.passed


def test_primary_down_falls_back_without_paging():
    s = scen.load(SCENARIOS / "primary-down.yaml").base
    r, _ = replay("primary-down-pass.jsonl", s)
    assert r.verdict == "pass", r.reason
    ticket, availability, completion = r.outcomes
    assert ticket.ttd == pytest.approx(40, abs=5.5) and ticket.ttr == pytest.approx(60, abs=5.5)
    assert availability.passed and availability.ttd is None
    assert completion.passed and completion.ttd is None


def test_mid_stream_cut_with_fallback_pages_nothing():
    """Every response from the primary breaks after 1500 bytes. The breaker opens after the first
    breaks and traffic falls back; one half-open trial per 30s is cut again. Users lose about 6% of
    answers, the stream-completion SLI peaks on its short window, and no page fires."""
    s = scen.load(SCENARIOS / "mid-stream-cut.yaml").base
    r, llm = replay("mid-stream-cut-pass.jsonl", s)
    assert r.verdict == "pass", r.reason
    ticket, completion, availability = r.outcomes
    assert ticket.ttd == pytest.approx(45, abs=5.5) and ticket.ttr == pytest.approx(60, abs=5.5)
    assert completion.passed and availability.passed
    assert llm["requests_by_code"].get("503", 0) == 0
    assert llm["upstream_errors"]["mid_stream"] == pytest.approx(5, abs=1)
    assert llm["sli_peak"]["llm-gateway-availability"] == 0
    assert 0.2 < llm["sli_peak"]["llm-gateway-stream-completion"] < 0.6  # short window only


def test_mid_stream_cut_without_fallback_pages_on_the_breakers_503s():
    """The same cut with nowhere to fall back. The status-code SLO pages, but on the 503s the open
    circuit returns, not on the breaks; the stream-completion SLO stays quiet."""
    s = as_recorded("mid-stream-cut-solo")
    r, llm = replay("mid-stream-cut-solo-pass.jsonl", s)
    assert r.verdict == "pass", r.reason
    availability, completion = r.outcomes
    assert availability.ttd == pytest.approx(25, abs=5.5) and availability.ttr == pytest.approx(95, abs=5.5)
    assert completion.passed and completion.ttd is None
    assert llm["requests_by_code"]["503"] > 80
    assert llm["upstream_errors"]["mid_stream"] == pytest.approx(5, abs=1)


def test_cold_load_with_a_small_model_does_not_page():
    """Hypothesis: evicting the primary every 4s pages the TTFT SLO (95% within 1s). A 1.5B Q4
    model reloads from the page cache in about half a second, so most cold starts still beat 1s:
    client TTFT p95 went from 498ms to 601ms, the TTFT SLI peaked at 29% on its 15s window (a page
    needs 72% on both windows of a pair), and nothing paged. Status codes stayed clean."""
    s = scen.load(SCENARIOS / "cold-load.yaml").base
    r, llm = replay("cold-load-first-run.jsonl", s)
    assert r.verdict == "fail"
    ttft, availability = r.outcomes
    assert ttft.notified_at is None and "never fired within 90s" in ttft.reason
    assert availability.passed
    assert set(llm["requests_by_code"]) == {"200"}
    assert not llm["upstream_errors"] and not llm["fallbacks"]
    assert 0.2 < llm["sli_peak"]["llm-gateway-ttft"] < 0.72


COLD_LOAD_7B_FIRST_EXPECT = [
    {
        "alert": "SLOErrorBudgetBurnPage",
        "labels": {"slo": "llm-gateway-ttft"},
        "fires_within": "90s",
        "resolves_within": "150s",
    },
    {
        "alert": "SLOErrorBudgetBurnPage",
        "labels": {"slo": "llm-gateway-availability"},
        "fires_within": "90s",
        "quiet": True,
    },
]


def cold_load_7b_as_first_written(**load):
    doc = yaml.safe_load((SCENARIOS / "cold-load-7b.yaml").read_text())
    doc["expect"] = COLD_LOAD_7B_FIRST_EXPECT
    if load:
        doc["load"] = load
    return scen.parse(doc).base


def test_cold_load_7b_costs_one_slow_request_per_eviction():
    """Hypothesis: a 7B reload (~3 s) pages the TTFT SLO. Each eviction made exactly one request
    slow; the next ones found the model warm. Client TTFT p95 went from 185 ms to 4.5 s, but at 4
    requests per 8 s eviction the slow share peaked at 50% on the 15 s window, short of the 72% a
    page needs. The bad share is 1 / (requests per eviction), so more traffic hides it."""
    r, llm = replay("cold-load-7b-first-run.jsonl", cold_load_7b_as_first_written())
    assert r.verdict == "fail"
    ttft, availability = r.outcomes
    assert ttft.notified_at is None and "never fired within 90s" in ttft.reason
    assert availability.passed
    assert set(llm["requests_by_code"]) == {"200"}
    assert 0.3 < llm["sli_peak"]["llm-gateway-ttft"] < 0.72


def test_two_requests_in_flight_on_a_7b_page_without_a_fault():
    """The first 7B attempt ran two requests at once. Ollama served them one at a time, so half the
    requests queued for about a second and the TTFT page fired 25 s into the baseline, before any
    fault. The drill aborted as a false positive."""
    s = cold_load_7b_as_first_written(rps=1, model="chat-7b", max_tokens=16, workers=2)
    r, _ = replay("cold-load-7b-queued-baseline.jsonl", s)
    assert r.verdict == "aborted"
    assert "before any fault" in r.reason


def test_cold_load_7b_ticket_at_2s_missed_faster_reloads():
    """The TTFT p95 ticket was first written with a 2 s threshold, from the run above. On the next
    run the 7B reloaded in 1-2 s: client TTFT p95 was 1.1 s, the ticket never fired, and only the
    SLO's slow ticket woke up. The threshold became the SLO's own 1 s."""
    r, _ = replay("cold-load-7b-ticket-at-2s.jsonl", scen.load(SCENARIOS / "cold-load-7b.yaml").base)
    assert r.verdict == "fail"
    ticket, ttft_page, availability = r.outcomes
    assert ticket.notified_at is None and "never fired within 90s" in ticket.reason
    assert ttft_page.passed and availability.passed


def test_cold_load_7b_fires_the_ttft_p95_ticket_and_pages_nothing():
    """One slow request per eviction (12 evictions, 12 requests over 1 s) puts TTFT p95 over the
    SLO's 1 s threshold while the ratio SLO stays below a page. The p95 ticket catches it."""
    s = as_recorded("cold-load-7b")
    r, llm = replay("cold-load-7b-pass.jsonl", s)
    assert r.verdict == "pass", r.reason
    ticket, ttft_page, availability = r.outcomes
    assert ticket.ttd == pytest.approx(53, abs=5.5) and ticket.ttr == pytest.approx(55, abs=5.5)
    assert ttft_page.passed and ttft_page.ttd is None
    assert availability.passed and availability.ttd is None
    assert set(llm["requests_by_code"]) == {"200"}


# The 2026-12-20 runs: 19 min of normal traffic first, so every burn-rate window is full when the
# fault starts, and 99% objectives for TTFT and tokens per second.


@pytest.mark.parametrize(
    ("name", "ttd", "ttr"),
    [
        ("slow-upstream", 55, 95),
        ("slow-tokens", 80, 25),
        ("mid-stream-cut-solo", 50, 100),
        ("cold-load-7b", 45, 55),
    ],
)
def test_warm_history_drills_pass(name, ttd, ttr):
    r, _ = replay(f"{name}-warm-pass.jsonl", scen.load(SCENARIOS / f"{name}.yaml").base)
    assert r.verdict == "pass", r.reason
    alert, *quiet = r.outcomes
    assert alert.ttd == pytest.approx(ttd, abs=5.5) and alert.ttr == pytest.approx(ttr, abs=5.5)
    assert quiet and all(o.passed and o.ttd is None for o in quiet)


def test_flaky_stream_pages_too_late_with_a_full_history():
    """Hypothesis: one stream in three cut pages the stream-completion SLO within 90 s. It paged,
    but after 105 s: the fault has to outweigh an hour of good traffic first. The budget was not
    widened to make it pass. The breaker never opened, and the status-code SLO saw nothing."""
    r, llm = replay("flaky-stream-warm-late.jsonl", scen.load(SCENARIOS / "flaky-stream.yaml").base)
    assert r.verdict == "fail"
    completion, availability = r.outcomes
    assert completion.ttd == pytest.approx(105, abs=5.5) and "budget 90s" in completion.reason
    assert availability.passed and availability.ttd is None
    assert set(llm["requests_by_code"]) == {"200"}


def test_flaky_stream_half_pages_right_at_the_budget():
    """43% of streams cut. The live run paged after 90.19 s against a 90 s budget, and its report is
    a FAIL (docs/examples/flaky-stream-half.report.md). The fake clock polls at exactly 90.0 s, so a
    replay cannot show the 0.19 s miss: this pins the timing, not the verdict."""
    r, _ = replay("flaky-stream-half-warm.jsonl", scen.load(SCENARIOS / "flaky-stream-half.yaml").base)
    completion, availability = r.outcomes
    assert completion.ttd == pytest.approx(90, abs=1)
    assert availability.passed and availability.ttd is None


# The 2026-12-23 runs: the same faults and budgets, with the 15 m / 20x page tier on stream completion.


@pytest.mark.parametrize(
    ("fixture", "name", "ttd", "ttr"),
    [
        ("flaky-stream-fast-page", "flaky-stream", 60, 15),
        ("flaky-stream-half-fast-page", "flaky-stream-half", 45, 25),
        ("mid-stream-cut-solo-fast-page", "mid-stream-cut-solo", 55, 110),
        # 2026-12-24: the same again, with the page held for 5 m (15 s here) and the counters starting at zero
        ("flaky-stream-held-page", "flaky-stream", 50, 30),
        ("flaky-stream-half-held-page", "flaky-stream-half", 45, 30),
        ("mid-stream-cut-solo-held-page", "mid-stream-cut-solo", 55, 100),
    ],
)
def test_fast_page_tier_drills_pass(fixture, name, ttd, ttr):
    r, _ = replay(f"{fixture}.jsonl", scen.load(SCENARIOS / f"{name}.yaml").base)
    assert r.verdict == "pass", r.reason
    alert, *quiet = r.outcomes
    assert alert.ttd == pytest.approx(ttd, abs=5.5) and alert.ttr == pytest.approx(ttr, abs=5.5)
    assert quiet and all(o.passed and o.ttd is None for o in quiet)


@pytest.mark.parametrize("run", ["fast-page", "held-page"])
@pytest.mark.parametrize("name", ["flaky-stream", "flaky-stream-half", "mid-stream-cut-solo"])
def test_no_alert_is_even_pending_in_the_19_minute_baseline(name, run):
    """Prometheus was asked for pending and firing alerts every 5 s. No stream was cut in the baseline,
    so this shows a healthy stack stays quiet, not that the page tolerates a low rate of cuts."""
    calls = [json.loads(line) for line in (FIXTURES / f"{name}-{run}.jsonl").read_text().splitlines()]
    injected = next(i for i, c in enumerate(calls) if c["service"] == "toxiproxy" and c["method"] == "POST")
    before = [c for c in calls[:injected] if c["path"] == "/api/v1/alerts"]
    assert len(before) >= 228  # 19 min at one poll every 5 s
    assert all(json.loads(c["body"])["data"]["alerts"] == [] for c in before)


def page_changes(fixture, name):
    """[(change, seconds after the fault started)] for the stream-completion page, and when the fault ended."""
    r, _ = replay(fixture, scen.load(SCENARIOS / f"{name}.yaml").base)
    page = "Alertmanager: SLOErrorBudgetBurnPage[slo=llm-gateway-stream-completion,severity=page] "
    changes = [(e.text.removeprefix(page), e.t - r.fault_at) for e in r.events if e.text.startswith(page)]
    return changes, r.recovered_at - r.fault_at


def test_flaky_stream_page_flaps_at_one_request_a_second():
    """Known limit, kept as it happened: the drill passed at 60 s, but the page cleared 5 s later and
    came back 20 s after that, with the fault still on. The 15 s window sees about 10 requests, so one
    cut fewer takes it to 20%. In the run with 44% cut the page stayed on."""
    changes, fault_end = page_changes("flaky-stream-fast-page.jsonl", "flaky-stream")
    assert [c for c, _ in changes] == ["active", "cleared", "active", "cleared"]
    assert [t for _, t in changes] == pytest.approx([60, 65, 85, 105], abs=2.5)
    assert changes[2][1] < fault_end < changes[3][1]  # it cleared and came back during the fault

    changes, fault_end = page_changes("flaky-stream-half-fast-page.jsonl", "flaky-stream-half")
    assert [c for c, _ in changes] == ["active", "cleared"]
    assert changes[0][1] < fault_end < changes[1][1]


def held_during_the_fault(fixture):
    """Polls, with the fault still on, where only the hold kept the page firing (Prometheus says so itself)."""
    calls = [json.loads(line) for line in (FIXTURES / fixture).read_text().splitlines()]
    toxics = [(i, c["method"]) for i, c in enumerate(calls) if c["service"] == "toxiproxy"]
    injected = next(i for i, method in toxics if method == "POST")
    removed = next(i for i, method in toxics if method == "DELETE" and i > injected)
    polls = [c for c in calls[injected:removed] if c["path"] == "/api/v1/alerts"]
    return [
        a
        for c in polls
        for a in json.loads(c["body"])["data"]["alerts"]
        if a["labels"]["alertname"] == "SLOErrorBudgetBurnPage" and a.get("keepFiringSince")
    ]


def test_the_hold_kept_the_page_on_through_a_dip():
    """The dip that cleared the page on 2026-12-23 came back on 2026-12-24, and the page stayed on."""
    dips = held_during_the_fault("flaky-stream-held-page.jsonl")
    assert dips and all(a["state"] == "firing" for a in dips)
    assert dips[0]["labels"]["slo"] == "llm-gateway-stream-completion"

    for name in ("flaky-stream", "flaky-stream-half"):
        changes, fault_end = page_changes(f"{name}-held-page.jsonl", name)
        assert [c for c, _ in changes] == ["active", "cleared"]
        assert changes[0][1] < fault_end < changes[1][1]
