"""EvalForge CLI: run a seeded matrix and persist one trace per attempt."""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from evalforge.adapters.langgraph_adapter import LangGraphAdapter
from evalforge.adapters.budget import BudgetGuard
from evalforge.adapters.providers import ConfigurationError, HTTPModelClient
from evalforge.adapters.raw_loop_adapter import RawLoopAdapter
from evalforge.failure_injection import MODES, InjectedAdapter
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
    adapters = {"raw": RawLoopAdapter, "langgraph": LangGraphAdapter}
    if any(f not in adapters for f in args.frameworks):
        raise ConfigurationError("frameworks: raw, langgraph")
    if any(m not in {"claude", "gpt", "ollama"} for m in args.models):
        raise ConfigurationError("models: claude, gpt, ollama")
    failures = ["malformed_response" if x == "malformed" else x for x in getattr(args, "failures", ["none"])]
    if len(set(failures)) != len(failures) or any(f not in (*MODES, "none") for f in failures):
        raise ConfigurationError("invalid or duplicate failure mode")
    rate = getattr(args, "failure_rate", 1.0)
    if not 0 <= rate <= 1:
        raise ConfigurationError("failure rate must be in [0,1]")
    tasks = load_tasks(args.tasks)
    # Balanced sample for limited matrix runs; preserve Phase 1 ordering for a baseline.
    if args.tasks_limit is not None and failures != ["none"]:
        groups = [[t for t in tasks if t.category == c] for c in sorted({t.category for t in tasks})]
        tasks = [t for group in itertools.zip_longest(*groups) for t in group if t is not None]
    tasks = tasks[:args.tasks_limit]
    clients = {}
    for model in args.models:
        try:
            clients[model] = client_factory(model)
        except ConfigurationError as exc:
            if model != "ollama":
                raise
            print(f"Skipped optional Ollama: {exc}", file=sys.stderr)
    if not clients:
        raise ConfigurationError("no available models")
    budget = BudgetGuard(args.budget_usd) if getattr(args, "budget_usd", None) is not None else None
    if budget:
        for client in clients.values():
            client.budget = budget
    if "langgraph" in args.frameworks:
        LangGraphAdapter(next(iter(clients.values())))  # fail before spending
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    out = Path(args.results) / "traces" / run_id
    out.mkdir(parents=True, exist_ok=False)
    seeds = range(getattr(args, "seeds", 1))
    matrix = list(itertools.product(tasks, seeds, failures, args.frameworks, clients))
    started = perf_counter()

    def execute(item):
        task, seed, mode, framework, model = item
        wrapper = InjectedAdapter(lambda injection: adapters[framework](clients[model], injection), mode, seed, rate)
        trace = wrapper.run(task)
        path = out / f"{framework}-{model}-{mode}-{seed}-{task.id}.json"
        path.write_text(json.dumps(trace.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return trace, path

    provider_errors, triggered, completed = 0, 0, 0
    workers = getattr(args, "workers", 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(execute, item) for item in matrix]
        for future in as_completed(futures):
            trace, path = future.result()
            provider_errors += trace.status == "provider_error"
            triggered += trace.failure_event is not None
            completed += trace.status == "completed"
            print(f"{trace.task_id} / {trace.framework} / {trace.model} / {trace.failure_mode} / seed {trace.seed}: {trace.status} -> {path}", flush=True)
    print(f"Traces: {len(matrix)}; provider errors: {provider_errors}; completed: {completed}; injected: {triggered}; elapsed_s: {perf_counter()-started:.2f}; directory: {out}", flush=True)
    if budget:
        print(f"Estimated API spend: USD {budget.spent:.4f} (admission budget {budget.limit:.2f})")
    return 1 if provider_errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="evalforge", description="Evaluate agent reliability under controlled failures.")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("run", help="Run tasks and persist traces")
    cmd.add_argument("--tasks", default="tasks/")
    cmd.add_argument("--frameworks", type=comma_list, default=["raw"])
    cmd.add_argument("--models", type=comma_list, default=["claude"])
    cmd.add_argument("--tasks-limit", type=positive, default=None)
    cmd.add_argument("--results", default="results/")
    cmd.add_argument("--failures", type=comma_list, default=["none"])
    cmd.add_argument("--failure-rate", type=float, default=1.0)
    cmd.add_argument("--seeds", type=positive, default=1, help="Number of injection seeds (0 through N-1)")
    cmd.add_argument("--workers", type=positive, default=1)
    cmd.add_argument("--budget-usd", type=float, help="Conservative token-based estimated spending cap for pinned paid models")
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
