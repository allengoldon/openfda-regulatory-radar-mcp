import math
import unittest

from src.billing import (
    BillingLedger,
    EVENT_510K_CROSSLINK,
    EVENT_ACTOR_START,
    EVENT_API_QUERY,
    EVENT_SIGNAL_EMITTED,
    normalize_budget_micro_usd,
)


class BillingTests(unittest.TestCase):
    def test_infinite_and_nan_budgets_normalize_to_unlimited(self) -> None:
        self.assertIsNone(normalize_budget_micro_usd(None))
        self.assertIsNone(normalize_budget_micro_usd(float("inf")))
        self.assertIsNone(normalize_budget_micro_usd(float("-inf")))
        self.assertIsNone(normalize_budget_micro_usd(float("nan")))
        self.assertIsNone(normalize_budget_micro_usd("inf"))
        self.assertEqual(normalize_budget_micro_usd(0.25), 250_000)
        with self.assertRaises(ValueError):
            normalize_budget_micro_usd(-0.01)

    def test_unlimited_ledger_never_overflows(self) -> None:
        ledger = BillingLedger(max_budget_usd=float("inf"))
        self.assertTrue(ledger.is_unlimited)
        self.assertTrue(ledger.charge(EVENT_ACTOR_START, 1))
        self.assertTrue(ledger.charge(EVENT_API_QUERY, 3))
        self.assertTrue(ledger.charge(EVENT_510K_CROSSLINK, 2))
        self.assertTrue(ledger.charge(EVENT_SIGNAL_EMITTED, 10))
        self.assertEqual(ledger.total_micro_usd, 5_000 + 30_000 + 10_000 + 30_000)
        self.assertAlmostEqual(ledger.total_usd, 0.075, places=6)
        self.assertTrue(math.isfinite(ledger.total_usd))
        self.assertFalse(ledger.budget_stopped)

    def test_finite_budget_soft_stop(self) -> None:
        # $0.025 = 25_000 micro-USD
        ledger = BillingLedger(max_budget_usd=0.025)
        self.assertFalse(ledger.is_unlimited)
        self.assertTrue(ledger.charge(EVENT_ACTOR_START, 1))   # 5_000
        self.assertTrue(ledger.charge(EVENT_API_QUERY, 1))     # 15_000
        self.assertEqual(ledger.max_affordable_units(EVENT_SIGNAL_EMITTED), 3)
        self.assertTrue(ledger.charge(EVENT_SIGNAL_EMITTED, 3))  # 24_000
        self.assertFalse(ledger.charge(EVENT_SIGNAL_EMITTED, 1))
        self.assertTrue(ledger.budget_stopped)
        self.assertEqual(ledger.total_micro_usd, 24_000)
        self.assertEqual(ledger.remaining_micro_usd(), 1_000)


if __name__ == "__main__":
    unittest.main()
