"""Spot-only trading rules for HMM probability rows."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProbabilityInput:
    asset: str
    p_bullish: float
    p_bearish: float
    p_consolidation: float


@dataclass(frozen=True)
class TargetDecision:
    action: str
    target_weight: float
    reason: str


def choose_target_weight(
    probabilities: ProbabilityInput,
    current_weight: float,
    threshold: float = 0.70,
    max_asset_weight: float = 0.25,
) -> TargetDecision:
    """Return the next spot-only target weight for one asset."""
    if current_weight < 0:
        return TargetDecision("exit", 0.0, "negative_holding_not_allowed")

    if probabilities.p_bullish >= threshold:
        return TargetDecision("enter_long", max_asset_weight, "bullish_threshold")

    if probabilities.p_bearish >= threshold:
        return TargetDecision("exit", 0.0, "bearish_threshold")

    if probabilities.p_consolidation >= threshold:
        return TargetDecision("exit", 0.0, "consolidation_threshold")

    if current_weight > 0:
        return TargetDecision("hold", min(current_weight, max_asset_weight), "no_threshold_keep_long")

    return TargetDecision("hold", 0.0, "no_threshold_stay_flat")


def normalize_probability_sum(p_bullish: float, p_bearish: float, p_consolidation: float) -> tuple[float, float, float]:
    total = p_bullish + p_bearish + p_consolidation
    if total <= 0:
        return 0.0, 0.0, 1.0
    return p_bullish / total, p_bearish / total, p_consolidation / total
