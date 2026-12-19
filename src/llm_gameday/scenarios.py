"""Scenario files: gameday-in-a-box's format plus LLM fault types and the chat load's settings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from gameday import scenario as scen

from .faults import FAULT_TYPES

UP_QUERY = 'up{job="llm-gateway"}'


@dataclass
class ChatLoadSpec:
    model: str = "chat"
    max_tokens: int = 64
    workers: int = 4


@dataclass
class LLMScenario:
    base: scen.Scenario
    load: ChatLoadSpec


def parse(doc: dict, source: str = "") -> LLMScenario:
    if not isinstance(doc, dict):
        raise scen.ScenarioError("scenario must be a mapping")
    doc = dict(doc)
    doc.setdefault("up_query", UP_QUERY)
    load = dict(doc.get("load") or {})
    load.setdefault("path", "/v1/chat/completions")
    load.setdefault("rps", 2)
    doc["load"] = load
    base = scen.parse(doc, source, FAULT_TYPES)
    p = base.fault.params
    if base.fault.type == "toxic" and ("proxy" not in p or "toxic" not in p):
        raise scen.ScenarioError("fault toxic needs proxy and toxic (a Toxiproxy toxic type)")
    if base.fault.type == "toxic" and not 0 < float(p.get("toxicity", 1.0)) <= 1:
        raise scen.ScenarioError("fault toxic: toxicity must be in (0, 1]")
    if base.fault.type == "ollama_evict" and "model" not in p:
        raise scen.ScenarioError("fault ollama_evict needs model")
    spec = ChatLoadSpec(
        model=str(load.get("model", "chat")),
        max_tokens=int(load.get("max_tokens", 64)),
        workers=int(load.get("workers", 4)),
    )
    return LLMScenario(base, spec)


def load(path: Path) -> LLMScenario:
    return parse(yaml.safe_load(Path(path).read_text()), str(path))
