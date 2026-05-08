# Diagnostic Report

Strategy: spot-only daily HMM crypto strategy  
Historical validation window: 2025-05-06 through 2026-01-15  
Local evaluated feature window: 2025-05-07 through 2026-01-15  
Assets: BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT

## Executive Summary

The strategy passed the main execution diagnostics:

- Spot-only behavior held: no negative reconstructed holdings in LEAN.
- Position cap held: max reconstructed single-asset weight was 24.7246%, below the 25% cap.
- LEAN execution completed with no runtime error.
- LEAN submitted 303 orders and filled 303 orders, with 0 rejected or invalid order events.
- Local and LEAN backtests were directionally consistent: both ended profitable, with LEAN lower due to fees, fills, lot-size rounding, and brokerage modeling.

The main strategy diagnostics to watch:

- ETHUSDT is likely overtrading: 72 allocation changes, 36 entries, 36 exits, and a 1-day median holding period.
- Average gross exposure is low at 23.03%, with 86 flat days and no days at full 100% allocation.
- The largest local drawdown started on 2025-10-08, troughed on 2025-11-03 at -7.34%, and was still unrecovered by 2026-01-15.
- HMM probabilities are highly confident, with average max probability above 0.93 for every asset. This is tradable, but should be monitored for regime overconfidence.
- Forecast direction accuracy is modest, ranging from 51.81% to 57.03% depending on asset.

## Data And Artifacts

Inputs and generated outputs:

- CryptoQuant OHLCV rows: 1,020
- CoinStats sentiment rows: 1,460
- Feature rows: 1,016
- HMM signal rows: 1,000
- LEAN local crypto data export: 16 files, 4,080 rows

Files used:

- `data/raw_ohlcvl.csv`
- `data/raw_sentiment.csv`
- `data/features.parquet`
- `data/hmm_signals.csv`
- `results/equity_curve.csv`
- `results/trades.csv`
- `results/metrics.json`
- `backtests/2026-05-05_20-30-05`

## Local Backtest

| Metric | Value |
| --- | ---: |
| Start equity | 100,000.00 |
| End equity | 112,543.21 |
| Total return | 12.54% |
| Sharpe | 1.1297 |
| Sortino | 0.9157 |
| Max drawdown | -7.34% |
| Win rate | 52.98% |
| Loss rate | 47.02% |
| MAE | 0.02151 |
| RMSE | 0.03024 |
| MAPE | 5.75465 |

The local model shows a positive return profile over the tested window, but the open drawdown into the end of the sample deserves attention before parameter tuning or live deployment.

## LEAN Backtest

Latest LEAN folder: `backtests/2026-05-06_14-57-10`

| Metric | Value |
| --- | ---: |
| Status | Completed |
| Runtime error | None |
| Total orders | 284 |
| Filled order events | 284 |
| Rejected or invalid order events | 0 |
| Start equity | 100,000.00 |
| End equity | 111,393.19 |
| Net profit | 11.393% |
| Sharpe | 0.801 |
| Sortino | 1.059 |
| Drawdown | 6.600% |
| Win rate | 74% |
| Loss rate | 26% |
| Total fees | 3,816.36 USDT |
| Portfolio turnover | 13.71% |

Local end equity exceeded LEAN end equity by 1,150.02 USDT. This gap is expected because LEAN includes more realistic execution handling: fees, bid/ask behavior, lot-size rounding, and fill modeling.

LEAN still prints a non-blocking final analysis warning, `Sequence contains no elements`, but the run completes, statistics are saved, chart equity points exist, and orders fill correctly.

## Trade Behavior

Total local allocation changes: 139  
Entries: 70  
Exits: 69  
Total weight turnover: 34.75

### Trades By Asset

| Asset | Total changes | Entries | Exits | Median hold days | Mean hold days | Max hold days |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BTCUSDT | 28 | 14 | 14 | 4.0 | 4.86 | 11 |
| ETHUSDT | 72 | 36 | 36 | 1.0 | 1.00 | 1 |
| SOLUSDT | 24 | 12 | 12 | 5.5 | 6.42 | 16 |
| BNBUSDT | 15 | 8 | 7 | 3.0 | 6.50 | 19 |

ETHUSDT is the clear churn outlier. Every ETHUSDT holding period was 1 day, which suggests the 0.70 threshold and consolidation exit rule may be too reactive for ETH in this sample.

### Trade Reasons

| Reason | Count |
| --- | ---: |
| Bullish threshold | 70 |
| Consolidation threshold | 39 |
| Bearish threshold | 30 |

### Asset And Reason Matrix

| Asset | Bullish entries | Bearish exits | Consolidation exits |
| --- | ---: | ---: | ---: |
| BTCUSDT | 14 | 14 | 0 |
| ETHUSDT | 36 | 0 | 36 |
| SOLUSDT | 12 | 11 | 1 |
| BNBUSDT | 8 | 5 | 2 |

The strategy exits BTCUSDT and SOLUSDT mostly on bearish signals, but exits ETHUSDT entirely on consolidation. That behavior is coherent with the current rules, but it is a good candidate for refinement.

## Exposure

| Metric | Value |
| --- | ---: |
| Average gross exposure | 23.03% |
| Median gross exposure | 25.00% |
| Max gross exposure | 50.00% |
| Average active assets | 0.92 |
| Max active assets | 2 |
| Flat days | 86 |
| Fully allocated days | 0 |

### Exposure By Asset

| Asset | Days in market | Percent of days | Average weight | Max weight |
| --- | ---: | ---: | ---: | ---: |
| BTCUSDT | 68 | 26.77% | 6.69% | 25.00% |
| ETHUSDT | 36 | 14.17% | 3.54% | 25.00% |
| SOLUSDT | 77 | 30.31% | 7.58% | 25.00% |
| BNBUSDT | 53 | 20.87% | 5.22% | 25.00% |

The system is conservative: it rarely holds more than one asset and never holds all four. That reduces risk, but it also means the HMM thresholding rules are leaving substantial capital idle.

## Drawdowns

Largest local drawdown:

- Peak date: 2025-10-08
- Trough date: 2025-11-03
- Depth: -7.34%
- Recovery: not recovered by 2026-01-15

Top drawdown periods:

| Start | Trough | Recovery | Depth | Days |
| --- | --- | --- | ---: | ---: |
| 2025-10-08 | 2025-11-03 | Open | -7.34% | 99 |
| 2025-05-14 | 2025-06-05 | 2025-06-16 | -4.87% | 33 |
| 2025-09-21 | 2025-09-25 | 2025-10-03 | -3.96% | 12 |
| 2025-07-27 | 2025-08-02 | 2025-08-09 | -3.38% | 13 |
| 2025-08-14 | 2025-08-19 | 2025-08-22 | -2.46% | 8 |

The unrecovered drawdown is the main risk item from this run. Before live deployment, the next diagnostic should inspect which assets and signal transitions contributed most between 2025-10-08 and 2026-01-15.

## Signal Diagnostics

### Threshold Counts

| Asset | Bullish >= 0.70 | Bearish >= 0.70 | Consolidation >= 0.70 | No state >= 0.70 | Avg max probability |
| --- | ---: | ---: | ---: | ---: | ---: |
| BTCUSDT | 60 | 63 | 107 | 20 | 0.9335 |
| ETHUSDT | 37 | 149 | 37 | 27 | 0.9378 |
| SOLUSDT | 70 | 63 | 101 | 16 | 0.9411 |
| BNBUSDT | 50 | 133 | 61 | 6 | 0.9772 |

The model is rarely uncertain at the 0.70 threshold. BNBUSDT is especially confident, with only 6 no-threshold days out of 250. This may be acceptable, but high confidence should be monitored out of sample.

### Dominant Regimes

| Asset | Bullish dominant | Bearish dominant | Consolidation dominant |
| --- | ---: | ---: | ---: |
| BTCUSDT | 66 | 76 | 108 |
| ETHUSDT | 48 | 154 | 48 |
| SOLUSDT | 73 | 74 | 103 |
| BNBUSDT | 54 | 134 | 62 |

ETHUSDT and BNBUSDT spend most of the sample in bearish-dominant regimes. BTCUSDT and SOLUSDT show more balanced bearish/consolidation behavior.

## Forecast Diagnostics

| Asset | MAE | RMSE | Direction accuracy | Avg expected next return | Avg actual next return |
| --- | ---: | ---: | ---: | ---: | ---: |
| BTCUSDT | 0.01362 | 0.01819 | 52.21% | -0.000326 | -0.000343 |
| ETHUSDT | 0.02465 | 0.03414 | 51.81% | 0.001110 | 0.001114 |
| SOLUSDT | 0.02902 | 0.03773 | 54.62% | -0.000731 | -0.000789 |
| BNBUSDT | 0.01873 | 0.02715 | 57.03% | 0.001435 | 0.001434 |

Average predicted returns are well calibrated in mean, but directional accuracy is modest. The strategy's edge appears to come more from regime filtering and exposure timing than from precise next-day return forecasting.

## Liquidity Warnings

The report includes the required liquidity warnings:

- `liq_t uses historical OHLCV liquidity proxies, not Binance orderbook depth`
- `orderbook liquidity was dropped from HMM training because missing_fraction=99.61% exceeds max_missing_fraction=30.00%`

This is correct behavior. Binance order book depth remains suitable for smoke tests, live diagnostics, and real-time execution filters, but not for historical HMM training.

## Recommended Next Step

Run one small parameter refinement pass, focused on reducing churn without changing the strategy's original functionality.

Recommended first refinements:

1. Add a 2-day confirmation rule for exits, especially consolidation exits.
2. Test thresholds 0.70, 0.75, and 0.80.
3. Add a minimum holding period of 2 days for ETHUSDT only as a diagnostic variant, not as the default production rule yet.
4. Compare results on local metrics and LEAN execution, keeping the spot-only and 25% per-asset constraints unchanged.

Default recommendation: start with threshold sweep first, because it is the least invasive change.
