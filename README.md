# SSP_HMM

Spot-only daily Hidden Markov Model strategy for crypto trading on QuantConnect.

The first version trades `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, and `BNBUSDT` with one daily signal per asset. Bullish regimes target a 25% long allocation, bearish and consolidation regimes exit to cash, and the algorithm never shorts or uses leverage.

## Project Layout

```text
SSP_HMM/
|-- main.py
|-- config.json
|-- config.yaml
|-- data/
|-- notebooks/
|-- src/
|-- results/
|-- requirements.txt
`-- README.md
```

## Data Flow

Raw data is prepared outside QuantConnect, then the exported `data/hmm_signals.csv` file is uploaded to QuantConnect Object Store with key `hmm_signals.csv`.

Required raw inputs:

- `data/raw_ohlcvl.csv`: `date,asset,open,high,low,close,volume`
- `data/raw_sentiment.csv`: `date,asset,sentiment`

Optional diagnostics input:

- `data/raw_liquidity.csv`: current orderbook snapshot diagnostics only. It is not used for historical HMM training.

## Commands

Use the local virtual environment for project commands:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m src.data collect-cryptoquant --from-date 2024-01-01 --to-date 2025-01-01
.\.venv\Scripts\python.exe -m src.data collect-coinstats
.\.venv\Scripts\python.exe -m src.data collect-binance --date 2025-01-01
.\.venv\Scripts\python.exe -m src.data prepare
.\.venv\Scripts\python.exe -m src.hmm_model train
.\.venv\Scripts\python.exe -m src.backtest
.\.venv\Scripts\python.exe -m src.data export-lean-data --data-root ..\data
```

`AlgorithmImports` is provided by QuantConnect/Lean and is not installed through `pip`.

CryptoQuant collection reads `CRYPTOQUANT_ACCESS_TOKEN` from `.env` or the shell. BTC/ETH use CryptoQuant spot Binance pairs; SOL/BNB use the CryptoQuant `alt` endpoint.

CoinStats collection reads `COINSTATS_API_KEY` from `.env` or the shell. The default mode uses `/insights/fear-and-greed/chart` and writes one marketwide daily sentiment value per configured asset.

Binance collection uses public spot market data. The default transport is the official WebSocket API `depth` request and writes current orderbook liquidity snapshots for smoke tests, live diagnostics, and execution filters only. Historical HMM training does not use Binance depth snapshots.

Historical `liq_t` is built from OHLCV/trade proxies that exist through time: base/quote volume when available, trade counts when available, taker-buy volumes when available, high-low range, close-to-close volatility, ATR-style high-low range, volume/volatility ratio, rolling volume/quote-volume z-scores, and Amihud illiquidity. Sparse orderbook features with more than `30%` missing values are dropped and reported.

Run tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s src -p "test_*.py"
```

## Lean CLI Use

`config.json` is the QuantConnect/Lean project configuration. It defines the same parameters that `main.py` reads with `GetParameter`: `start_date`, `end_date`, `initial_cash`, `account_currency`, `threshold`, `max_asset_weight`, and `signal_key`.

The current defaults are set for the historical validation window from `2025-05-06` through `2026-01-15`:

```json
"start_date": "2025-05-06",
"end_date": "2026-01-15",
"account_currency": "USDT"
```

From the directory that contains this project folder, initialize/log in once:

```powershell
lean init
lean login
```

For a local Lean backtest, keep `data/hmm_signals.csv` in this project folder or place the same file in the local Object Store under key `hmm_signals.csv`. Then run:

```powershell
lean backtest SSP_HMM --download-data --no-update
```

The QuantConnect entrypoint subscribes to Binance crypto at hourly resolution because the local data provider may not supply daily Binance crypto files. Strategy decisions still happen once per day from the precomputed daily HMM signal file.

If QuantConnect API data is unavailable for the smoke window, export local LEAN-format crypto bars from `data/raw_ohlcvl.csv` and backtest without `--download-data`:

```powershell
cd SSP_HMM
.\.venv\Scripts\python.exe -m src.data export-lean-data --data-root ..\data
cd ..
lean backtest SSP_HMM --no-update
```

For a cloud backtest, upload the signal file to Object Store, push the project, then run the cloud backtest:

```powershell
lean cloud object-store set hmm_signals.csv SSP_HMM\data\hmm_signals.csv
lean cloud push --project SSP_HMM
lean cloud backtest SSP_HMM --push
```

Use parameter overrides when testing a different date window, threshold, allocation, cash amount, or signal key:

```powershell
lean backtest SSP_HMM --parameter start_date 2025-05-06 --parameter end_date 2026-01-15 --parameter initial_cash 100000 --parameter account_currency USDT --parameter threshold 0.75 --parameter max_asset_weight 0.20
```

## QuantConnect Use

`main.py` is a QuantConnect cloud-compatible wrapper. It starts with `from AlgorithmImports import *`, defines exactly one `QCAlgorithm` subclass, and only consumes pre-generated HMM signals. HMM training, feature preparation, API collection, and local research remain in `src/`.

1. Upload this project to QuantConnect or Lean CLI.
2. Upload `data/hmm_signals.csv` into Object Store as `hmm_signals.csv`.
3. Run `main.py`.

The QuantConnect entrypoint also falls back to a local `data/hmm_signals.csv` file for local Lean runs.
