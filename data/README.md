# Data Contracts

Place raw source files here before preparing features.

Required input schemas:

`raw_ohlcvl.csv`

```csv
date,asset,open,high,low,close,volume
2025-01-01,BTCUSDT,93000,95000,92000,94500,1234.5
```

`raw_sentiment.csv`

```csv
date,asset,sentiment
2025-01-01,BTCUSDT,0.62
```

Optional `raw_liquidity.csv`

```csv
date,asset,liquidity
2025-01-01,BTCUSDT,145000000
```

`raw_liquidity.csv` is for current Binance orderbook diagnostics only. It is not used as a historical HMM training feature. If it is sparse, it is dropped and reported.

Prepared outputs:

- `features.parquet`: normalized HMM feature table.
- `hmm_signals.csv`: Object Store-ready signal file for QuantConnect.

The `liq_t` feature in `features.parquet` is a historical proxy composite, not Binance orderbook depth. It is built from OHLCV/trade fields such as base/quote volume, trade counts, taker-buy volumes, high-low range, close-to-close volatility, ATR-style range, volume/volatility, rolling volume z-scores, and Amihud illiquidity when those columns are available.

For local Lean backtests, `main.py` can read `data/hmm_signals.csv` directly. For cloud backtests, upload the same file with:

```powershell
lean cloud object-store set hmm_signals.csv SSP_HMM\data\hmm_signals.csv
```

## API Payload Roots

- CryptoQuant OHLCV: read rows from `payload["result"]["data"]`; volume accepts `volume`, `vol`, or `vol_quote`.
- CoinStats fear and greed: prefer historical `payload["data"]`; if absent, accept snapshot keys `now`, `yesterday`, and `lastWeek`.
- Binance depth: build WS-API requests with root `id`, `method`, and `params`; parse either raw `bids`/`asks` or WS `result.bids`/`result.asks`.

## CryptoQuant Collection

Set `CRYPTOQUANT_ACCESS_TOKEN` in `.env` or your shell, then run:

```powershell
python -m src.data collect-cryptoquant --from-date 2024-01-01 --to-date 2025-01-01
```

BTC/ETH requests use CryptoQuant spot Binance pairs (`btc_usdt`, `eth_usdt`). SOL/BNB requests use the `alt` endpoint with `token=sol` and `token=bnb`.

## CoinStats Collection

Set `COINSTATS_API_KEY` in `.env` or your shell, then run:

```powershell
python -m src.data collect-coinstats
```

The default `history` mode calls `/insights/fear-and-greed/chart`. Use `--mode current` for the latest snapshot from `/insights/fear-and-greed`.

## Binance Collection

Collect current public spot orderbook depth and label it with a daily snapshot date:

```powershell
python -m src.data collect-binance --date 2025-01-01
```

The default transport uses Binance WebSocket API `depth` requests at `wss://ws-api.binance.com:443/ws-api/v3`. Use `--transport rest` as a fallback for the equivalent public `/api/v3/depth` payload.

Do not train the HMM on these snapshots. Use them for smoke tests, live diagnostics, and real-time execution filters.
