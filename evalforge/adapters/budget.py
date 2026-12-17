"""Conservative token-priced request admission for paid verification runs."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Lock

# USD per million tokens, verified provider rates for the pinned snapshots.
RATES = {
    "claude-haiku-4-5-20251001": (1.0, 5.0),
    "gpt-4.1-mini-2025-04-14": (0.4, 1.6),
}


class BudgetExhausted(RuntimeError):
    pass


@dataclass(frozen=True)
class Reservation:
    amount: float
    input_price: float
    output_price: float


class BudgetGuard:
    def __init__(self, limit: float):
        if limit <= 0:
            raise ValueError("budget must be positive")
        self.limit = limit
        self.spent = 0.0
        self.pending = 0.0
        self.lock = Lock()

    def reserve(self, model_id: str, request_bytes: int, max_output_tokens: int) -> Reservation:
        if model_id not in RATES:
            raise BudgetExhausted("No verified rate for this model; budget guard cannot admit it")
        ip, op = RATES[model_id]
        estimate = ((request_bytes + 512) * ip + max_output_tokens * op) / 1_000_000
        with self.lock:
            if self.spent + self.pending + estimate > self.limit:
                raise BudgetExhausted("Estimated API budget exhausted")
            self.pending += estimate
        return Reservation(estimate, ip, op)

    def settle(self, reservation: Reservation, input_tokens: int | None, output_tokens: int | None):
        # Failed/unknown responses retain the reserved estimate rather than assuming free.
        amount = reservation.amount if input_tokens is None or output_tokens is None else (
            input_tokens * reservation.input_price + output_tokens * reservation.output_price
        ) / 1_000_000
        with self.lock:
            self.pending -= reservation.amount
            self.spent += amount
