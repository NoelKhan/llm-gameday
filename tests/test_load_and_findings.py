import json

from gameday.clients import Prometheus
from gameday.transport import Response

from llm_gameday import findings
from llm_gameday.load import percentile, read_stream


def sse(*tokens, done=True):
    out = [b": comment\n", b"\n"]
    out.append(b'data: {"choices":[{"delta":{"role":"assistant","content":""}}]}\n')
    for t in tokens:
        out.append(("data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n").encode())
    if done:
        out.append(b"data: [DONE]\n")
    return out


def test_read_stream_needs_done_and_times_the_first_content_token():
    ticks = iter([1.5, 2.0, 3.0])
    done, first = read_stream(sse("Hi", " there"), clock=lambda: next(ticks))
    assert done and first == 1.5  # the empty role chunk does not count
    done, first = read_stream(sse("Hi", done=False), clock=lambda: 7.0)
    assert not done and first == 7.0
    assert read_stream([b"data: not json\n"]) == (False, None)


def test_percentile():
    assert percentile([], 0.5) is None
    assert percentile([3, 1, 2], 0.5) == 2
    assert percentile(list(range(1, 101)), 0.95) == 95


class FakeProm:
    def __init__(self):
        self.queries = []

    def request(self, service, method, url, body=None, headers=None):
        from urllib.parse import parse_qs, urlparse

        q = parse_qs(urlparse(url).query)["query"][0]
        self.queries.append(q)
        if "slo:sli_error" in q:
            result = [
                {"metric": {"slo": "llm-gateway-availability"}, "value": [0, "0"]},
                {"metric": {"slo": "llm-gateway-stream-completion"}, "value": [0, "0.42"]},
            ]
        elif "gateway_requests_total" in q:
            result = [{"metric": {"code": "200"}, "value": [0, "240"]}]
        elif "changes(" in q:
            result = [{"metric": {"target": "proxied/m"}, "value": [0, "6"]}]
        else:
            result = []
        return Response(200, json.dumps({"status": "success", "data": {"resultType": "vector", "result": result}}))


def test_collect_and_render():
    fp = FakeProm()
    result = {
        "fault_at": 1000.0,
        "finished_at": 1150.4,
        "load": {"baseline": {"2xx": 80}, "fault": {"2xx": 50, "truncated": 10, "fallback": 7}},
        "client_ttft": {
            "baseline": {"n": 80, "p50_ms": 120, "p95_ms": 180},
            "fault": {"n": 60, "p50_ms": 130, "p95_ms": 900},
        },
    }
    llm = findings.collect(Prometheus(fp, "http://p"), result)
    assert llm["window"] == "180s" and all("[180s" in q for q in fp.queries)
    assert llm["sli_peak"]["llm-gateway-stream-completion"] == 0.42
    assert llm["breaker_changes"] == {"proxied/m": 6.0}
    md = findings.render(result, llm)
    assert "| fault | 60 | 50 | 10 | 0 | 0 | 7 | 130 ms | 900 ms |" in md
    assert "| llm-gateway-stream-completion | 42.0% |" in md
    assert "| llm-gateway-ttft | - |" in md
    assert "requests by status code | 200: 240 |" in md
    assert findings.collect(Prometheus(fp, "http://p"), {"fault_at": None}) == {}
