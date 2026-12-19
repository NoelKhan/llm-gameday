"""LLM fault injectors, on top of gameday-in-a-box's (latency, proxy_down, crash_loop).

- toxic: any Toxiproxy toxic on a proxy, e.g. `limit_data` to cut every response after N bytes,
  which is a stream that breaks after its first byte. `toxicity` (0-1, default 1) applies it to
  that share of connections only, for intermittent faults.
- ollama_evict: unload a model from Ollama (keep_alive 0) every few seconds, optionally loading a
  second model in between, so requests pay a cold load. Calls go through the transport, so they
  are recorded and replayed like every other API call.
"""

from __future__ import annotations

from gameday import faults as gfaults
from gameday.clients import ApiError, Docker, Toxiproxy
from gameday.scenario import Fault
from gameday.transport import Transport, TransportError

FAULT_TYPES = frozenset({"toxic", "ollama_evict"})
TOXIC_NAME = "llm-gameday"


class Toxic(gfaults.Injector):
    def __init__(
        self,
        tp: Toxiproxy,
        proxy: str,
        toxic: str,
        attributes: dict,
        stream: str = "downstream",
        toxicity: float = 1.0,
    ):
        self.tp, self.proxy, self.toxic, self.attributes, self.stream = tp, proxy, toxic, dict(attributes), stream
        self.toxicity = float(toxicity)
        attrs = ", ".join(f"{k}={v}" for k, v in sorted(self.attributes.items()))
        share = "" if self.toxicity >= 1 else f" on {self.toxicity:.0%} of connections"
        self.describe = f"toxiproxy {toxic} ({attrs}) on proxy {proxy}, {stream}{share}"

    def inject(self, now):
        self.tp.remove_toxic(self.proxy, TOXIC_NAME)  # leftovers from an aborted run
        self.tp.add_toxic(
            self.proxy, TOXIC_NAME, self.toxic, self.attributes, stream=self.stream, toxicity=self.toxicity
        )

    def recover(self, now):
        self.tp.remove_toxic(self.proxy, TOXIC_NAME)


class Ollama:
    def __init__(self, transport: Transport, base: str):
        self.t, self.base = transport, base.rstrip("/")

    def keep_alive(self, model: str, keep_alive) -> None:
        """An empty generate request loads (or with keep_alive 0, unloads) a model."""
        body = {"model": model, "keep_alive": keep_alive, "stream": False}
        resp = self.t.request("ollama", "POST", f"{self.base}/api/generate", body)
        if resp.status >= 300:
            raise ApiError(f"ollama keep_alive={keep_alive} {model}: HTTP {resp.status}: {resp.body[:200]}")

    def loaded(self) -> list[str]:
        resp = self.t.request("ollama", "GET", f"{self.base}/api/ps")
        if resp.status >= 300:
            raise ApiError(f"ollama ps: HTTP {resp.status}")
        return [m["name"] for m in (resp.json() or {}).get("models", [])]


class OllamaEvict(gfaults.Injector):
    def __init__(self, ollama: Ollama, model: str, every: float, also_load: str | None, log: gfaults.Log):
        self.ollama, self.model, self.every, self.also_load, self.log = ollama, model, every, also_load, log
        extra = f", loading {also_load} in between" if also_load else ""
        self.describe = f"Ollama evicts {model} every {every:g}s (keep_alive 0){extra}"
        self.due: float | None = None
        self.evictions = 0

    def _evict(self, now: float) -> None:
        try:
            self.ollama.keep_alive(self.model, 0)
            if self.also_load:
                self.ollama.keep_alive(self.also_load, "30s")
            self.evictions += 1
        except (TransportError, ApiError) as e:
            self.log("error", f"eviction failed: {e}")
        self.due = now + self.every

    def inject(self, now):
        self._evict(now)

    def tick(self, now):
        if self.due is not None and now + 1e-6 >= self.due:
            self._evict(now)

    def next_due(self):
        return self.due

    def recover(self, now):
        self.due = None
        self.log("recovery", f"stopped evicting {self.model} after {self.evictions} evictions")
        if self.also_load:
            try:
                self.ollama.keep_alive(self.also_load, 0)
            except (TransportError, ApiError) as e:
                self.log("error", f"could not unload {self.also_load}: {e}")


def _seconds(v) -> float:
    from gameday.drill import parse_duration

    return float(v) if isinstance(v, int | float) else parse_duration(str(v))


def build(fault: Fault, tp: Toxiproxy, docker: Docker, ollama: Ollama, log: gfaults.Log) -> gfaults.Injector:
    p = fault.params
    if fault.type == "toxic":
        return Toxic(
            tp, p["proxy"], p["toxic"], p.get("attributes", {}), p.get("stream", "downstream"), p.get("toxicity", 1.0)
        )
    if fault.type == "ollama_evict":
        return OllamaEvict(ollama, p["model"], _seconds(p.get("every", "5s")), p.get("also_load"), log)
    return gfaults.build(fault, tp, docker, log)
