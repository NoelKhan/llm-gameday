"""llm-gameday CLI: rules, validate, run, report."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from gameday import drill, report
from gameday import scenario as gscen
from gameday.clients import Alertmanager, Docker, Grafana, Prometheus, Toxiproxy
from gameday.load import NullLoad
from gameday.runner import Runner
from gameday.transport import FakeClock, HttpTransport, RealClock, RecordingTransport, ReplayTransport

from . import findings
from . import scenarios as scen
from .faults import Ollama, build
from .load import ChatLoad

ROOT = Path(__file__).resolve().parents[2]


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def gateway_key() -> str:
    key = os.environ.get("LLM_GAMEDAY_KEY")
    if key:
        return key
    f = ROOT / ".data/gateway/key"
    return f.read_text().strip() if f.exists() else ""


def cmd_rules(a) -> int:
    src, dst = Path(a.src), Path(a.dst)
    if a.check:
        stale = drill.check_dir(src, dst, a.factor)
        if stale:
            print(f"drill rules out of date: {', '.join(stale)} (run `make rules`)", file=sys.stderr)
            return 1
        print(f"drill rules up to date ({dst})")
        return 0
    for p in drill.compress_dir(src, dst, a.factor):
        print(f"wrote {p}")
    return 0


def cmd_validate(a) -> int:
    rc = 0
    for f in a.files:
        try:
            s = scen.load(Path(f))
            quiet = sum(e.quiet for e in s.base.expect)
            print(
                f"ok   {f}: {s.base.name}, fault {s.base.fault.type}, {len(s.base.expect) - quiet} must fire, "
                f"{quiet} must stay quiet, load {s.base.load_rps:g} rps on model {s.load.model}"
            )
        except (gscen.ScenarioError, OSError, KeyError, ValueError) as e:
            print(f"FAIL {f}: {e}", file=sys.stderr)
            rc = 1
    return rc


def write_report(run_dir: Path, result: dict, narrative: str | None = None) -> Path:
    _, md = report.write(run_dir, result, narrative)
    text = md.read_text()
    marker = "\n## Timeline"
    extra = findings.render(result, result.get("llm", {}))
    md.write_text(text.replace(marker, extra + marker, 1) if marker in text else text + extra)
    return md


def cmd_run(a) -> int:
    ls = scen.load(Path(a.scenario))
    s = ls.base.scaled(a.timeout_scale)
    if a.replay:
        clock = FakeClock()
        transport = ReplayTransport.load(Path(a.replay), clock)
        load = NullLoad()
    else:
        clock = RealClock()
        transport = HttpTransport(timeout=60)
        gw = env("LLM_GAMEDAY_GATEWAY_URL", "http://127.0.0.1:18188")
        load = (
            NullLoad()
            if a.no_load
            else ChatLoad(gw, gateway_key(), ls.load.model, s.load_rps, ls.load.workers, ls.load.max_tokens)
        )
    if a.record:
        transport = RecordingTransport(transport, clock)
    prom = Prometheus(transport, env("LLM_GAMEDAY_PROMETHEUS_URL", "http://127.0.0.1:29090"))
    am = Alertmanager(transport, env("LLM_GAMEDAY_ALERTMANAGER_URL", "http://127.0.0.1:29093"))
    tp = Toxiproxy(transport, env("LLM_GAMEDAY_TOXIPROXY_URL", "http://127.0.0.1:28474"))
    ollama = Ollama(transport, env("OLLAMA_URL", "http://127.0.0.1:11434"))

    runner: Runner
    injector = build(s.fault, tp, Docker(dry=bool(a.replay)), ollama, lambda kind, text: runner.log(kind, text))
    runner = Runner(s, prom, am, Grafana(transport, ""), injector, clock, load)
    result = runner.run().to_dict()
    result["client_ttft"] = load.ttft_summary() if isinstance(load, ChatLoad) else {}
    result["llm"] = findings.collect(prom, result)

    stamp = datetime.fromtimestamp(result["started_at"], tz=timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = Path(a.out) / f"{stamp}-{s.name}"
    md = write_report(run_dir, result)
    if a.record and isinstance(transport, RecordingTransport):
        transport.save(run_dir / "api-recording.jsonl")
    print(f"timeline: {run_dir / 'timeline.json'}\nreport:   {md}")
    return {"pass": 0, "fail": 1}.get(result["verdict"], 2)


def cmd_report(a) -> int:
    run_dir = Path(a.run_dir)
    result = json.loads((run_dir / "timeline.json").read_text())
    result.pop("version", None)
    print(write_report(run_dir, result))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="llm-gameday", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("rules", help="compress slo-compiler rules into drill-mode rules")
    r.add_argument("--src", default=str(ROOT / "config/slo/rules"))
    r.add_argument("--dst", default=str(ROOT / "config/rules/drill"))
    r.add_argument("--factor", type=int, default=20)
    r.add_argument("--check", action="store_true", help="fail if the drill rules are stale")
    r.set_defaults(fn=cmd_rules)

    v = sub.add_parser("validate", help="check scenario files")
    v.add_argument("files", nargs="+")
    v.set_defaults(fn=cmd_validate)

    u = sub.add_parser("run", help="run one drill against the stack (scripts/stack.sh up)")
    u.add_argument("scenario")
    u.add_argument("--out", default=str(ROOT / "runs"))
    u.add_argument("--timeout-scale", type=float, default=1.0, help="multiply every deadline")
    u.add_argument("--record", action="store_true", help="save every API exchange to api-recording.jsonl")
    u.add_argument("--replay", help="replay an api-recording.jsonl on a fake clock instead of live APIs")
    u.add_argument("--no-load", action="store_true")
    u.set_defaults(fn=cmd_run)

    p = sub.add_parser("report", help="re-render report.md from a run's timeline.json")
    p.add_argument("run_dir")
    p.set_defaults(fn=cmd_report)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
