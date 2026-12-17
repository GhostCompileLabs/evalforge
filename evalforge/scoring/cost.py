"""Estimated API token cost in USD; actual provider invoices are authoritative."""
from evalforge.adapters.budget import RATES


def trace_cost(trace: dict) -> float | None:
    if trace.get("provenance") == "local_model":
        # No provider API dollars; local electricity/hardware are not measured.
        return 0.0
    if trace.get("provenance") != "live_api" or trace.get("model_id") not in RATES:
        return None
    inputs, outputs = RATES[trace["model_id"]]
    total = 0.0
    for step in trace.get("steps", []):
        tokens = step.get("tokens", {})
        if type(tokens.get("input")) is not int or type(tokens.get("output")) is not int:
            return None
        if tokens["input"] < 0 or tokens["output"] < 0:
            return None
        total += (tokens["input"] * inputs + tokens["output"] * outputs) / 1_000_000
    return total


def cost_per_recovered_task(costs: list[float | None], recovered: int) -> float | None:
    if recovered <= 0 or any(c is None for c in costs):
        return None
    return sum(costs) / recovered
