"""Replay real drills (recorded against the live stack with `llm-gameday run --record`) on a fake clock.

The recordings pin the Prometheus, Alertmanager, Toxiproxy and Ollama API shapes and the timings the
drills measured. The first run is kept as it failed: it is the hypothesis the drills disproved.
"""

import pytest
from conftest import FIXTURES, SCENARIOS
from gameday.clients import Alertmanager, Docker, Grafana, Prometheus, Toxiproxy
from gameday.runner import Runner
from gameday.transport import FakeClock, ReplayTransport

from llm_gameday import findings
from llm_gameday import scenarios as scen
from llm_gameday.faults import Ollama, build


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
    s = scen.load(SCENARIOS / "mid-stream-cut-solo.yaml").base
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
