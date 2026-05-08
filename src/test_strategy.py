import unittest

from src.strategy import ProbabilityInput, choose_target_weight, normalize_probability_sum


class StrategyRuleTests(unittest.TestCase):
    def test_bullish_signal_targets_long_weight(self):
        decision = choose_target_weight(ProbabilityInput("BTCUSDT", 0.71, 0.2, 0.09), current_weight=0)
        self.assertEqual(decision.action, "enter_long")
        self.assertEqual(decision.target_weight, 0.25)

    def test_bearish_signal_exits_to_cash(self):
        decision = choose_target_weight(ProbabilityInput("ETHUSDT", 0.1, 0.75, 0.15), current_weight=0.25)
        self.assertEqual(decision.action, "exit")
        self.assertEqual(decision.target_weight, 0.0)

    def test_consolidation_signal_exits_to_cash(self):
        decision = choose_target_weight(ProbabilityInput("SOLUSDT", 0.1, 0.1, 0.8), current_weight=0.25)
        self.assertEqual(decision.action, "exit")
        self.assertEqual(decision.target_weight, 0.0)

    def test_no_threshold_keeps_existing_long(self):
        decision = choose_target_weight(ProbabilityInput("BNBUSDT", 0.5, 0.25, 0.25), current_weight=0.18)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.target_weight, 0.18)

    def test_no_threshold_stays_flat(self):
        decision = choose_target_weight(ProbabilityInput("BTCUSDT", 0.5, 0.25, 0.25), current_weight=0.0)
        self.assertEqual(decision.action, "hold")
        self.assertEqual(decision.target_weight, 0.0)

    def test_negative_holding_is_forced_flat(self):
        decision = choose_target_weight(ProbabilityInput("BTCUSDT", 0.9, 0.05, 0.05), current_weight=-0.1)
        self.assertEqual(decision.action, "exit")
        self.assertEqual(decision.target_weight, 0.0)

    def test_probability_normalization(self):
        values = normalize_probability_sum(2.0, 1.0, 1.0)
        self.assertAlmostEqual(sum(values), 1.0)
        self.assertEqual(values, (0.5, 0.25, 0.25))


if __name__ == "__main__":
    unittest.main()
