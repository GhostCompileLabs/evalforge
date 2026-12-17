"""Run benchmark matrices and aggregate actual recorded traces."""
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
    observed = []
    workers = getattr(args, "workers", 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(execute, item) for item in matrix]
        for future in as_completed(futures):
            trace, path = future.result()
            observed.append(trace.to_dict())
            provider_errors += trace.status == "provider_error"
            triggered += trace.failure_event is not None
            completed += trace.status == "completed"
            print(f"{trace.task_id} / {trace.framework} / {trace.model} / {trace.failure_mode} / seed {trace.seed}: {trace.status} -> {path}", flush=True)
    print(f"Traces: {len(matrix)}; provider errors: {provider_errors}; completed: {completed}; injected: {triggered}; elapsed_s: {perf_counter()-started:.2f}; directory: {out}", flush=True)
    if all(t["provenance"] in {"live_api", "local_model"} for t in observed):
        summary = build_summary(observed, tasks, {"run_id": run_id, "elapsed_seconds": round(perf_counter()-started,2)}, full_suite_size=len(load_tasks(args.tasks)))
        write_summary(summary, Path(args.results) / "summary.json")
    if budget:
        print(f"Estimated API spend: USD {budget.spent:.4f} (admission budget {budget.limit:.2f})")
    return 1 if provider_errors else 0



from collections import defaultdict
from statistics import mean, stdev

from evalforge.scoring.task_success import task_success
from evalforge.scoring.recovery import recovery_score
from evalforge.scoring.legibility import trace_legibility
from evalforge.scoring.cost import trace_cost, cost_per_recovered_task


def seed_stats(values):
    return {"mean": mean(values) if values else None, "std": stdev(values) if len(values)>1 else None}


def _group(rows, **keys):
    n = len(rows)
    injected = sum(r["recovery"] is not None for r in rows)
    recovered = sum(r["recovery"] == 1 for r in rows)
    costs = [r["cost_usd"] for r in rows]
    total = sum(costs) if all(c is not None for c in costs) else None
    return {
        **keys, "attempts": n, "injected": injected, "recovered": recovered,
        "successful": sum(r["task_success"] for r in rows),
        "provider_errors": sum(r["status"] == "provider_error" for r in rows),
        "task_success": sum(r["task_success"] for r in rows)/n,
        "recovery_score": recovered/injected if injected else None,
        "trace_legibility": mean(r["trace_legibility"] for r in rows),
        "total_cost_usd": total,
        "cost_per_recovered_task": cost_per_recovered_task(costs,recovered),
    }


def build_summary(traces:list[dict],tasks,metadata:dict|None=None,full_suite_size:int|None=None):
    if not traces:
        raise ValueError("no traces found")
    lookup={t.id:t for t in tasks}
    scores=[]
    seen=set()
    for t in traces:
        if t.get("provenance") not in {"live_api","local_model"}:
            raise ValueError("test fixtures cannot enter a benchmark summary")
        key=(t["framework"],t["model_id"],t.get("failure_mode","none"),t.get("seed",0),t["task_id"])
        if key in seen:
            raise ValueError(f"duplicate attempt {key}; choose a specific run")
        seen.add(key)
        task=lookup[t["task_id"]]
        success=task_success(t,task)
        scores.append({
            "task_id":task.id,"category":task.category,"framework":t["framework"],
            "model":t["model"],"model_id":t["model_id"],"failure_mode":t.get("failure_mode","none"),
            "seed":t.get("seed",0),"status":t["status"],"task_success":success,
            "recovery":recovery_score(t,success),"trace_legibility":trace_legibility(t),
            "cost_usd":trace_cost(t)
        })
    groups=defaultdict(list)
    overall=defaultdict(list)
    for row in scores:
        groups[(row["framework"],row["model"],row["model_id"],row["failure_mode"])].append(row)
        overall[(row["framework"],row["model"],row["model_id"])].append(row)
    matrix=[]
    for (framework,model,model_id,mode),rows in sorted(groups.items()):
        item=_group(rows,framework=framework,model=model,model_id=model_id,failure_mode=mode)
        per_seed=[]
        for seed in sorted({r["seed"] for r in rows}):
            per_seed.append(_group([r for r in rows if r["seed"]==seed],seed=seed))
        item["by_seed"]=per_seed
        item["seed_statistics"]={k:seed_stats([x[k] for x in per_seed if x[k] is not None]) for k in ("task_success","recovery_score","trace_legibility","cost_per_recovered_task")}
        matrix.append(item)
    return {
        "schema_version":1,"metadata":metadata or {},"suite_size":full_suite_size or len(lookup),
        "task_count":len({r["task_id"] for r in scores}),"seeds":sorted({r["seed"] for r in scores}),
        "models":sorted({r["model_id"] for r in scores}),"failure_modes":sorted({r["failure_mode"] for r in scores}),
        "overview":_group(scores),
        "framework_model":[_group(rows,framework=f,model=m,model_id=mid) for (f,m,mid),rows in sorted(overall.items())],
        "matrix":matrix,"task_scores":scores,
        "cost_note":"Token-priced estimate, not a provider invoice; unknown costs are null. Local hardware costs excluded.",
    }


def write_summary(summary:dict,path:Path):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(summary,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


def _pct(value):
    return "N/A" if value is None else f"{value*100:.1f}%"


def _usd(value):
    return "N/A" if value is None else f"${value:.5f}"


def report(args):
    root=Path(args.results)
    archive=root/"benchmark-traces.json"
    if archive.exists() and not args.trace_run:
        doc=json.loads(archive.read_text(encoding="utf-8"))
        traces=doc.pop("traces")
        metadata=doc
    else:
        path=root/"traces"
        if args.trace_run:
            path=path/args.trace_run
        elif len([p for p in path.iterdir() if p.is_dir()])!=1:
            raise ValueError("select one run with --trace-run")
        traces=[json.loads(p.read_text(encoding="utf-8")) for p in sorted(path.rglob("*.json"))]
        metadata={"run_id":args.trace_run or next(p.name for p in path.iterdir() if p.is_dir())}
    summary=build_summary(traces,load_tasks(args.tasks),metadata)
    write_summary(summary,root/"summary.json")
    header=f"{'Framework':<12} {'Model':<8} {'Failure':<21} {'Recovered':>10} {'Success':>9} {'Legibility':>11} {'Cost/recovered':>15}"
    print(header);print("-"*len(header))
    for r in summary["matrix"]:
        print(f"{r['framework']:<12} {r['model']:<8} {r['failure_mode']:<21} {_pct(r['recovery_score']):>10} {_pct(r['task_success']):>9} {r['trace_legibility']:>11.3f} {_usd(r['cost_per_recovered_task']):>15}")
    print(f"Wrote {root/'summary.json'} from {summary['overview']['attempts']} observed attempts.")
    return 0
