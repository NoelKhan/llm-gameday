"""The SLI trap, shown against a real gateway in front of fake-ollama (ci/e2e.sh).

1. Four normal streams on model `fast`.
2. Six streams on model `cut`, which breaks after two tokens. The gateway has sent 200 before
   the break, so the first three count as successes by status code and only
   gateway_upstream_errors_total{reason="mid_stream"} sees them. The third break opens the
   circuit (3 failures), and with no fallback target the last three get 503 circuit_open.

Then both SLIs are computed from the gateway's own /metrics, the way the recording rules do.
Exit status 1 if the gateway does not behave as described.

    python -m llm_gameday.trap http://127.0.0.1:18189 KEY
"""

from __future__ import annotations

import re
import sys
import urllib.request

from .load import ChatLoad


def scrape(base: str) -> dict[tuple[str, frozenset], float]:
    text = urllib.request.urlopen(base.rstrip("/") + "/metrics", timeout=5).read().decode()
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{(.*)\})?\s+(\S+)$", line)
        if not m:
            continue
        labels = frozenset(re.findall(r'(\w+)="([^"]*)"', m.group(3) or ""))
        out[(m.group(1), labels)] = float(m.group(4))
    return out


def total(metrics: dict, name: str, **want: str) -> float:
    return sum(v for (n, labels), v in metrics.items() if n == name and all((k, w) in labels for k, w in want.items()))


def main(argv: list[str]) -> int:
    base, key = argv[0], argv[1]
    seen = []
    for model, n in (("fast", 4), ("cut", 6)):
        load = ChatLoad(base, key, model, rps=1, workers=1, max_tokens=16, timeout=10)
        for _ in range(n):
            outcome, _, _ = load.one()
            seen.append((model, outcome))
    m = scrape(base)
    requests = total(m, "gateway_requests_total")
    by_code = {c: total(m, "gateway_requests_total", code=c) for c in ("200", "503")}
    mid = total(m, "gateway_upstream_errors_total", reason="mid_stream")
    five = sum(v for (n, labels), v in m.items() if n == "gateway_requests_total" and dict(labels)["code"][0] == "5")
    status_sli, completion_sli = five / requests, mid / requests
    cut_outcomes = [o for model, o in seen if model == "cut"]

    print("# SLI trap (llm-gateway + fake-ollama)\n")
    print("| Request | Client saw |\n|---|---|")
    for i, (model, outcome) in enumerate(seen, 1):
        print(f"| {i} `{model}` | {outcome} |")
    print(
        f"\nGateway counters: {requests:.0f} requests, {by_code['200']:.0f} with code 200, "
        f"{by_code['503']:.0f} with 503, {mid:.0f} mid-stream breaks.\n"
    )
    print("| SLI | Error ratio |\n|---|---|")
    print(f'| status code (`code=~"5.."`) | {status_sli:.0%} |')
    print(f'| stream completion (`reason="mid_stream"`) | {completion_sli:.0%} |')
    print(
        f"\nThe user got {cut_outcomes.count('truncated') + cut_outcomes.count('5xx')} bad answers out of "
        f"{len(seen)}; the status-code SLI counts {five:.0f} of them and the stream-completion SLI {mid:.0f}. "
        "Only the two together match what users saw."
    )

    want = ["truncated"] * 3 + ["5xx"] * 3
    checks = [
        (cut_outcomes == want, f"cut outcomes {cut_outcomes}, want {want}"),
        (by_code["200"] == 7 and by_code["503"] == 3, f"codes {by_code}, want 7x200 + 3x503"),
        (mid == 3, f"mid_stream breaks {mid}, want 3"),
    ]
    failed = [msg for ok, msg in checks if not ok]
    for msg in failed:
        print(f"FAIL: {msg}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
