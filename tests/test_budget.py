import unittest
from evalforge.adapters.budget import BudgetGuard, BudgetExhausted

class BudgetTest(unittest.TestCase):
    def test_guards_parallel_reservations(self):
        guard = BudgetGuard(0.01)
        lease = guard.reserve("claude-haiku-4-5-20251001", 3000, 450)
        with self.assertRaises(BudgetExhausted):
            guard.reserve("claude-haiku-4-5-20251001", 3000, 450)
        guard.settle(lease, 100, 100)
        self.assertAlmostEqual(guard.spent, 0.0006)
        guard.reserve("claude-haiku-4-5-20251001", 3000, 450)
