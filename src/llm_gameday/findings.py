"""After a drill: what each SLI saw, what the breaker did and what users got.

The numbers come from Prometheus over the drill's own span (fault start to the end of the run),
through the same transport as the runner, so a recorded drill replays them too.
"""

from __future__ import annotations

import math

from gameday.clients import ApiError, Prometheus
from gameday.transport import TransportError

SLOS = (
    "llm-gateway-availability",
    "llm-gateway-stream-completion",
    "llm-gateway-ttft",
    "llm-gateway-tokens-per-second",
)


def _vector(prom: Prometheus, q: str, label: str) -> dict[str, float]:
    return {r["metric"].get(label, ""): float(r["value"][1]) for r in prom.query(q)}


def collect(prom: Prometheus, result: dict) -> dict:
    """Query Prometheus for the drill's span. Returns {} when there was no fault or no Prometheus."""
    if not result.get("fault_at"):
        return {}
    # Start two scrapes before the fault, so increase() and changes() see the first step, and round
    # up to 30s so a replayed drill (fake clock) asks the same query as the recorded one.
    span = math.ceil((result["finished_at"] - result["fault_at"] + 10) / 30) * 30
    w = f"{span}s"
    out: dict = {"window": w}
    try:
        out["sli_peak"] = _vector(prom, f"max by (slo) (max_over_time(slo:sli_error:ratio_rate5m[{w}]))", "slo")
        out["requests_by_code"] = _vector(
            prom, f'sum by (code) (increase(gateway_requests_total{{job="llm-gateway"}}[{w}]))', "code"
        )
        out["upstream_errors"] = _vector(
            prom, f'sum by (reason) (increase(gateway_upstream_errors_total{{job="llm-gateway"}}[{w}]))', "reason"
        )
        out["fallbacks"] = _vector(
            prom, f'sum by (reason) (increase(gateway_fallbacks_total{{job="llm-gateway"}}[{w}]))', "reason"
        )
        out["breaker_changes"] = _vector(
            prom, f'sum by (target) (changes(gateway_breaker_state{{job="llm-gateway"}}[{w}]))', "target"
        )
        out["breaker_open_samples"] = _vector(
            prom,
            f'sum by (target) (count_over_time((gateway_breaker_state{{job="llm-gateway"}} == 1)[{w}:5s]))',
            "target",
        )
    except (TransportError, ApiError) as e:
        out["error"] = str(e)
    return out


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def render(result: dict, llm: dict) -> str:
    lines = ["", "## LLM findings", ""]
    load = result.get("load") or {}
    ttft = result.get("client_ttft") or {}
    if load:
        lines += [
            "What the load generator saw. `complete` streams reached `[DONE]`; `truncated` ones had status 200 "
            "and stopped early. TTFT is measured by the client.",
            "",
            "| Phase | Requests | Complete | Truncated | 5xx | Errors | Fell back | TTFT p50 | TTFT p95 |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for phase in ("baseline", "fault", "recovery"):
            c = load.get(phase)
            if not c:
                continue
            total = sum(v for k, v in c.items() if k in ("2xx", "4xx", "5xx", "truncated", "error"))
            t = ttft.get(phase, {})
            p50, p95 = t.get("p50_ms"), t.get("p95_ms")
            lines.append(
                f"| {phase} | {total} | {c.get('2xx', 0)} | {c.get('truncated', 0)} | {c.get('5xx', 0)} "
                f"| {c.get('error', 0)} | {c.get('fallback', 0)} | {'-' if p50 is None else f'{p50} ms'} "
                f"| {'-' if p95 is None else f'{p95} ms'} |"
            )
        lines.append("")
    if not llm:
        return "\n".join(lines) + "\n"
    if llm.get("error"):
        lines += [f"Prometheus queries failed: {llm['error']}", ""]
        return "\n".join(lines) + "\n"
    w = llm["window"]
    peak = llm.get("sli_peak", {})
    lines += [
        f"What each SLI saw over the drill ({w}, from just before the fault): the highest 5m-window error ratio "
        "(15s at drill scale). A page needs both windows of a pair over their burn rate: 14.4x the budget on "
        "1h/5m or 6x on 6h/30m, and for stream-completion also 20x on 15m/5m with at least 10 cut streams.",
        "",
        "| SLO | Peak error ratio |",
        "|---|---|",
    ]
    for slo in SLOS:
        lines.append(f"| {slo} | {_pct(peak.get(slo))} |")

    def fmt(d: dict) -> str:
        return ", ".join(f"{k or '-'}: {v:.0f}" for k, v in sorted(d.items())) or "none"

    lines += [
        "",
        "| Gateway counter (increase over the drill) | Value |",
        "|---|---|",
        f"| requests by status code | {fmt(llm.get('requests_by_code', {}))} |",
        f"| upstream errors by reason | {fmt(llm.get('upstream_errors', {}))} |",
        f"| fallbacks by reason | {fmt(llm.get('fallbacks', {}))} |",
        f"| breaker state changes by target | {fmt(llm.get('breaker_changes', {}))} |",
        f"| 5s samples with the breaker open | {fmt(llm.get('breaker_open_samples', {}))} |",
        "",
    ]
    return "\n".join(lines) + "\n"
