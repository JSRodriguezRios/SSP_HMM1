"""Performance and forecast metrics for local validation."""

from __future__ import annotations

from math import sqrt
from statistics import mean, pstdev
from typing import Iterable

from .contracts import MetricsRow


def safe_mean(values: list[float]) -> float:
    return mean(values) if values else 0.0


def sharpe_ratio(returns: Iterable[float], annualization_days: int = 365) -> float:
    values = list(returns)
    if len(values) < 2:
        return 0.0
    volatility = pstdev(values)
    if volatility == 0:
        return 0.0
    return sqrt(annualization_days) * safe_mean(values) / volatility


def sortino_ratio(returns: Iterable[float], annualization_days: int = 365) -> float:
    values = list(returns)
    downside = [value for value in values if value < 0]
    if not downside:
        return 0.0
    downside_volatility = sqrt(sum(value * value for value in downside) / len(downside))
    if downside_volatility == 0:
        return 0.0
    return sqrt(annualization_days) * safe_mean(values) / downside_volatility


def max_drawdown(equity_curve: Iterable[float]) -> float:
    peak = None
    worst = 0.0
    for equity in equity_curve:
        if peak is None or equity > peak:
            peak = equity
        if peak and peak > 0:
            worst = min(worst, equity / peak - 1.0)
    return worst


def win_loss_counts(returns: Iterable[float]) -> tuple[int, int, float, float]:
    values = list(returns)
    wins = sum(1 for value in values if value > 0)
    losses = sum(1 for value in values if value < 0)
    total = wins + losses
    if total == 0:
        return wins, losses, 0.0, 0.0
    return wins, losses, wins / total, losses / total


def forecast_errors(actual: Iterable[float], predicted: Iterable[float], epsilon: float = 1e-8) -> tuple[float, float, float]:
    pairs = [(a, p) for a, p in zip(actual, predicted) if a is not None and p is not None]
    if not pairs:
        return 0.0, 0.0, 0.0

    absolute_errors = [abs(a - p) for a, p in pairs]
    squared_errors = [(a - p) ** 2 for a, p in pairs]
    absolute_percentage_errors = [abs(a - p) / max(abs(a), epsilon) for a, p in pairs]

    mae = safe_mean(absolute_errors)
    rmse = sqrt(safe_mean(squared_errors))
    mape = safe_mean(absolute_percentage_errors)
    return mae, rmse, mape


def calculate_metrics(
    returns: Iterable[float],
    equity_curve: Iterable[float],
    actual_next_returns: Iterable[float] | None = None,
    predicted_next_returns: Iterable[float] | None = None,
    annualization_days: int = 365,
) -> MetricsRow:
    values = list(returns)
    equity_values = list(equity_curve)
    wins, losses, win_rate, loss_rate = win_loss_counts(values)

    mae = rmse = mape = None
    if actual_next_returns is not None and predicted_next_returns is not None:
        mae, rmse, mape = forecast_errors(actual_next_returns, predicted_next_returns)

    return MetricsRow(
        sharpe=sharpe_ratio(values, annualization_days),
        sortino=sortino_ratio(values, annualization_days),
        max_drawdown=max_drawdown(equity_values),
        win_rate=win_rate,
        loss_rate=loss_rate,
        wins=wins,
        losses=losses,
        mae=mae,
        rmse=rmse,
        mape=mape,
    )
