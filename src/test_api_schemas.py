import unittest

from src.api_schemas import (
    binance_depth_weight,
    build_binance_depth_request,
    build_coinstats_fear_greed_request,
    build_cryptoquant_ohlcvl_request,
    format_cryptoquant_time,
    parse_binance_depth_payload,
    parse_coinstats_fear_greed_payload,
    parse_cryptoquant_ohlcvl_payload,
    require_binance_success,
    require_coinstats_success,
    require_cryptoquant_success,
)
from src.contracts import ContractError


class ApiSchemaTests(unittest.TestCase):
    def test_parse_cryptoquant_nested_ohlcvl_accepts_vol_alias(self):
        rows = parse_cryptoquant_ohlcvl_payload(
            {
                "status": {"code": 200, "message": "success"},
                "result": {
                    "window": "day",
                    "data": [
                        {
                            "date": "2025-01-01",
                            "open": "100",
                            "high": "110",
                            "low": "90",
                            "close": "105",
                            "vol": "42",
                        }
                    ],
                },
            },
            "BTCUSDT",
        )
        self.assertEqual(rows[0]["asset"], "BTCUSDT")
        self.assertEqual(rows[0]["volume"], 42.0)

    def test_build_cryptoquant_btc_request_uses_binance_spot_pair(self):
        request = build_cryptoquant_ohlcvl_request("BTCUSDT", start="2025-01-01", end="2025-01-31", limit=100)
        self.assertEqual(request.path, "/v1/btc/market-data/price-ohlcv")
        self.assertEqual(request.params["market"], "spot")
        self.assertEqual(request.params["exchange"], "binance")
        self.assertEqual(request.params["symbol"], "btc_usdt")
        self.assertEqual(request.params["from"], "20250101")
        self.assertEqual(request.params["to"], "20250131")
        self.assertEqual(request.params["limit"], 100)

    def test_build_cryptoquant_alt_request_uses_token_param(self):
        request = build_cryptoquant_ohlcvl_request("SOLUSDT", limit=50)
        self.assertEqual(request.path, "/v1/alt/market-data/price-ohlcv")
        self.assertEqual(request.params["token"], "sol")
        self.assertNotIn("symbol", request.params)

    def test_cryptoquant_status_error_raises_contract_error(self):
        with self.assertRaises(ContractError):
            require_cryptoquant_success({"status": {"code": 401, "message": "unauthorized"}})

    def test_cryptoquant_time_format(self):
        self.assertEqual(format_cryptoquant_time("20191001T100000"), "20191001T100000")
        self.assertEqual(format_cryptoquant_time("2025-01-01T12:30:05"), "20250101T123005")

    def test_parse_coinstats_history_data_into_all_assets(self):
        rows = parse_coinstats_fear_greed_payload(
            {"data": [{"value": "73", "timestamp": "1747052304"}]},
            assets=("BTCUSDT", "ETHUSDT"),
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["sentiment"], 73.0)
        self.assertEqual(rows[0]["date"], "2025-05-12")

    def test_parse_coinstats_snapshot_when_data_array_is_absent(self):
        rows = parse_coinstats_fear_greed_payload(
            {"now": {"value": 50, "update_time": "2025-05-12T12:08:10.020Z"}},
            assets=("SOLUSDT",),
        )
        self.assertEqual(rows, [{"date": "2025-05-12", "asset": "SOLUSDT", "sentiment": 50.0}])

    def test_build_coinstats_fear_greed_requests(self):
        history = build_coinstats_fear_greed_request(history=True)
        current = build_coinstats_fear_greed_request(history=False)
        self.assertEqual(history.path, "/insights/fear-and-greed/chart")
        self.assertEqual(current.path, "/insights/fear-and-greed")
        self.assertEqual(history.params, {})

    def test_coinstats_error_envelope_raises_contract_error(self):
        with self.assertRaises(ContractError):
            require_coinstats_success({"statusCode": 429, "message": "Rate limit exceeded"})

    def test_build_binance_depth_request(self):
        request = build_binance_depth_request(
            "bnbusdt",
            limit=5,
            request_id="abc",
            symbol_status="TRADING",
            return_rate_limits=False,
        )
        self.assertEqual(request["id"], "abc")
        self.assertEqual(request["method"], "depth")
        self.assertEqual(
            request["params"],
            {"symbol": "BNBUSDT", "limit": 5, "symbolStatus": "TRADING", "returnRateLimits": False},
        )

    def test_parse_binance_depth_payload_accepts_ws_result_shape(self):
        orderbook = parse_binance_depth_payload(
            {"status": 200, "result": {"bids": [["99", "1"]], "asks": [["101", "1"]]}}
        )
        self.assertEqual(orderbook["bids"], [["99", "1"]])

    def test_binance_error_envelope_raises_contract_error(self):
        with self.assertRaises(ContractError):
            require_binance_success({"status": 429, "error": {"code": -1003, "msg": "Too much weight"}})

    def test_binance_depth_weight_bands(self):
        self.assertEqual(binance_depth_weight(100), 5)
        self.assertEqual(binance_depth_weight(500), 25)
        self.assertEqual(binance_depth_weight(1000), 50)
        self.assertEqual(binance_depth_weight(5000), 250)


if __name__ == "__main__":
    unittest.main()
