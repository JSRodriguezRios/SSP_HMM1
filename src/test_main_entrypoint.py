import unittest
from pathlib import Path
import sys
import types


algorithm_imports = types.ModuleType("AlgorithmImports")


class QCAlgorithm:
    pass


algorithm_imports.QCAlgorithm = QCAlgorithm
sys.modules.setdefault("AlgorithmImports", algorithm_imports)

import main
from main import parse_date_parameter, parse_float_parameter


class MainEntrypointParameterTests(unittest.TestCase):
    def test_main_starts_with_algorithm_imports(self):
        first_line = Path("main.py").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "from AlgorithmImports import *")

    def test_main_defines_one_algorithm_class(self):
        algorithms = [
            value
            for value in vars(main).values()
            if isinstance(value, type) and issubclass(value, QCAlgorithm) and value is not QCAlgorithm
        ]
        self.assertEqual([algorithm.__name__ for algorithm in algorithms], ["SSPHMMCloudBacktest"])

    def test_parse_date_parameter_uses_default_when_empty(self):
        parsed = parse_date_parameter("", "2025-12-10")
        self.assertEqual(parsed.isoformat(), "2025-12-10")

    def test_parse_date_parameter_uses_default_when_whitespace(self):
        parsed = parse_date_parameter("   ", "2025-12-10")
        self.assertEqual(parsed.isoformat(), "2025-12-10")

    def test_parse_date_parameter_accepts_iso_datetime(self):
        parsed = parse_date_parameter("2026-01-08T12:30:00")
        self.assertEqual(parsed.isoformat(), "2026-01-08")

    def test_parse_float_parameter_uses_default_when_empty(self):
        self.assertEqual(parse_float_parameter("", 100000.0), 100000.0)

    def test_parse_float_parameter_uses_default_when_whitespace(self):
        self.assertEqual(parse_float_parameter("   ", 100000.0), 100000.0)

    def test_parse_float_parameter_accepts_string_number(self):
        self.assertEqual(parse_float_parameter("0.25", 1.0), 0.25)


if __name__ == "__main__":
    unittest.main()
