"""Local daily close-to-close sanity backtest."""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path

from .contracts import ASSETS
from .data import load_config, read_table, write_table
from .metrics import calculate_metrics
from .strategy import ProbabilityInput, choose_target_weight

LOGGER = logging.getLogger(__name__)


def run_backtest(
    features,
    signals,
    initial_cash: float = 100000.0,
    threshold: float = 0.70,
    max_asset_weight: float = 0.25,
    annualization_days: int = 365,
):
    pd = _require_pandas()

    features = features.copy()
    signals = signals.copy()
    features["date"] = pd.to_datetime(features["date"]).dt.strftime("%Y-%m-%d")
    signals["date"] = pd.to_datetime(signals["date"]).dt.strftime("%Y-%m-%d")

    returns = features.pivot_table(index="date", columns="asset", values="raw_log_return", aggfunc="last")
    forecasts = signals.pivot_table(index="date", columns="asset", values="expected_next_log_return", aggfunc="last")
    actual_forecasts = signals.pivot_table(index="date", columns="asset", values="actual_next_log_return", aggfunc="last")
    signal_lookup = {
        (str(row.date), str(row.asset)): row
        for row in signals.itertuples(index=False)
    }

    weights = {asset: 0.0 for asset in ASSETS}
    equity = float(initial_cash)
    equity_rows = []
    trade_rows = []
    daily_returns = []
    actual_next = []
    predicted_next = []

    for signal_date in sorted(returns.index):
        for asset in ASSETS:
            row = signal_lookup.get((signal_date, asset))
            if row is None:
                continue
            decision = choose_target_weight(
                ProbabilityInput(
                    asset=asset,
                    p_bullish=float(row.p_bullish),
                    p_bearish=float(row.p_bearish),
                    p_consolidation=float(row.p_consolidation),
                ),
                current_weight=weights.get(asset, 0.0),
                threshold=threshold,
                max_asset_weight=max_asset_weight,
            )
            previous = weights.get(asset, 0.0)
            weights[asset] = decision.target_weight
            if abs(previous - decision.target_weight) > 1e-12:
                trade_rows.append(
                    {
                        "date": signal_date,
                        "asset": asset,
                        "previous_weight": previous,
                        "target_weight": decision.target_weight,
                        "reason": decision.reason,
                    }
                )

        portfolio_return = 0.0
        for asset, weight in weights.items():
            asset_return = returns.loc[signal_date].get(asset)
            if asset_return == asset_return:
                portfolio_return += weight * float(asset_return)

            predicted = forecasts.loc[signal_date].get(asset) if signal_date in forecasts.index else None
            actual = actual_forecasts.loc[signal_date].get(asset) if signal_date in actual_forecasts.index else None
            if pd.notna(predicted) and pd.notna(actual):
                predicted_next.append(float(predicted))
                actual_next.append(float(actual))

        equity *= 1.0 + portfolio_return
        daily_returns.append(portfolio_return)
        equity_rows.append(
            {
                "date": signal_date,
                "equity": equity,
                "daily_return": portfolio_return,
                **{f"{asset}_weight": weights.get(asset, 0.0) for asset in ASSETS},
            }
        )

    metrics = calculate_metrics(
        daily_returns,
        [row["equity"] for row in equity_rows],
        actual_next_returns=actual_next,
        predicted_next_returns=predicted_next,
        annualization_days=annualization_days,
    )
    return pd.DataFrame(equity_rows), pd.DataFrame(trade_rows), metrics


def write_backtest_outputs(equity_curve, trades, metrics, results_dir: str | Path, warnings=None) -> None:
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    write_table(equity_curve, results_dir / "equity_curve.csv")
    write_table(trades, results_dir / "trades.csv")
    payload = asdict(metrics)
    payload["warnings"] = list(warnings or [])
    with (results_dir / "metrics.json").open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, sort_keys=True)


def liquidity_warnings_from_features(features) -> list[str]:
    warnings: list[str] = []
    if "liquidity_feature_warning" in features.columns:
        for value in features["liquidity_feature_warning"].dropna().unique():
            for message in str(value).split(" | "):
                message = message.strip()
                if message and message not in warnings:
                    warnings.append(message)
    if "liquidity_feature_source" in features.columns:
        sources = {str(value) for value in features["liquidity_feature_source"].dropna().unique()}
        if "historical_proxy" in sources and not warnings:
            warnings.append("liq_t uses historical liquidity proxies instead of Binance orderbook depth")
    return warnings


def _require_pandas():
    try:
        import pandas as pd
    except ImportError as exc:
        raise RuntimeError("pandas is required for local backtests") from exc
    return pd


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a local SSP_HMM sanity backtest.")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--features")
    parser.add_argument("--signals")
    parser.add_argument("--out")
    return parser


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = _build_parser().parse_args()
    config = load_config(args.config)
    data_config = config.get("data", {})
    strategy_config = config.get("strategy", {})
    backtest_config = config.get("backtest", {})

    features = read_table(args.features or data_config["features_path"])
    equity, trades, metrics = run_backtest(
        features,
        read_table(args.signals or data_config["signals_path"]),
        initial_cash=float(strategy_config.get("initial_cash", 100000)),
        threshold=float(strategy_config.get("signal_threshold", 0.70)),
        max_asset_weight=float(strategy_config.get("max_asset_weight", 0.25)),
        annualization_days=int(strategy_config.get("annualization_days", 365)),
    )
    write_backtest_outputs(
        equity,
        trades,
        metrics,
        args.out or backtest_config.get("results_dir", "results"),
        warnings=liquidity_warnings_from_features(features),
    )
    LOGGER.info("event=backtest_complete days=%s trades=%s", len(equity), len(trades))


if __name__ == "__main__":
    main()
