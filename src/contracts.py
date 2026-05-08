"""Explicit contracts used across the SSP_HMM strategy."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping


ASSETS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT")
REGIMES = ("bullish", "bearish", "consolidation")
FEATURE_COLUMNS = ("r_t", "vol_t", "sent_t", "liq_t")


class ContractError(ValueError):
    """Raised when data does not match a strategy boundary contract."""


@dataclass(frozen=True)
class ErrorModel:
    status: str
    code: str
    message: str
    details: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class RawOHLCVLRow:
    date: date
    asset: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    def validate(self) -> "RawOHLCVLRow":
        validate_asset(self.asset)
        for name in ("open", "high", "low", "close", "volume"):
            require_finite_positive(getattr(self, name), name)
        return self


@dataclass(frozen=True)
class RawSentimentRow:
    date: date
    asset: str
    sentiment: float

    def validate(self) -> "RawSentimentRow":
        validate_asset(self.asset)
        require_finite(self.sentiment, "sentiment")
        return self


@dataclass(frozen=True)
class RawLiquidityRow:
    date: date
    asset: str
    liquidity: float

    def validate(self) -> "RawLiquidityRow":
        validate_asset(self.asset)
        require_finite_positive(self.liquidity, "liquidity")
        return self


@dataclass(frozen=True)
class FeatureRow:
    date: date
    asset: str
    r_t: float
    vol_t: float
    sent_t: float
    liq_t: float
    raw_log_return: float
    next_log_return: float | None
    close: float

    def validate(self) -> "FeatureRow":
        validate_asset(self.asset)
        for name in FEATURE_COLUMNS + ("raw_log_return", "close"):
            require_finite(getattr(self, name), name)
        if self.next_log_return is not None:
            require_finite(self.next_log_return, "next_log_return")
        return self


@dataclass(frozen=True)
class ProbabilityRow:
    date: date
    asset: str
    p_bullish: float
    p_bearish: float
    p_consolidation: float
    expected_next_log_return: float

    def validate(self) -> "ProbabilityRow":
        validate_asset(self.asset)
        probabilities = (self.p_bullish, self.p_bearish, self.p_consolidation)
        for name, value in zip(("p_bullish", "p_bearish", "p_consolidation"), probabilities):
            require_probability(value, name)
        if abs(sum(probabilities) - 1.0) > 1e-6:
            raise ContractError("probability columns must sum to 1.0")
        require_finite(self.expected_next_log_return, "expected_next_log_return")
        return self


@dataclass(frozen=True)
class StrategySignal:
    date: date
    asset: str
    action: str
    target_weight: float
    reason: str

    def validate(self) -> "StrategySignal":
        validate_asset(self.asset)
        if self.action not in {"enter_long", "exit", "hold"}:
            raise ContractError(f"unsupported action: {self.action}")
        if self.target_weight < 0 or self.target_weight > 1:
            raise ContractError("target_weight must be inside [0, 1]")
        return self


@dataclass(frozen=True)
class TradeRow:
    date: date
    asset: str
    previous_weight: float
    target_weight: float
    reason: str

    def validate(self) -> "TradeRow":
        validate_asset(self.asset)
        if self.previous_weight < 0 or self.target_weight < 0:
            raise ContractError("spot-only trades cannot have negative weights")
        return self


@dataclass(frozen=True)
class MetricsRow:
    sharpe: float
    sortino: float
    max_drawdown: float
    win_rate: float
    loss_rate: float
    wins: int
    losses: int
    mae: float | None
    rmse: float | None
    mape: float | None


def as_plain_dict(row: Any) -> dict[str, Any]:
    return asdict(row)


def parse_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str):
        return datetime.fromisoformat(value[:10]).date()
    raise ContractError(f"cannot parse date from {value!r}")


def normalize_asset(asset: str) -> str:
    normalized = asset.upper().replace("/", "").replace("-", "").strip()
    if normalized.endswith("USD") and not normalized.endswith("USDT"):
        normalized = normalized[:-3] + "USDT"
    return normalized


def validate_asset(asset: str) -> None:
    if normalize_asset(asset) not in ASSETS:
        raise ContractError(f"unsupported asset: {asset}")


def ensure_columns(columns: Iterable[str], required: Iterable[str], context: str) -> None:
    missing = [column for column in required if column not in set(columns)]
    if missing:
        raise ContractError(f"{context} missing required columns: {missing}")


def require_finite(value: float, name: str) -> None:
    if not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        raise ContractError(f"{name} must be a finite number")


def require_finite_positive(value: float, name: str) -> None:
    require_finite(value, name)
    if value <= 0:
        raise ContractError(f"{name} must be positive")


def require_probability(value: float, name: str) -> None:
    require_finite(value, name)
    if value < 0 or value > 1:
        raise ContractError(f"{name} must be inside [0, 1]")
