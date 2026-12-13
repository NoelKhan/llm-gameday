"""Streaming chat load through the gateway, classified the way a user would see it.

A response is `2xx` only if the stream reached `data: [DONE]`. A 200 that stops early is
`truncated`: the status code says success, the user got half an answer. Client-side TTFT is
kept per phase so the report can show what users felt next to what the alerts said.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections import Counter


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round(q * (len(s) - 1)))))
    return s[k]


def read_stream(lines, clock=time.monotonic) -> tuple[bool, float | None]:
    """Consume SSE lines. Returns (saw [DONE], time of the first content token or None)."""
    first = None
    for raw in lines:
        line = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else raw.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return True, first
        if first is None:
            try:
                delta = json.loads(data)["choices"][0].get("delta", {})
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            if delta.get("content"):
                first = clock()
    return False, first


class ChatLoad:
    def __init__(
        self,
        base: str,
        key: str,
        model: str,
        rps: float,
        workers: int = 4,
        max_tokens: int = 64,
        timeout: float = 30.0,
    ):
        self.url = base.rstrip("/") + "/v1/chat/completions"
        self.key, self.model, self.rps, self.workers = key, model, rps, workers
        self.max_tokens, self.timeout = max_tokens, timeout
        self.phase = "baseline"
        self.counts: dict[str, Counter] = {}
        self.ttft: dict[str, list[float]] = {}
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.threads: list[threading.Thread] = []
        self.n = 0

    def set_phase(self, phase: str) -> None:
        self.phase = phase

    def _body(self) -> bytes:
        with self.lock:
            self.n += 1
            n = self.n
        prompt = f"Request {n}. In three short sentences, explain what a circuit breaker does in a network service."
        return json.dumps(
            {
                "model": self.model,
                "stream": True,
                "max_tokens": self.max_tokens,
                "temperature": 0.7,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode()

    def one(self) -> tuple[str, float | None, bool]:
        """Returns (outcome, ttft seconds, fell back)."""
        req = urllib.request.Request(
            self.url,
            data=self._body(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
        )
        start = time.monotonic()
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            return f"{e.code // 100}xx", None, False
        except Exception:  # noqa: BLE001 - refused, reset, timeout
            return "error", None, False
        fell_back = resp.headers.get("X-Gateway-Fallback") == "1"
        done, first = False, None
        try:
            with resp:
                done, first = read_stream(resp)
        except Exception:  # noqa: BLE001 - the connection broke mid-stream
            done = False
        ttft = None if first is None else first - start
        return ("2xx" if done else "truncated"), ttft, fell_back

    def _work(self) -> None:
        gap = self.workers / self.rps if self.rps > 0 else 1.0
        while not self.stopping.is_set():
            t = time.monotonic()
            phase = self.phase
            outcome, ttft, fell_back = self.one()
            with self.lock:
                c = self.counts.setdefault(phase, Counter())
                c[outcome] += 1
                if fell_back:
                    c["fallback"] += 1
                if ttft is not None:
                    self.ttft.setdefault(phase, []).append(ttft)
            self.stopping.wait(max(0.0, gap - (time.monotonic() - t)))

    def start(self) -> None:
        for _ in range(self.workers):
            th = threading.Thread(target=self._work, daemon=True)
            th.start()
            self.threads.append(th)

    def stop(self) -> None:
        self.stopping.set()
        for th in self.threads:
            th.join(timeout=self.timeout + 1)

    def summary(self) -> dict:
        """Outcome counts per phase (the shape gameday-in-a-box's report expects)."""
        with self.lock:
            return {phase: dict(c) for phase, c in self.counts.items()}

    def ttft_summary(self) -> dict:
        """Client-side TTFT p50/p95 in ms per phase."""
        with self.lock:
            out = {}
            for phase, xs in self.ttft.items():
                out[phase] = {
                    "n": len(xs),
                    "p50_ms": round(percentile(xs, 0.5) * 1000),
                    "p95_ms": round(percentile(xs, 0.95) * 1000),
                }
            return out
