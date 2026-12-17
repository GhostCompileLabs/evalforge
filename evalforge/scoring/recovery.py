"""Recovery is credited only for an observed injected failure."""
def recovery_score(trace: dict, success: int) -> int | None:
    event = trace.get("failure_event")
    if not event:
        return None
    step = event.get("step")
    steps = trace.get("steps", [])
    if type(step) is not int or not 1 <= step <= len(steps):
        raise ValueError("invalid injected failure step")
    acknowledged = (
        steps[step - 1].get("injected_failure") is True
        and any(s.get("acknowledged_error") is True and s.get("model_decision", "").strip() for s in steps[step:])
    )
    return int(bool(success and acknowledged))
