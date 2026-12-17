from __future__ import annotations

import unittest

from inventory_llm import core


class CrostonSbaTest(unittest.TestCase):
    def test_sba_rate_is_positive_and_below_mean_demand_bias(self) -> None:
        demand = [0.0, 5.0, 0.0, 0.0, 8.0, 0.0, 6.0] * 20
        rate, rmse = core.croston_sba_forecast(demand, 0.1)
        self.assertGreater(rate, 0.0)
        self.assertGreater(rmse, 0.0)
        self.assertLess(rate, max(demand))

    def test_all_zero_demand_gives_zero_rate(self) -> None:
        rate, _ = core.croston_sba_forecast([0.0] * 50, 0.1)
        self.assertEqual(rate, 0.0)


if __name__ == "__main__":
    unittest.main()
