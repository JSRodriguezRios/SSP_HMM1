"""API payload parsers and request builders for external market data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable
from uuid import uuid4

from .contracts import ASSETS, ContractError, normalize_asset, validate_asset


CRYPTOQUANT_PRICE_OHLCV_PATH = "/v1/{asset}/market-data/price-ohlcv"
CRYPTOQUANT_ALT_PRICE_OHLCV_PATH = "/v1/alt/market-data/price-ohlcv"
COINSTATS_FEAR_GREED_PATH = "/insights/fear-and-greed"
COINSTATS_FEAR_GREED_CHART_PATH = "/insights/fear-and-greed/chart"
BINANCE_WS_API_URL = "wss://ws-api.binance.com:443/ws-api/v3"
CRYPTOQUANT_ALT_TOKENS = {"SOLUSDT": "sol", "BNBUSDT": "bnb"}


@dataclass(frozen=True)
class ApiRequest:
    path: str
    params: dict[str, Any]


def build_cryptoquant_ohlcvl_request(
    asset: str,
    window: str = "day",
    exchange: str = "binance",
    market: str = "spot",
    start: str | date | datetime | None = None,
    end: str | date | datetime | None = None,
    limit: int = 100000,
    response_format: str = "json",
) -> ApiRequest:
    """Build CryptoQuant Market Data V1 OHLCV request data for supported assets."""
    normalized_asset = normalize_asset(asset)
    validate_asset(normalized_asset)
    if window not in {"day", "hour", "min"}:
        raise ContractError("CryptoQuant OHLCV window must be one of: day, hour, min")
    if limit < 1 or limit > 100000:
        raise ContractError("CryptoQuant OHLCV limit must be inside [1, 100000]")

    params: dict[str, Any] = {"window": window, "limit": int(limit), "format": response_format}
    start_value = format_cryptoquant_time(start)
    end_value = format_cryptoquant_time(end)
    if start_value:
        params["from"] = start_value
    if end_value:
        params["to"] = end_value

    if normalized_asset in CRYPTOQUANT_ALT_TOKENS:
        params["token"] = CRYPTOQUANT_ALT_TOKENS[normalized_asset]
        return ApiRequest(CRYPTOQUANT_ALT_PRICE_OHLCV_PATH, params)

    base_asset = normalized_asset.removesuffix("USDT").lower()
    params["market"] = market
    params["exchange"] = exchange
    params["symbol"] = f"{base_asset}_usdt"
    return ApiRequest(CRYPTOQUANT_PRICE_OHLCV_PATH.format(asset=base_asset), params)


def format_cryptoquant_time(value: str | date | datetime | None) -> str | None:
    """Format day/hour/min query timestamps using CryptoQuant's UTC convention."""
    if value is None:
        return None
    if isinstance(value, datetime):
        has_time = bool(value.hour or value.minute or value.second or value.microsecond)
        return value.strftime("%Y%m%dT%H%M%S") if has_time else value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")

    cleaned = str(value).strip()
    if not cleaned:
        return None
    if len(cleaned) in {8, 15} and cleaned.replace("T", "").isdigit():
        return cleaned

    parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    if "T" in cleaned or " " in cleaned:
        return parsed.strftime("%Y%m%dT%H%M%S")
    return parsed.strftime("%Y%m%d")


def parse_cryptoquant_ohlcvl_payload(payload: dict[str, Any], asset: str) -> list[dict[str, Any]]:
    """Parse CryptoQuant Market Data V1 OHLCV into the raw strategy schema."""
    require_cryptoquant_success(payload)
    data = _get_path(payload, ("result", "data"), "CryptoQuant OHLCV")
    if not isinstance(data, list):
        raise ContractError("CryptoQuant OHLCV result.data must be a list")

    normalized_asset = normalize_asset(asset)
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        base_volume = _first_present(item, ("base_volume", "volume", "vol", "vol_base", "volume_base"))
        quote_volume = _first_present(item, ("quote_volume", "vol_quote", "volume_quote"))
        row = {
            "date": _date_string(item.get("date")),
            "asset": normalized_asset,
            "open": _coerce_float(item.get("open")),
            "high": _coerce_float(item.get("high")),
            "low": _coerce_float(item.get("low")),
            "close": _coerce_float(item.get("close")),
            "volume": _coerce_float(base_volume if base_volume is not None else quote_volume),
            "base_volume": _coerce_float(base_volume),
            "quote_volume": _coerce_float(quote_volume),
            "number_of_trades": _coerce_float(_first_present(item, ("number_of_trades", "trades", "trade_count"))),
            "taker_buy_base_volume": _coerce_float(
                _first_present(item, ("taker_buy_base_volume", "taker_base_volume"))
            ),
            "taker_buy_quote_volume": _coerce_float(
                _first_present(item, ("taker_buy_quote_volume", "taker_quote_volume"))
            ),
        }
        rows.append(row)
    return rows


def require_cryptoquant_success(payload: dict[str, Any]) -> str:
    """Validate CryptoQuant's status object and return its status message."""
    status = payload.get("status")
    if not isinstance(status, dict):
        raise ContractError("CryptoQuant payload missing status object")
    code = status.get("code")
    message = str(status.get("message", "unknown"))
    try:
        status_code = int(code)
    except (TypeError, ValueError) as exc:
        raise ContractError(f"CryptoQuant invalid status code: {code}") from exc
    if status_code != 200:
        raise ContractError(f"CryptoQuant error {code}: {message}")
    return message


def parse_coinstats_fear_greed_payload(
    payload: dict[str, Any],
    assets: Iterable[str] = ASSETS,
) -> list[dict[str, Any]]:
    """Parse CoinStats fear-and-greed values into per-asset sentiment rows."""
    require_coinstats_success(payload)
    source_rows = payload.get("data")
    if isinstance(source_rows, list):
        entries = [row for row in source_rows if isinstance(row, dict)]
    else:
        entries = [
            payload[key]
            for key in ("now", "yesterday", "lastWeek")
            if isinstance(payload.get(key), dict)
        ]

    rows = []
    for entry in entries:
        value = _coerce_float(entry.get("value"))
        timestamp = entry.get("timestamp") or entry.get("update_time") or entry.get("date")
        date_value = _date_string(timestamp)
        if value is None or date_value is None:
            continue
        for asset in assets:
            rows.append({"date": date_value, "asset": normalize_asset(asset), "sentiment": value})
    return rows


def build_coinstats_fear_greed_request(history: bool = True) -> ApiRequest:
    """Build CoinStats fear-and-greed request data."""
    path = COINSTATS_FEAR_GREED_CHART_PATH if history else COINSTATS_FEAR_GREED_PATH
    return ApiRequest(path, {})


def require_coinstats_success(payload: dict[str, Any]) -> None:
    """Validate CoinStats JSON error envelopes when they are present."""
    status_code = payload.get("statusCode")
    if status_code is None and payload.get("error") is None:
        return
    message = payload.get("message") or payload.get("error") or "unknown"
    try:
        code = int(status_code) if status_code is not None else 400
    except (TypeError, ValueError):
        code = 400
    if code >= 400:
        raise ContractError(f"CoinStats error {code}: {message}")


def build_binance_depth_request(
    symbol: str,
    limit: int = 1000,
    request_id: str | None = None,
    symbol_status: str | None = None,
    return_rate_limits: bool | None = None,
) -> dict[str, Any]:
    """Build the Binance WebSocket API depth request from the general scheme."""
    if limit < 1 or limit > 5000:
        raise ContractError("Binance depth limit must be inside [1, 5000]")
    params: dict[str, Any] = {"symbol": normalize_asset(symbol), "limit": int(limit)}
    if symbol_status:
        params["symbolStatus"] = symbol_status
    if return_rate_limits is not None:
        params["returnRateLimits"] = bool(return_rate_limits)
    return {
        "id": request_id or str(uuid4()),
        "method": "depth",
        "params": params,
    }


def parse_binance_depth_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the orderbook object from REST-style or WS-API-style Binance payloads."""
    require_binance_success(payload)
    if "result" in payload and isinstance(payload["result"], dict):
        payload = payload["result"]
    if "bids" not in payload or "asks" not in payload:
        raise ContractError("Binance depth payload must include bids and asks")
    return payload


def require_binance_success(payload: dict[str, Any]) -> None:
    """Validate Binance WebSocket API status/error envelope when present."""
    status = payload.get("status")
    if status is None:
        return
    try:
        status_code = int(status)
    except (TypeError, ValueError) as exc:
        raise ContractError(f"Binance invalid status code: {status}") from exc
    if status_code == 200:
        return
    error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
    code = error.get("code", "unknown")
    message = error.get("msg", "unknown")
    raise ContractError(f"Binance error {status_code}/{code}: {message}")


def binance_depth_weight(limit: int) -> int:
    """Return Binance request weight for a depth request limit."""
    if limit < 1 or limit > 5000:
        raise ContractError("Binance depth limit must be inside [1, 5000]")
    if limit <= 100:
        return 5
    if limit <= 500:
        return 25
    if limit <= 1000:
        return 50
    return 250


def _get_path(payload: dict[str, Any], path: tuple[str, ...], context: str) -> Any:
    value: Any = payload
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise ContractError(f"{context} missing payload path: {'.'.join(path)}")
        value = value[key]
    return value


def _first_present(payload: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = payload.get(key)
        if value is not None:
            return value
    return None


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _date_string(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        timestamp = float(value)
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).date().isoformat()
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    return None
