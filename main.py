from AlgorithmImports import *

import csv
import os
from datetime import datetime
from io import StringIO


def parse_date_parameter(value, default=None):
    """Parse a LEAN date parameter in YYYY-MM-DD form."""
    raw = str(value or "").strip()
    if not raw:
        raw = str(default or "").strip()
    if not raw:
        return None
    return datetime.fromisoformat(raw[:10]).date()


def parse_float_parameter(value, default):
    """Parse a LEAN numeric parameter while preserving a safe default."""
    raw = str(value or "").strip()
    return float(raw) if raw else float(default)


def normalize_asset(value):
    return str(value or "").upper().replace("/", "").replace("-", "").strip()


def probability_sum_is_valid(signal):
    total = signal["p_bullish"] + signal["p_bearish"] + signal["p_consolidation"]
    return abs(total - 1.0) <= 1e-4


def choose_target_weight(signal, current_weight, threshold, max_asset_weight):
    """Spot-only HMM rule used by the cloud wrapper."""
    if signal["p_bullish"] >= threshold:
        return max_asset_weight, "bullish_threshold"
    if signal["p_bearish"] >= threshold:
        return 0.0, "bearish_threshold"
    if signal["p_consolidation"] >= threshold:
        return 0.0, "consolidation_threshold"
    if current_weight > 0:
        return current_weight, "keep_existing_long"
    return 0.0, "no_threshold_flat"


class SSPHMMCloudBacktest(QCAlgorithm):
    def initialize(self):
        self.SetTimeZone(TimeZones.Utc)

        self.assets = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"]
        self.threshold = parse_float_parameter(self.GetParameter("threshold"), 0.70)
        self.max_asset_weight = parse_float_parameter(self.GetParameter("max_asset_weight"), 0.25)
        self.signal_key = self.GetParameter("signal_key") or "hmm_signals.csv"
        self.symbol_by_asset = {}
        self.last_rebalance_date = None

        start_date = parse_date_parameter(self.GetParameter("start_date"), "2025-05-06")
        end_date = parse_date_parameter(self.GetParameter("end_date"), "2026-01-15")
        initial_cash = parse_float_parameter(self.GetParameter("initial_cash"), 100000.0)
        account_currency = self.GetParameter("account_currency") or "USDT"

        self.SetStartDate(start_date.year, start_date.month, start_date.day)
        if end_date is not None:
            self.SetEndDate(end_date.year, end_date.month, end_date.day)
        self.SetAccountCurrency(account_currency)
        self.SetCash(account_currency, initial_cash)

        self.SetBrokerageModel(BrokerageName.Binance, AccountType.Cash)
        self.Settings.FreePortfolioValuePercentage = 0.02

        for asset in self.assets:
            security = self.AddCrypto(asset, Resolution.Hour, Market.Binance)
            security.SetLeverage(1)
            self.symbol_by_asset[asset] = security.Symbol

        self.SetBenchmark(self.symbol_by_asset["BTCUSDT"])
        self.signals_by_date = self.load_signals()
        self.Debug(
            f"event=signals_loaded dates={len(self.signals_by_date)} "
            f"rows={sum(len(rows) for rows in self.signals_by_date.values())}"
        )

    def on_data(self, data):
        signal_date = self.Time.date().isoformat()
        if self.last_rebalance_date == signal_date:
            return
        if self.Time.hour != 0:
            return
        self.last_rebalance_date = signal_date
        self.rebalance(signal_date)

    def rebalance(self, signal_date):
        todays_signals = self.signals_by_date.get(signal_date, {})

        for asset, symbol in self.symbol_by_asset.items():
            signal = todays_signals.get(asset)
            if signal is None:
                self.Debug(f"event=missing_signal date={signal_date} asset={asset}")
                continue
            if not probability_sum_is_valid(signal):
                self.Debug(f"event=bad_probability_sum date={signal_date} asset={asset}")
                continue

            current_weight = self.current_weight(symbol)
            target_weight, reason = choose_target_weight(
                signal,
                current_weight=current_weight,
                threshold=self.threshold,
                max_asset_weight=self.max_asset_weight,
            )

            tag = f"hmm date={signal_date} asset={asset} reason={reason}"
            if target_weight <= 0:
                if self.Portfolio[symbol].Invested:
                    self.Liquidate(symbol, tag=tag)
                continue

            if abs(current_weight - target_weight) > 1e-4:
                self.SetHoldings(symbol, target_weight, tag=tag)

    def current_weight(self, symbol):
        total_value = float(self.Portfolio.TotalPortfolioValue)
        if total_value <= 0:
            return 0.0
        return float(self.Portfolio[symbol].HoldingsValue) / total_value

    def load_signals(self):
        text = self.read_signal_text()
        if not text:
            self.Debug(f"event=no_signal_file key={self.signal_key}")
            return {}

        signals_by_date = {}
        reader = csv.DictReader(StringIO(text))
        for row in reader:
            try:
                signal_date = datetime.fromisoformat(row["date"][:10]).date().isoformat()
                asset = normalize_asset(row["asset"])
                if asset not in self.assets:
                    continue
                signals_by_date.setdefault(signal_date, {})[asset] = {
                    "p_bullish": float(row["p_bullish"]),
                    "p_bearish": float(row["p_bearish"]),
                    "p_consolidation": float(row["p_consolidation"]),
                    "expected_next_log_return": float(row.get("expected_next_log_return", 0.0) or 0.0),
                }
            except (KeyError, TypeError, ValueError) as exc:
                self.Debug(f"event=bad_signal_row error={exc}")
        return signals_by_date

    def read_signal_text(self):
        if self.object_store_contains(self.signal_key):
            text = self.ObjectStore.Read(self.signal_key)
            if isinstance(text, bytes):
                return text.decode("utf-8")
            return text or ""

        local_path = os.path.join(os.path.dirname(__file__), "data", self.signal_key)
        if os.path.exists(local_path):
            with open(local_path, "r", encoding="utf-8") as file:
                return file.read()
        return ""

    def object_store_contains(self, key):
        contains_key = getattr(self.ObjectStore, "ContainsKey", None)
        if contains_key is not None:
            return bool(contains_key(key))
        contains_key = getattr(self.ObjectStore, "contains_key", None)
        if contains_key is not None:
            return bool(contains_key(key))
        return False
