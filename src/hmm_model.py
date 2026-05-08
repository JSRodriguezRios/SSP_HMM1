"""HMM training, state mapping, and signal export."""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterable

from .contracts import FEATURE_COLUMNS, ContractError
from .data import load_config, read_table, write_table

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class StateMapping:
    bullish: int
    bearish: int
    consolidation: int

    def as_dict(self) -> dict[str, int]:
        return {
            "bullish": self.bullish,
            "bearish": self.bearish,
            "consolidation": self.consolidation,
        }


def map_states_by_return(states: Iterable[int], returns: Iterable[float], n_components: int = 3) -> StateMapping:
    """Map arbitrary HMM state ids into bullish, bearish, and consolidation labels."""
    buckets: dict[int, list[float]] = {state: [] for state in range(n_components)}
    for state, value in zip(states, returns):
        if value is None or value != value:
            continue
        buckets[int(state)].append(float(value))

    state_means = {
        state: (sum(values) / len(values) if values else 0.0)
        for state, values in buckets.items()
    }
    bullish = max(state_means, key=state_means.get)
    bearish = min(state_means, key=state_means.get)
    remaining = [state for state in range(n_components) if state not in {bullish, bearish}]
    consolidation = remaining[0] if remaining else bullish
    return StateMapping(bullish=bullish, bearish=bearish, consolidation=consolidation)


def train_all_assets(
    features,
    models_dir: str | Path,
    n_components: int = 3,
    covariance_type: str = "diag",
    n_iter: int = 200,
    random_state: int = 42,
):
    pd = _require_pandas()
    signals = []
    models_dir = Path(models_dir)
    models_dir.mkdir(parents=True, exist_ok=True)

    for asset, asset_frame in features.groupby("asset"):
        LOGGER.info("event=train_asset asset=%s rows=%s", asset, len(asset_frame))
        artifact, asset_signals = train_asset_model(
            asset_frame.copy(),
            n_components=n_components,
            covariance_type=covariance_type,
            n_iter=n_iter,
            random_state=random_state,
        )
        _save_artifact(artifact, models_dir / f"{asset}_hmm.joblib")
        signals.append(asset_signals)

    if not signals:
        raise ContractError("no asset signals were produced")
    return pd.concat(signals, ignore_index=True).sort_values(["date", "asset"]).reset_index(drop=True)


def train_asset_model(
    asset_frame,
    n_components: int = 3,
    covariance_type: str = "diag",
    n_iter: int = 200,
    random_state: int = 42,
):
    np = _require_numpy()
    pd = _require_pandas()
    GaussianHMM = _require_gaussian_hmm()

    if n_components != 3:
        raise ContractError("strategy state mapping expects exactly 3 HMM states")

    asset_frame = asset_frame.sort_values("date").reset_index(drop=True)
    train_frame = asset_frame.dropna(subset=list(FEATURE_COLUMNS) + ["raw_log_return"]).copy()
    if len(train_frame) < max(20, n_components * 5):
        raise ContractError(f"not enough rows to train HMM for {asset_frame['asset'].iloc[0]}")

    x = train_frame.loc[:, FEATURE_COLUMNS].astype(float).to_numpy()
    model = GaussianHMM(
        n_components=n_components,
        covariance_type=covariance_type,
        n_iter=n_iter,
        random_state=random_state,
    )
    model.fit(x)

    state_ids = model.predict(x)
    probabilities = model.predict_proba(x)
    mapping = map_states_by_return(state_ids, train_frame["raw_log_return"].tolist(), n_components=n_components)
    state_next_return_means = _state_next_return_means(
        state_ids,
        train_frame["next_log_return"].tolist(),
        n_components=n_components,
    )

    ordered = mapping.as_dict()
    expected_next = probabilities.dot(np.array(state_next_return_means))
    signal_dates = pd.to_datetime(train_frame["date"]) + timedelta(days=1)
    signal_frame = pd.DataFrame(
        {
            "date": signal_dates.dt.strftime("%Y-%m-%d"),
            "asset": train_frame["asset"].values,
            "p_bullish": probabilities[:, ordered["bullish"]],
            "p_bearish": probabilities[:, ordered["bearish"]],
            "p_consolidation": probabilities[:, ordered["consolidation"]],
            "expected_next_log_return": expected_next,
            "actual_next_log_return": train_frame["next_log_return"].values,
        }
    )
    signal_frame = _normalize_signal_probabilities(signal_frame)

    artifact = {
        "asset": str(train_frame["asset"].iloc[0]),
        "model": model,
        "feature_columns": tuple(FEATURE_COLUMNS),
        "state_mapping": mapping.as_dict(),
        "state_next_return_means": state_next_return_means,
        "n_components": n_components,
    }
    return artifact, signal_frame


def _state_next_return_means(states: Iterable[int], next_returns: Iterable[float], n_components: int) -> list[float]:
    buckets: dict[int, list[float]] = {state: [] for state in range(n_components)}
    for state, value in zip(states, next_returns):
        if value is None or value != value:
            continue
        buckets[int(state)].append(float(value))
    return [sum(values) / len(values) if values else 0.0 for _, values in sorted(buckets.items())]


def _normalize_signal_probabilities(frame):
    total = frame["p_bullish"] + frame["p_bearish"] + frame["p_consolidation"]
    frame["p_bullish"] = frame["p_bullish"] / total
    frame["p_bearish"] = frame["p_bearish"] / total
    frame["p_consolidation"] = frame["p_consolidation"] / total
    return frame


def _save_artifact(artifact: dict[str, Any], path: Path) -> None:
    try:
        import joblib
    except ImportError as exc:
        raise ContractError("joblib is required for model persistence") from exc
    joblib.dump(artifact, path)


def _require_gaussian_hmm():
    try:
        from hmmlearn.hmm import GaussianHMM
    except ImportError as exc:
        raise ContractError("hmmlearn is required for HMM training") from exc
    return GaussianHMM


def _require_pandas():
    try:
        import pandas as pd
    except ImportError as exc:
        raise ContractError("pandas is required for HMM training") from exc
    return pd


def _require_numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise ContractError("numpy is required for HMM training") from exc
    return np


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Train SSP_HMM models and export daily signals.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    train = subparsers.add_parser("train", help="Train one HMM per asset.")
    train.add_argument("--config", default="config.yaml")
    train.add_argument("--features")
    train.add_argument("--signals")
    train.add_argument("--models", default="data/models")
    return parser


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = _build_parser().parse_args()
    config = load_config(args.config)
    data_config = config.get("data", {})
    model_config = config.get("model", {})

    if args.command == "train":
        features = read_table(args.features or data_config["features_path"])
        signals = train_all_assets(
            features,
            args.models,
            n_components=int(model_config.get("n_components", 3)),
            covariance_type=str(model_config.get("covariance_type", "diag")),
            n_iter=int(model_config.get("n_iter", 200)),
            random_state=int(model_config.get("random_state", 42)),
        )
        write_table(signals, args.signals or data_config["signals_path"])
        LOGGER.info("event=signals_exported rows=%s", len(signals))


if __name__ == "__main__":
    main()
