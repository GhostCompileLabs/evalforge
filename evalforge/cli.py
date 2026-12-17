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

from evalforge.scoring.runner import run, report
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
    rep = sub.add_parser("report", help="Score recorded traces and print/write a reliability scorecard")
    rep.add_argument("--results", default="results/")
    rep.add_argument("--tasks", default="tasks/")
    rep.add_argument("--trace-run", help="Select a specific trace run directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return report(args) if args.command == 'report' else run(args)
    except (ConfigurationError, ValueError, OSError) as exc:
        print(f"evalforge: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
