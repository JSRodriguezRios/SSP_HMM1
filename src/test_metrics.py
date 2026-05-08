import unittest

from src.metrics import calculate_metrics, forecast_errors, max_drawdown, win_loss_counts


class MetricsTests(unittest.TestCase):
    def test_win_loss_counts_ignores_zero_returns(self):
        wins, losses, win_rate, loss_rate = win_loss_counts([0.1, -0.2, 0.0, 0.3])
        self.assertEqual(wins, 2)
        self.assertEqual(losses, 1)
        self.assertAlmostEqual(win_rate, 2 / 3)
        self.assertAlmostEqual(loss_rate, 1 / 3)

    def test_max_drawdown_is_negative_fraction(self):
        self.assertAlmostEqual(max_drawdown([100, 120, 90, 130]), -0.25)

    def test_forecast_errors(self):
        mae, rmse, mape = forecast_errors([0.1, -0.1], [0.08, -0.14])
        self.assertAlmostEqual(mae, 0.03)
        self.assertGreater(rmse, 0)
        self.assertAlmostEqual(mape, 0.3)

    def test_calculate_metrics_shape(self):
        metrics = calculate_metrics([0.01, -0.02, 0.03], [100, 98, 101], [0.01], [0.02])
        self.assertEqual(metrics.wins, 2)
        self.assertEqual(metrics.losses, 1)
        self.assertIsNotNone(metrics.mae)


if __name__ == "__main__":
    unittest.main()
