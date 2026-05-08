import importlib.util
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from src.data import BinanceOrderBookClient, CoinStatsClient, CryptoQuantClient, HttpResponse, calculate_orderbook_liquidity


class StubCryptoQuantClient(CryptoQuantClient):
    def __init__(self):
        super().__init__(api_key="token")
        self.calls = []

    def get_json(self, path, params=None):
        self.calls.append((path, params or {}))
        return HttpResponse(
            "ok",
            "http_ok",
            "request succeeded",
            {
                "status": {"code": 200, "message": "success"},
                "result": {
                    "data": [
                        {
                            "date": "2025-01-01",
                            "open": "100",
                            "high": "110",
                            "low": "90",
                            "close": "105",
                            "volume": "42",
                        }
                    ]
                },
            },
        )


class CryptoQuantClientTests(unittest.TestCase):
    def test_fetch_ohlcvl_uses_request_builder(self):
        client = StubCryptoQuantClient()
        response = client.fetch_ohlcvl("ETHUSDT", start="2025-01-01", limit=10)
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.payload[0]["asset"], "ETHUSDT")
        self.assertEqual(client.calls[0][0], "/v1/eth/market-data/price-ohlcv")
        self.assertEqual(client.calls[0][1]["symbol"], "eth_usdt")


class StubCoinStatsClient(CoinStatsClient):
    def __init__(self):
        super().__init__(api_key="token")
        self.calls = []

    def get_json(self, path, params=None):
        self.calls.append((path, params or {}))
        return HttpResponse(
            "ok",
            "http_ok",
            "request succeeded",
            {"data": [{"timestamp": "1746921600", "value": 75, "value_classification": "Greed"}]},
        )


class CoinStatsClientTests(unittest.TestCase):
    def test_uses_x_api_key_header_configuration(self):
        client = CoinStatsClient(api_key="token")
        self.assertEqual(client.auth_header_name, "X-API-KEY")
        self.assertIsNone(client.auth_prefix)

    def test_fetch_fear_greed_chart_uses_history_endpoint(self):
        client = StubCoinStatsClient()
        response = client.fetch_fear_greed_chart(assets=("BTCUSDT", "ETHUSDT"))
        self.assertEqual(response.status, "ok")
        self.assertEqual(client.calls[0][0], "/insights/fear-and-greed/chart")
        self.assertEqual(len(response.payload), 2)
        self.assertEqual(response.payload[0]["sentiment"], 75.0)


class LiquidityTests(unittest.TestCase):
    def test_calculates_binance_orderbook_liquidity(self):
        liquidity = calculate_orderbook_liquidity(
            {
                "bids": [["99", "2"], ["98", "1"]],
                "asks": [["101", "2"], ["102", "1"]],
            }
        )
        self.assertEqual(liquidity["bid_notional"], 296.0)
        self.assertEqual(liquidity["ask_notional"], 304.0)
        self.assertEqual(liquidity["liquidity"], 600.0)
        self.assertAlmostEqual(liquidity["spread_bps"], 200.0)


class StubBinanceClient(BinanceOrderBookClient):
    def __init__(self):
        super().__init__()
        self.calls = []

    def get_json(self, path, params=None):
        self.calls.append((path, params or {}))
        return HttpResponse(
            "ok",
            "http_ok",
            "request succeeded",
            {"bids": [["99", "2"]], "asks": [["101", "2"]]},
        )


class BinanceClientTests(unittest.TestCase):
    def test_fetch_liquidity_snapshot_supports_rest_fallback(self):
        client = StubBinanceClient()
        response = client.fetch_liquidity_snapshot("BTCUSDT", limit=100, transport="rest")
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.payload["liquidity"], 400.0)
        self.assertEqual(client.calls[0][0], "/api/v3/depth")
        self.assertEqual(client.calls[0][1]["symbol"], "BTCUSDT")

    def test_fetch_depth_websocket_sends_official_depth_request(self):
        connection = Mock()
        connection.recv.return_value = json.dumps(
            {"status": 200, "result": {"bids": [["99", "1"]], "asks": [["101", "1"]]}}
        )

        with patch.dict("sys.modules", {"websocket": Mock(create_connection=Mock(return_value=connection))}):
            client = BinanceOrderBookClient()
            response = client.fetch_depth_websocket("ETHUSDT", limit=5)

        self.assertEqual(response.status, "ok")
        sent = json.loads(connection.send.call_args.args[0])
        self.assertEqual(sent["method"], "depth")
        self.assertEqual(sent["params"]["symbol"], "ETHUSDT")
        self.assertEqual(sent["params"]["limit"], 5)
        self.assertFalse(sent["params"]["returnRateLimits"])
        connection.close.assert_called_once()


@unittest.skipUnless(importlib.util.find_spec("pandas"), "pandas is not installed")
class DataPipelineTests(unittest.TestCase):
    def _sample_ohlcvl(self, periods=10):
        import pandas as pd

        return pd.DataFrame(
            {
                "date": pd.date_range("2025-01-01", periods=periods),
                "asset": ["BTCUSDT"] * periods,
                "open": [100 + index for index in range(periods)],
                "high": [102 + index for index in range(periods)],
                "low": [99 + index for index in range(periods)],
                "close": [101 + index for index in range(periods)],
                "volume": [10 + index for index in range(periods)],
            }
        )

    def _sample_sentiment(self, periods=10):
        import pandas as pd

        return pd.DataFrame(
            {"date": pd.date_range("2025-01-01", periods=periods), "asset": ["BTCUSDT"] * periods, "sentiment": [0.1] * periods}
        )

    def test_prepare_features_uses_past_only_zscores(self):
        import pandas as pd

        from src.data import prepare_features

        ohlcvl = self._sample_ohlcvl(periods=8)
        sentiment = self._sample_sentiment(periods=8)
        liquidity = pd.DataFrame(
            {"date": pd.date_range("2025-01-01", periods=8), "asset": ["BTCUSDT"] * 8, "liquidity": [1000] * 8}
        )

        features = prepare_features(ohlcvl, sentiment, liquidity, rolling_window=3, min_periods=2)
        self.assertIn("r_t", features.columns)
        self.assertIn("liquidity_feature_source", features.columns)
        self.assertEqual(str(features.iloc[0]["date"]), "2025-01-02")
        self.assertEqual(features.iloc[0]["r_t"], 0.0)

    def test_sparse_orderbook_liquidity_is_dropped_from_training_features(self):
        import pandas as pd

        from src.data import prepare_features

        ohlcvl = self._sample_ohlcvl(periods=10)
        sentiment = self._sample_sentiment(periods=10)
        sparse_liquidity = pd.DataFrame(
            {"date": [pd.Timestamp("2025-01-10")], "asset": ["BTCUSDT"], "liquidity": [1000]}
        )
        empty_liquidity = pd.DataFrame(columns=["date", "asset", "liquidity"])

        with_sparse = prepare_features(ohlcvl, sentiment, sparse_liquidity, rolling_window=3, min_periods=2)
        without_liquidity = prepare_features(ohlcvl, sentiment, empty_liquidity, rolling_window=3, min_periods=2)

        pd.testing.assert_series_equal(
            with_sparse["liq_t"].reset_index(drop=True),
            without_liquidity["liq_t"].reset_index(drop=True),
            check_names=False,
        )
        self.assertTrue(with_sparse["liquidity_feature_warning"].str.contains("orderbook liquidity was dropped").any())

    def test_historical_quote_volume_proxy_can_drive_liq_t(self):
        import pandas as pd

        from src.data import prepare_features

        ohlcvl = self._sample_ohlcvl(periods=12)
        ohlcvl["quote_volume"] = [1000 + index * 100 for index in range(12)]
        sentiment = self._sample_sentiment(periods=12)

        features = prepare_features(ohlcvl, sentiment, None, rolling_window=3, min_periods=2)

        self.assertEqual(set(features["liquidity_feature_source"]), {"historical_proxy"})
        self.assertGreater(features["liq_t"].notna().sum(), 0)

    def test_export_lean_crypto_data_writes_trade_and_quote_zips(self):
        from src.data import export_lean_crypto_data

        ohlcvl = self._sample_ohlcvl(periods=2)

        with tempfile.TemporaryDirectory() as tempdir:
            counts = export_lean_crypto_data(ohlcvl, tempdir, resolutions=("hour",))
            trade_zip = f"{tempdir}/crypto/binance/hour/btcusdt_trade.zip"
            quote_zip = f"{tempdir}/crypto/binance/hour/btcusdt_quote.zip"

            self.assertEqual(counts["hour/btcusdt_trade"], 2)
            with ZipFile(trade_zip) as archive:
                self.assertEqual(archive.namelist(), ["btcusdt.csv"])
                first_line = archive.read("btcusdt.csv").decode("utf-8").splitlines()[0]
            with ZipFile(quote_zip) as archive:
                quote_first_line = archive.read("btcusdt.csv").decode("utf-8").splitlines()[0]

        self.assertEqual(first_line, "20250101 00:00,100,102,99,101,10")
        self.assertEqual(len(quote_first_line.split(",")), 11)


if __name__ == "__main__":
    unittest.main()
