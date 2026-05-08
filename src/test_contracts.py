import unittest

from src.contracts import ContractError, ProbabilityRow, RawOHLCVLRow, parse_date


class ContractTests(unittest.TestCase):
    def test_probability_row_requires_sum_to_one(self):
        ProbabilityRow(parse_date("2025-01-01"), "BTCUSDT", 0.2, 0.3, 0.5, 0.01).validate()
        with self.assertRaises(ContractError):
            ProbabilityRow(parse_date("2025-01-01"), "BTCUSDT", 0.2, 0.3, 0.4, 0.01).validate()

    def test_ohlcvl_requires_positive_values(self):
        row = RawOHLCVLRow(parse_date("2025-01-01"), "ETHUSDT", 1, 2, 0.5, 1.5, 100)
        self.assertIs(row.validate(), row)
        with self.assertRaises(ContractError):
            RawOHLCVLRow(parse_date("2025-01-01"), "ETHUSDT", 1, 2, 0.5, 0, 100).validate()


if __name__ == "__main__":
    unittest.main()
