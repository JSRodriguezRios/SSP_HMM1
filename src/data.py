"""Data loading, API adapters, and feature preparation."""

from __future__ import annotations

import argparse
import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from .api_schemas import (
    BINANCE_WS_API_URL,
    build_binance_depth_request,
    build_cryptoquant_ohlcvl_request,
    build_coinstats_fear_greed_request,
    parse_coinstats_fear_greed_payload,
    parse_binance_depth_payload,
    parse_cryptoquant_ohlcvl_payload,
)
from .contracts import ASSETS, FEATURE_COLUMNS, ContractError, ensure_columns, normalize_asset

LOGGER = logging.getLogger(__name__)
OPTIONAL_OHLCVL_COLUMNS = (
    "base_volume",
    "quote_volume",
    "number_of_trades",
    "taker_buy_base_volume",
    "taker_buy_quote_volume",
)
LIQUIDITY_WARNING_PROXY = "liq_t uses historical OHLCV liquidity proxies, not Binance orderbook depth"
LIQUIDITY_WARNING_DROPPED_ORDERBOOK = (
    "orderbook liquidity was dropped from HMM training because missing_fraction={missing_fraction:.2%} "
    "exceeds max_missing_fraction={max_missing_fraction:.2%}"
)


@dataclass(frozen=True)
class HttpResponse:
    status: str
    code: str
    message: str
    payload: Any | None = None


class JsonApiClient:
    """Tiny requests wrapper for API schemas that will be finalized later."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout: int = 30,
        auth_header_name: str = "Authorization",
        auth_prefix: str | None = "Bearer",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.auth_header_name = auth_header_name
        self.auth_prefix = auth_prefix

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> HttpResponse:
        import requests

        headers = {}
        if self.api_key:
            headers[self.auth_header_name] = f"{self.auth_prefix} {self.api_key}" if self.auth_prefix else self.api_key

        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            response = requests.get(url, params=params or {}, headers=headers, timeout=self.timeout)
            response.raise_for_status()
            return HttpResponse("ok", "http_ok", "request succeeded", response.json())
        except requests.HTTPError as exc:
            payload = _response_json_or_none(exc.response)
            message = _api_error_message(payload) or str(exc)
            status_code = getattr(exc.response, "status_code", "unknown")
            return HttpResponse("error", f"http_{status_code}", message, payload)
        except requests.RequestException as exc:
            return HttpResponse("error", "http_error", str(exc))


class CryptoQuantClient(JsonApiClient):
    """CryptoQuant adapter shell. Final endpoint paths depend on the provided API schema."""

    def __init__(self, api_key: str | None = None, timeout: int = 30) -> None:
        super().__init__("https://api.cryptoquant.com", api_key=api_key, timeout=timeout)

    def fetch_ohlcvl(
        self,
        asset: str,
        window: str = "day",
        exchange: str = "binance",
        market: str = "spot",
        start: str | None = None,
        end: str | None = None,
        limit: int = 100000,
    ) -> HttpResponse:
        request = build_cryptoquant_ohlcvl_request(
            asset,
            window=window,
            exchange=exchange,
            market=market,
            start=start,
            end=end,
            limit=limit,
        )
        response = self.get_json(request.path, params=request.params)
        if response.status != "ok":
            return response
        try:
            return HttpResponse(
                "ok",
                "cryptoquant_ohlcvl_parsed",
                "CryptoQuant OHLCV payload parsed",
                parse_cryptoquant_ohlcvl_payload(response.payload, asset),
            )
        except ContractError as exc:
            return HttpResponse("error", "bad_cryptoquant_payload", str(exc))


def cryptoquant_client_from_env(timeout: int = 30) -> CryptoQuantClient:
    load_dotenv_if_available()
    token = os.getenv("CRYPTOQUANT_ACCESS_TOKEN") or os.getenv("CRYPTOQUANT_API_KEY")
    if not token:
        raise ContractError("missing CRYPTOQUANT_ACCESS_TOKEN environment variable")
    return CryptoQuantClient(api_key=token, timeout=timeout)


def collect_cryptoquant_ohlcvl(
    output_path: str | Path,
    assets: tuple[str, ...] = ASSETS,
    window: str = "day",
    exchange: str = "binance",
    market: str = "spot",
    start: str | None = None,
    end: str | None = None,
    limit: int = 100000,
    client: CryptoQuantClient | None = None,
):
    pd = _require_pandas()
    client = client or cryptoquant_client_from_env()
    rows: list[dict[str, Any]] = []

    for asset in assets:
        response = client.fetch_ohlcvl(
            asset,
            window=window,
            exchange=exchange,
            market=market,
            start=start,
            end=end,
            limit=limit,
        )
        if response.status != "ok":
            raise ContractError(f"CryptoQuant collection failed for {asset}: {response.message}")
        rows.extend(response.payload or [])

    columns = ["date", "asset", "open", "high", "low", "close", "volume", *OPTIONAL_OHLCVL_COLUMNS]
    frame = pd.DataFrame(rows)
    for column in columns:
        if column not in frame.columns:
            frame[column] = None
    frame = frame[columns]
    frame = frame.dropna(subset=["date", "asset", "open", "high", "low", "close", "volume"])
    frame = frame.sort_values(["asset", "date"]).reset_index(drop=True)
    write_table(frame, output_path)
    return frame


class CoinStatsClient(JsonApiClient):
    """CoinStats adapter shell. Final endpoint paths depend on the provided API schema."""

    def __init__(self, api_key: str | None = None, timeout: int = 30) -> None:
        super().__init__(
            "https://openapiv1.coinstats.app",
            api_key=api_key,
            timeout=timeout,
            auth_header_name="X-API-KEY",
            auth_prefix=None,
        )

    def fetch_fear_greed(self, assets: tuple[str, ...] = ASSETS) -> HttpResponse:
        request = build_coinstats_fear_greed_request(history=False)
        response = self.get_json(request.path, params=request.params)
        if response.status != "ok":
            return response
        return self._parse_fear_greed_response(response, assets)

    def fetch_fear_greed_chart(self, assets: tuple[str, ...] = ASSETS) -> HttpResponse:
        request = build_coinstats_fear_greed_request(history=True)
        response = self.get_json(request.path, params=request.params)
        if response.status != "ok":
            return response
        return self._parse_fear_greed_response(response, assets)

    def _parse_fear_greed_response(self, response: HttpResponse, assets: tuple[str, ...]) -> HttpResponse:
        try:
            return HttpResponse(
                "ok",
                "coinstats_sentiment_parsed",
                "CoinStats fear-and-greed payload parsed",
                parse_coinstats_fear_greed_payload(response.payload, assets),
            )
        except ContractError as exc:
            return HttpResponse("error", "bad_coinstats_payload", str(exc))


def coinstats_client_from_env(timeout: int = 30) -> CoinStatsClient:
    load_dotenv_if_available()
    token = os.getenv("COINSTATS_API_KEY")
    if not token:
        raise ContractError("missing COINSTATS_API_KEY environment variable")
    return CoinStatsClient(api_key=token, timeout=timeout)


def collect_coinstats_sentiment(
    output_path: str | Path,
    assets: tuple[str, ...] = ASSETS,
    history: bool = True,
    client: CoinStatsClient | None = None,
):
    pd = _require_pandas()
    client = client or coinstats_client_from_env()
    response = client.fetch_fear_greed_chart(assets=assets) if history else client.fetch_fear_greed(assets=assets)
    if response.status != "ok":
        raise ContractError(f"CoinStats collection failed: {response.message}")

    frame = pd.DataFrame(response.payload or [], columns=["date", "asset", "sentiment"])
    frame = frame.dropna(subset=["date", "asset", "sentiment"])
    frame = frame.sort_values(["asset", "date"]).reset_index(drop=True)
    write_table(frame, output_path)
    return frame


class BinanceOrderBookClient(JsonApiClient):
    """Binance spot orderbook adapter for daily liquidity snapshots."""

    def __init__(self, timeout: int = 30, ws_url: str = BINANCE_WS_API_URL) -> None:
        super().__init__("https://api.binance.com", timeout=timeout)
        self.ws_url = ws_url

    def fetch_liquidity_snapshot(
        self,
        symbol: str,
        limit: int = 1000,
        transport: str = "websocket",
    ) -> HttpResponse:
        if transport == "websocket":
            response = self.fetch_depth_websocket(symbol, limit=limit)
        elif transport == "rest":
            response = self.fetch_depth_rest(symbol, limit=limit)
        else:
            return HttpResponse("error", "bad_transport", f"unsupported Binance transport: {transport}")
        if response.status != "ok":
            return response
        try:
            orderbook = parse_binance_depth_payload(response.payload)
            return HttpResponse(
                "ok",
                "liquidity_calculated",
                "liquidity snapshot calculated",
                calculate_orderbook_liquidity(orderbook),
            )
        except (ContractError, KeyError, TypeError, ValueError) as exc:
            return HttpResponse("error", "bad_orderbook_payload", str(exc))

    def fetch_depth_websocket(self, symbol: str, limit: int = 1000) -> HttpResponse:
        try:
            from websocket import create_connection
        except ImportError:
            return HttpResponse("error", "missing_websocket_client", "websocket-client is required for Binance WS API")

        request = build_binance_depth_request(symbol, limit=limit, return_rate_limits=False)
        connection = None
        try:
            connection = create_connection(self.ws_url, timeout=self.timeout)
            connection.send(json.dumps(request))
            payload = json.loads(connection.recv())
            return HttpResponse("ok", "binance_ws_ok", "Binance depth response received", payload)
        except (OSError, ValueError) as exc:
            return HttpResponse("error", "binance_ws_error", str(exc))
        finally:
            if connection is not None:
                connection.close()

    def fetch_depth_rest(self, symbol: str, limit: int = 1000) -> HttpResponse:
        request = build_binance_depth_request(symbol, limit=limit)
        return self.get_json("/api/v3/depth", params=request["params"])


def calculate_orderbook_liquidity(orderbook: dict[str, Any]) -> dict[str, float]:
    """Calculate compact liquidity features from a Binance depth payload."""
    bids = [(float(price), float(size)) for price, size in orderbook["bids"]]
    asks = [(float(price), float(size)) for price, size in orderbook["asks"]]
    if not bids or not asks:
        raise ValueError("orderbook requires at least one bid and one ask")

    best_bid = max(price for price, _ in bids)
    best_ask = min(price for price, _ in asks)
    mid = (best_bid + best_ask) / 2.0
    bid_notional = sum(price * size for price, size in bids)
    ask_notional = sum(price * size for price, size in asks)
    total = bid_notional + ask_notional
    imbalance = (bid_notional - ask_notional) / total if total else 0.0
    spread_bps = ((best_ask - best_bid) / mid) * 10000.0 if mid else 0.0
    return {
        "liquidity": total,
        "bid_notional": bid_notional,
        "ask_notional": ask_notional,
        "spread_bps": spread_bps,
        "imbalance": imbalance,
    }


def collect_binance_liquidity(
    output_path: str | Path,
    assets: tuple[str, ...] = ASSETS,
    limit: int = 1000,
    snapshot_date: str | date | None = None,
    transport: str = "websocket",
    client: BinanceOrderBookClient | None = None,
):
    pd = _require_pandas()
    client = client or BinanceOrderBookClient()
    date_value = _snapshot_date_string(snapshot_date)
    rows: list[dict[str, Any]] = []

    for asset in assets:
        response = client.fetch_liquidity_snapshot(asset, limit=limit, transport=transport)
        if response.status != "ok":
            raise ContractError(f"Binance liquidity collection failed for {asset}: {response.message}")
        payload = response.payload or {}
        rows.append(
            {
                "date": date_value,
                "asset": normalize_asset(asset),
                "liquidity": payload["liquidity"],
                "bid_notional": payload["bid_notional"],
                "ask_notional": payload["ask_notional"],
                "spread_bps": payload["spread_bps"],
                "imbalance": payload["imbalance"],
            }
        )

    frame = pd.DataFrame(
        rows,
        columns=["date", "asset", "liquidity", "bid_notional", "ask_notional", "spread_bps", "imbalance"],
    )
    frame = frame.sort_values(["asset", "date"]).reset_index(drop=True)
    write_table(frame, output_path)
    return frame


def _snapshot_date_string(value: str | date | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return datetime.fromisoformat(str(value)[:10]).date().isoformat()


def load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def _response_json_or_none(response) -> Any | None:
    if response is None:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def _api_error_message(payload: Any | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    message = payload.get("message") or payload.get("error")
    return str(message) if message else None


def _lean_timestamp(value, resolution: str) -> str:
    timestamp = value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    if isinstance(timestamp, date) and not isinstance(timestamp, datetime):
        timestamp = datetime(timestamp.year, timestamp.month, timestamp.day)
    if resolution == "daily":
        return timestamp.strftime("%Y%m%d 00:00")
    return timestamp.strftime("%Y%m%d %H:00")


def _lean_number(value: Any) -> str:
    return f"{float(value):.10f}".rstrip("0").rstrip(".")


def _lean_trade_line(row, resolution: str) -> str:
    return ",".join(
        [
            _lean_timestamp(row.date, resolution),
            _lean_number(row.open),
            _lean_number(row.high),
            _lean_number(row.low),
            _lean_number(row.close),
            _lean_number(row.volume),
        ]
    )


def _lean_quote_line(row, resolution: str, spread_fraction: float) -> str:
    bid_multiplier = 1.0 - spread_fraction
    ask_multiplier = 1.0 + spread_fraction
    bid_volume = max(float(row.volume) / 2.0, 0.0)
    ask_volume = bid_volume
    return ",".join(
        [
            _lean_timestamp(row.date, resolution),
            _lean_number(float(row.open) * bid_multiplier),
            _lean_number(float(row.high) * bid_multiplier),
            _lean_number(float(row.low) * bid_multiplier),
            _lean_number(float(row.close) * bid_multiplier),
            _lean_number(bid_volume),
            _lean_number(float(row.open) * ask_multiplier),
            _lean_number(float(row.high) * ask_multiplier),
            _lean_number(float(row.low) * ask_multiplier),
            _lean_number(float(row.close) * ask_multiplier),
            _lean_number(ask_volume),
        ]
    )


def _write_lean_zip(path: Path, entry_name: str, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(entry_name, payload)


def read_table(path: str | Path):
    pd = _require_pandas()
    path = Path(path)
    if path.suffix.lower() == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path)


def write_table(frame, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".parquet":
        frame.to_parquet(path, index=False)
    else:
        frame.to_csv(path, index=False)


def export_lean_crypto_data(
    ohlcvl,
    data_root: str | Path,
    market: str = "binance",
    resolutions: tuple[str, ...] = ("hour", "daily"),
    spread_fraction: float = 0.0001,
) -> dict[str, int]:
    """Export OHLCV rows into LEAN local crypto trade/quote zip files."""
    frame = _standardize_ohlcvl(ohlcvl).sort_values(["asset", "date"])
    data_root = Path(data_root)
    counts: dict[str, int] = {}

    for resolution in resolutions:
        if resolution not in {"hour", "daily"}:
            raise ContractError("LEAN crypto export resolution must be 'hour' or 'daily'")
        resolution_dir = data_root / "crypto" / market.lower() / resolution
        resolution_dir.mkdir(parents=True, exist_ok=True)

        for asset, asset_frame in frame.groupby("asset"):
            ticker = str(asset).lower()
            trade_lines = [_lean_trade_line(row, resolution) for row in asset_frame.itertuples(index=False)]
            quote_lines = [_lean_quote_line(row, resolution, spread_fraction) for row in asset_frame.itertuples(index=False)]

            _write_lean_zip(resolution_dir / f"{ticker}_trade.zip", f"{ticker}.csv", trade_lines)
            _write_lean_zip(resolution_dir / f"{ticker}_quote.zip", f"{ticker}.csv", quote_lines)
            counts[f"{resolution}/{ticker}_trade"] = len(trade_lines)
            counts[f"{resolution}/{ticker}_quote"] = len(quote_lines)
    return counts


def load_config(path: str | Path = "config.yaml") -> dict[str, Any]:
    import yaml

    with Path(path).open("r", encoding="utf-8") as file:
        return yaml.safe_load(file)


def prepare_features(
    ohlcvl,
    sentiment,
    liquidity=None,
    rolling_window: int = 30,
    min_periods: int = 5,
    assets: tuple[str, ...] = ASSETS,
    max_liquidity_missing_fraction: float = 0.30,
):
    """Merge raw data and create past-only z-scored HMM features.

    Historical HMM training uses OHLCV-derived liquidity proxies for ``liq_t``.
    Binance orderbook depth is current snapshot data, so it is kept out of
    model features and only assessed for diagnostics warnings.
    """
    pd = _require_pandas()
    np = _require_numpy()

    ohlcvl = _standardize_ohlcvl(ohlcvl)
    sentiment = _standardize_sentiment(sentiment)
    liquidity = _standardize_liquidity(liquidity) if liquidity is not None else _empty_liquidity_frame(pd)

    allowed = set(assets)
    ohlcvl = ohlcvl[ohlcvl["asset"].isin(allowed)].copy()
    sentiment = sentiment[sentiment["asset"].isin(allowed)].copy()
    liquidity = liquidity[liquidity["asset"].isin(allowed)].copy()

    merged = ohlcvl.merge(sentiment, on=["date", "asset"], how="left")
    merged = merged.merge(liquidity, on=["date", "asset"], how="left")
    merged = merged.sort_values(["asset", "date"]).reset_index(drop=True)

    merged["sentiment"] = merged.groupby("asset")["sentiment"].ffill().fillna(0.0)
    merged["raw_log_return"] = merged.groupby("asset")["close"].transform(lambda values: np.log(values).diff())
    merged["base_volume"] = merged["base_volume"].fillna(merged["volume"])
    merged["quote_volume"] = merged["quote_volume"].fillna(merged["close"] * merged["base_volume"])
    merged["raw_volume_log"] = np.log1p(merged["base_volume"].clip(lower=0))
    merged["raw_quote_volume_log"] = np.log1p(merged["quote_volume"].clip(lower=0))
    merged["next_log_return"] = merged.groupby("asset")["raw_log_return"].shift(-1)
    merged["raw_high_low_range"] = np.log(merged["high"] / merged["low"])
    merged["raw_close_to_close_volatility"] = merged.groupby("asset")["raw_log_return"].transform(
        lambda values: values.rolling(rolling_window, min_periods=min_periods).std(ddof=0)
    )
    merged["raw_atr_proxy"] = merged.groupby("asset")["raw_high_low_range"].transform(
        lambda values: values.rolling(rolling_window, min_periods=min_periods).mean()
    )
    volatility_floor = merged["raw_close_to_close_volatility"].abs().clip(lower=1e-12)
    merged["raw_volume_volatility_ratio"] = np.log1p(merged["base_volume"].clip(lower=0) / volatility_floor)
    merged["raw_amihud_illiquidity"] = (
        merged["raw_log_return"].abs() / merged["quote_volume"].replace(0, float("nan"))
    )

    source_to_feature = {
        "raw_log_return": "r_t",
        "raw_volume_log": "vol_t",
        "sentiment": "sent_t",
    }
    for source, feature in source_to_feature.items():
        merged[feature] = _past_only_zscore(merged, source, rolling_window, min_periods)
    merged["liq_t"], liquidity_warnings, orderbook_missing_fraction = _historical_liquidity_proxy_zscore(
        merged,
        rolling_window=rolling_window,
        min_periods=min_periods,
        max_missing_fraction=max_liquidity_missing_fraction,
    )

    output_columns = ["date", "asset", "close", "raw_log_return", "next_log_return", *FEATURE_COLUMNS]
    features = merged.dropna(subset=["raw_log_return"])[output_columns].copy()
    for column in ("r_t", "vol_t", "sent_t"):
        features[column] = features[column].replace([np.inf, -np.inf], 0.0).fillna(0.0)
    features["liq_t"] = features["liq_t"].replace([np.inf, -np.inf], float("nan"))
    features["date"] = pd.to_datetime(features["date"]).dt.strftime("%Y-%m-%d")
    features["liquidity_feature_source"] = "historical_proxy"
    features["liquidity_feature_warning"] = " | ".join(liquidity_warnings)
    features["orderbook_liquidity_missing_fraction"] = orderbook_missing_fraction
    return features.reset_index(drop=True)


def prepare_features_from_paths(
    ohlcvl_path: str | Path,
    sentiment_path: str | Path,
    liquidity_path: str | Path,
    output_path: str | Path,
    rolling_window: int = 30,
    min_periods: int = 5,
    max_liquidity_missing_fraction: float = 0.30,
):
    liquidity = read_table(liquidity_path) if Path(liquidity_path).exists() else None
    features = prepare_features(
        read_table(ohlcvl_path),
        read_table(sentiment_path),
        liquidity,
        rolling_window=rolling_window,
        min_periods=min_periods,
        max_liquidity_missing_fraction=max_liquidity_missing_fraction,
    )
    write_table(features, output_path)
    return features


def _standardize_ohlcvl(frame):
    pd = _require_pandas()
    frame = frame.copy()
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    ensure_columns(frame.columns, ("date", "asset", "open", "high", "low", "close", "volume"), "ohlcvl")
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    frame["asset"] = frame["asset"].map(normalize_asset)
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    for column in OPTIONAL_OHLCVL_COLUMNS:
        if column not in frame.columns:
            frame[column] = float("nan")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["date", "asset", "open", "high", "low", "close", "volume"])
    positive_mask = (frame[["open", "high", "low", "close", "volume"]] > 0).all(axis=1)
    columns = ["date", "asset", "open", "high", "low", "close", "volume", *OPTIONAL_OHLCVL_COLUMNS]
    return frame.loc[positive_mask, columns].copy()


def _standardize_sentiment(frame):
    pd = _require_pandas()
    frame = frame.copy()
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    ensure_columns(frame.columns, ("date", "asset", "sentiment"), "sentiment")
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    frame["asset"] = frame["asset"].map(normalize_asset)
    frame["sentiment"] = pd.to_numeric(frame["sentiment"], errors="coerce")
    return frame.dropna(subset=["date", "asset", "sentiment"])[["date", "asset", "sentiment"]]


def _standardize_liquidity(frame):
    pd = _require_pandas()
    if frame is None:
        return _empty_liquidity_frame(pd)
    frame = frame.copy()
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    if len(frame) == 0 and "liquidity" not in frame.columns:
        return _empty_liquidity_frame(pd)
    ensure_columns(frame.columns, ("date", "asset", "liquidity"), "liquidity")
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    frame["asset"] = frame["asset"].map(normalize_asset)
    frame["liquidity"] = pd.to_numeric(frame["liquidity"], errors="coerce")
    frame = frame.dropna(subset=["date", "asset", "liquidity"])
    return frame[frame["liquidity"] >= 0][["date", "asset", "liquidity"]]


def _empty_liquidity_frame(pd):
    return pd.DataFrame(
        {
            "date": pd.Series(dtype="datetime64[ns]"),
            "asset": pd.Series(dtype="object"),
            "liquidity": pd.Series(dtype="float64"),
        }
    )


def _historical_liquidity_proxy_zscore(
    frame,
    rolling_window: int,
    min_periods: int,
    max_missing_fraction: float,
):
    pd = _require_pandas()
    warnings = [LIQUIDITY_WARNING_PROXY]
    orderbook_missing_fraction = _missing_fraction(frame["liquidity"]) if "liquidity" in frame else 1.0
    if orderbook_missing_fraction > max_missing_fraction:
        warnings.append(
            LIQUIDITY_WARNING_DROPPED_ORDERBOOK.format(
                missing_fraction=orderbook_missing_fraction,
                max_missing_fraction=max_missing_fraction,
            )
        )
        LOGGER.warning(
            "event=drop_orderbook_liquidity missing_fraction=%.4f max_missing_fraction=%.4f",
            orderbook_missing_fraction,
            max_missing_fraction,
        )
    elif "liquidity" in frame and frame["liquidity"].notna().any():
        warnings.append("orderbook liquidity was ignored for HMM training and reserved for execution diagnostics")

    components = []
    component_specs = [
        ("raw_volume_log", 1.0),
        ("raw_quote_volume_log", 1.0),
        ("number_of_trades", 1.0),
        ("taker_buy_base_volume", 1.0),
        ("taker_buy_quote_volume", 1.0),
        ("raw_high_low_range", -1.0),
        ("raw_close_to_close_volatility", -1.0),
        ("raw_atr_proxy", -1.0),
        ("raw_volume_volatility_ratio", 1.0),
        ("raw_amihud_illiquidity", -1.0),
    ]
    for source, direction in component_specs:
        if source not in frame:
            continue
        missing_fraction = _missing_fraction(frame[source])
        if missing_fraction > max_missing_fraction:
            LOGGER.info(
                "event=drop_liquidity_proxy source=%s missing_fraction=%.4f max_missing_fraction=%.4f",
                source,
                missing_fraction,
                max_missing_fraction,
            )
            continue
        zscore = _past_only_zscore(frame, source, rolling_window, min_periods)
        components.append(zscore * direction)

    if not components:
        return pd.Series([float("nan")] * len(frame), index=frame.index), warnings, orderbook_missing_fraction

    component_frame = pd.concat(components, axis=1)
    return component_frame.mean(axis=1, skipna=True), warnings, orderbook_missing_fraction


def _missing_fraction(series) -> float:
    if len(series) == 0:
        return 1.0
    return float(series.isna().mean())


def _past_only_zscore(frame, source_column: str, rolling_window: int, min_periods: int):
    std = frame.groupby("asset")[source_column].transform(
        lambda values: values.rolling(rolling_window, min_periods=min_periods).std(ddof=0).shift(1)
    )
    mean = frame.groupby("asset")[source_column].transform(
        lambda values: values.rolling(rolling_window, min_periods=min_periods).mean().shift(1)
    )
    return (frame[source_column] - mean) / std.replace(0, float("nan"))


def _require_pandas():
    try:
        import pandas as pd
    except ImportError as exc:
        raise ContractError("pandas is required for data preparation") from exc
    return pd


def _require_numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise ContractError("numpy is required for data preparation") from exc
    return np


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare SSP_HMM feature data.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="Create normalized features from raw CSV/parquet inputs.")
    prepare.add_argument("--config", default="config.yaml")
    prepare.add_argument("--ohlcvl")
    prepare.add_argument("--sentiment")
    prepare.add_argument("--liquidity")
    prepare.add_argument("--out")
    prepare.add_argument("--max-liquidity-missing-fraction", type=float)

    lean_export = subparsers.add_parser("export-lean-data", help="Export raw OHLCV into local LEAN crypto data zips.")
    lean_export.add_argument("--config", default="config.yaml")
    lean_export.add_argument("--ohlcvl")
    lean_export.add_argument("--data-root", default="../data")
    lean_export.add_argument("--market", default="binance")
    lean_export.add_argument("--resolutions", default="hour,daily")

    cryptoquant = subparsers.add_parser("collect-cryptoquant", help="Collect daily OHLCV from CryptoQuant.")
    cryptoquant.add_argument("--config", default="config.yaml")
    cryptoquant.add_argument("--assets", nargs="*", default=None)
    cryptoquant.add_argument("--from-date", dest="from_date")
    cryptoquant.add_argument("--to-date", dest="to_date")
    cryptoquant.add_argument("--limit", type=int)
    cryptoquant.add_argument("--window")
    cryptoquant.add_argument("--exchange")
    cryptoquant.add_argument("--market")
    cryptoquant.add_argument("--out")

    coinstats = subparsers.add_parser("collect-coinstats", help="Collect sentiment from CoinStats.")
    coinstats.add_argument("--config", default="config.yaml")
    coinstats.add_argument("--assets", nargs="*", default=None)
    coinstats.add_argument("--mode", choices=("history", "current"), default=None)
    coinstats.add_argument("--out")

    binance = subparsers.add_parser("collect-binance", help="Collect orderbook liquidity from Binance.")
    binance.add_argument("--config", default="config.yaml")
    binance.add_argument("--assets", nargs="*", default=None)
    binance.add_argument("--limit", type=int)
    binance.add_argument("--date")
    binance.add_argument("--transport", choices=("websocket", "rest"), default=None)
    binance.add_argument("--out")
    return parser


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    args = _build_parser().parse_args()
    config = load_config(args.config)
    data_config = config.get("data", {})

    if args.command == "prepare":
        output = prepare_features_from_paths(
            args.ohlcvl or data_config["raw_ohlcvl_path"],
            args.sentiment or data_config["raw_sentiment_path"],
            args.liquidity or data_config["raw_liquidity_path"],
            args.out or data_config["features_path"],
            rolling_window=int(data_config.get("rolling_window", 30)),
            min_periods=int(data_config.get("min_periods", 5)),
            max_liquidity_missing_fraction=float(
                args.max_liquidity_missing_fraction
                if args.max_liquidity_missing_fraction is not None
                else data_config.get("max_liquidity_missing_fraction", 0.30)
            ),
        )
        LOGGER.info("event=features_prepared rows=%s", len(output))

    if args.command == "export-lean-data":
        resolutions = tuple(part.strip() for part in str(args.resolutions).split(",") if part.strip())
        counts = export_lean_crypto_data(
            read_table(args.ohlcvl or data_config["raw_ohlcvl_path"]),
            args.data_root,
            market=args.market,
            resolutions=resolutions,
        )
        LOGGER.info("event=lean_data_exported files=%s rows=%s", len(counts), sum(counts.values()))

    if args.command == "collect-cryptoquant":
        cryptoquant_config = config.get("cryptoquant", {})
        output = collect_cryptoquant_ohlcvl(
            args.out or data_config["raw_ohlcvl_path"],
            assets=tuple(args.assets or config.get("assets", ASSETS)),
            window=args.window or cryptoquant_config.get("window", "day"),
            exchange=args.exchange or cryptoquant_config.get("exchange", "binance"),
            market=args.market or cryptoquant_config.get("market", "spot"),
            start=args.from_date or cryptoquant_config.get("from"),
            end=args.to_date or cryptoquant_config.get("to"),
            limit=int(args.limit or cryptoquant_config.get("limit", 100000)),
        )
        LOGGER.info("event=cryptoquant_collected rows=%s", len(output))

    if args.command == "collect-coinstats":
        coinstats_config = config.get("coinstats", {})
        mode = args.mode or coinstats_config.get("mode", "history")
        output = collect_coinstats_sentiment(
            args.out or data_config["raw_sentiment_path"],
            assets=tuple(args.assets or config.get("assets", ASSETS)),
            history=mode == "history",
        )
        LOGGER.info("event=coinstats_collected rows=%s mode=%s", len(output), mode)

    if args.command == "collect-binance":
        binance_config = config.get("binance", {})
        output = collect_binance_liquidity(
            args.out or data_config["raw_liquidity_path"],
            assets=tuple(args.assets or config.get("assets", ASSETS)),
            limit=int(args.limit or binance_config.get("depth_limit", 1000)),
            snapshot_date=args.date or binance_config.get("snapshot_date"),
            transport=args.transport or binance_config.get("transport", "websocket"),
        )
        LOGGER.info("event=binance_liquidity_collected rows=%s", len(output))


if __name__ == "__main__":
    main()
