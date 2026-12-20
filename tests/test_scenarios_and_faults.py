import json

import pytest
from conftest import SCENARIOS
from gameday.clients import Docker, Toxiproxy
from gameday.faults import ProxyDown
from gameday.scenario import ScenarioError
from gameday.transport import Response

from llm_gameday import scenarios as scen
from llm_gameday.faults import Ollama, OllamaEvict, Toxic, build


def test_shipped_scenarios_parse():
    names = {scen.load(p).base.name for p in SCENARIOS.glob("*.yaml")}
    assert names == {
        "cold-load",
        "cold-load-7b",
        "flaky-stream",
        "flaky-stream-half",
        "mid-stream-cut",
        "mid-stream-cut-solo",
        "primary-down",
        "slow-tokens",
        "slow-upstream",
    }
    for p in SCENARIOS.glob("*.yaml"):
        s = scen.load(p)
        assert s.base.up_query == 'up{job="llm-gateway"}'
        assert s.base.load_path == "/v1/chat/completions"
        assert any(not e.quiet for e in s.base.expect)


def test_llm_scenario_defaults_and_checks():
    doc = {"name": "x", "fault": {"type": "toxic", "proxy": "ollama", "toxic": "limit_data"}, "expect": []}
    doc["expect"] = [{"alert": "A", "fires_within": "30s", "resolves_within": "30s"}]
    s = scen.parse(doc)
    assert s.load.model == "chat" and s.load.max_tokens == 64 and s.base.load_rps == 2
    with pytest.raises(ScenarioError, match="needs proxy and toxic"):
        scen.parse({**doc, "fault": {"type": "toxic", "proxy": "ollama"}})
    with pytest.raises(ScenarioError, match="needs model"):
        scen.parse({**doc, "fault": {"type": "ollama_evict"}})
    with pytest.raises(ScenarioError, match="toxicity"):
        scen.parse({**doc, "fault": {**doc["fault"], "toxicity": 1.5}})


class Recorder:
    def __init__(self):
        self.calls = []

    def request(self, service, method, url, body=None, headers=None):
        self.calls.append((service, method, url.split("/", 3)[-1], body))
        if url.endswith("/api/ps"):
            return Response(200, json.dumps({"models": [{"name": "m"}]}))
        return Response(200, "{}")


def test_toxic_adds_and_removes_the_named_toxic():
    t = Recorder()
    inj = Toxic(Toxiproxy(t, "http://tp"), "ollama", "limit_data", {"bytes": 1500})
    assert "limit_data (bytes=1500)" in inj.describe
    inj.inject(0)
    inj.recover(1)
    assert [(c[1], c[2]) for c in t.calls] == [
        ("DELETE", "proxies/ollama/toxics/llm-gameday"),
        ("POST", "proxies/ollama/toxics"),
        ("DELETE", "proxies/ollama/toxics/llm-gameday"),
    ]
    assert t.calls[1][3]["attributes"] == {"bytes": 1500} and t.calls[1][3]["stream"] == "downstream"
    assert t.calls[1][3]["toxicity"] == 1.0


def test_toxic_on_a_share_of_connections():
    t = Recorder()
    inj = Toxic(Toxiproxy(t, "http://tp"), "ollama", "limit_data", {"bytes": 1500}, toxicity=0.3)
    assert inj.describe.endswith("on 30% of connections")
    inj.inject(0)
    assert t.calls[1][3]["toxicity"] == 0.3


def test_ollama_evict_repeats_on_its_clock_and_cleans_up():
    t = Recorder()
    logs = []
    inj = OllamaEvict(Ollama(t, "http://o"), "m", 4, "other", lambda k, m: logs.append((k, m)))
    inj.inject(100)
    assert inj.next_due() == 104
    inj.tick(102)  # not due yet
    inj.tick(104)
    inj.recover(105)
    bodies = [c[3] for c in t.calls]
    assert bodies[:4] == [
        {"model": "m", "keep_alive": 0, "stream": False},
        {"model": "other", "keep_alive": "30s", "stream": False},
        {"model": "m", "keep_alive": 0, "stream": False},
        {"model": "other", "keep_alive": "30s", "stream": False},
    ]
    assert bodies[-1] == {"model": "other", "keep_alive": 0, "stream": False}
    assert inj.evictions == 2 and inj.next_due() is None
    assert any("after 2 evictions" in m for _, m in logs)
    assert Ollama(t, "http://o").loaded() == ["m"]


def test_build_falls_back_to_gameday_faults():
    s = scen.load(SCENARIOS / "primary-down.yaml")
    t = Recorder()
    inj = build(s.base.fault, Toxiproxy(t, "http://tp"), Docker(dry=True), Ollama(t, "http://o"), lambda k, m: None)
    assert isinstance(inj, ProxyDown)
    s = scen.load(SCENARIOS / "cold-load.yaml")
    inj = build(s.base.fault, Toxiproxy(t, "http://tp"), Docker(dry=True), Ollama(t, "http://o"), lambda k, m: None)
    assert isinstance(inj, OllamaEvict) and inj.every == 4
