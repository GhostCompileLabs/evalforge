"""Phase 1 CLI: run tasks and write one JSON trace per attempted task."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from evalforge.adapters.providers import ConfigurationError, HTTPModelClient
from evalforge.adapters.raw_loop_adapter import RawLoopAdapter
from evalforge.tasks.loader import load_tasks


def comma_list(value: str) -> list[str]:
    items = [x.strip() for x in value.split(",") if x.strip()]
    if not items or len(set(items)) != len(items):
        raise argparse.ArgumentTypeError("provide unique comma-separated values")
    return items


def positive(value: str) -> int:
    try:
        count = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive integer") from None
    if count <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return count


def run(args: argparse.Namespace, client_factory=HTTPModelClient) -> int:
    if args.frameworks != ["raw"]:
        raise ConfigurationError("Phase 1 supports only the raw adapter")
    if any(m not in {"claude", "gpt"} for m in args.models):
        raise ConfigurationError("Phase 1 supports Claude and GPT only")
    tasks = load_tasks(args.tasks)
    tasks = tasks[:args.tasks_limit]
    clients = [client_factory(model) for model in args.models]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    out = Path(args.results) / "traces" / run_id
    out.mkdir(parents=True, exist_ok=False)
    provider_errors = 0
    for client in clients:
        adapter = RawLoopAdapter(client)
        for task in tasks:
            trace = adapter.run(task)
            path = out / f"raw-{client.alias}-{task.id}.json"
            path.write_text(json.dumps(trace.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            provider_errors += trace.status == "provider_error"
            print(f"{task.id} / raw / {client.alias}: {trace.status} -> {path}")
    print(f"Traces: {len(tasks) * len(clients)}; provider errors: {provider_errors}; directory: {out}")
    return 1 if provider_errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evalforge", description="Evaluate agent reliability. Phase 1: raw API harness.")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("run", help="Run tasks and persist traces")
    cmd.add_argument("--tasks", default="tasks/")
    cmd.add_argument("--frameworks", type=comma_list, default=["raw"])
    cmd.add_argument("--models", type=comma_list, default=["claude"])
    cmd.add_argument("--tasks-limit", type=positive, default=None)
    cmd.add_argument("--results", default="results/")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (ConfigurationError, ValueError, OSError) as exc:
        print(f"evalforge: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
