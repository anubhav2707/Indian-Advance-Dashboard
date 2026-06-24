# Daily Market Attention Research Plan

## Objective

Build a 1D dataframe-only research table for Indian companies with market cap above
Rs 10,000 Cr. The first implementation ranks names using three metric families:

1. Liquidity / market interest
2. Price confirmation
3. Price-volume confirmation

Delivery analysis is intentionally excluded for now because the current column set
does not include deliverable quantity or delivery percentage.

## Data Contract

Required daily columns:

- `DATE`
- `ISIN`
- `SC_NAME` or `symbol`
- `OPEN`, `HIGH`, `LOW`, `CLOSE`
- `VOLUME` or `TOTTRDQTY`
- `NET_TURNOV` or `TOTTRDVAL`
- `NO_TRADES` or `TOTALTRADES`
- `DMCAP` or `market_cap`

Optional grouping column:

- `industry` or sector column, when available

Default DB:

`/Users/anubhav/Desktop/Trading Strategy/Bot Working July/src/data/NIFTY_DAILY_DATA.db`

## Why These Metrics

### 1. Liquidity / Market Interest

We use traded value and quantity expansion because a stock can only matter for PMS
scale if the market is increasingly willing to transact meaningful value.

Core metrics:

- `turnover_1m_vs_6m`
- `turnover_3m_vs_6m`
- `volume_1m_vs_6m`
- `avg_trade_value_1m_vs_6m`

`NET_TURNOV` is more important than raw volume because it normalizes share count
and price differences across companies.

### 2. Price Confirmation

Rising turnover is not automatically bullish. We need to check whether the price
is confirming higher participation.

Core metrics:

- `return_1m`
- `return_3m`
- `return_6m`
- `relative_return_3m`

When sector/industry is available, relative return is measured against the sector
median. If it is unavailable, it is measured against the available universe median.

### 3. Price-Volume Confirmation

This checks whether activity is occurring on constructive price movement.

Core metrics:

- `corr_return_turnover_3m`
- `corr_return_volume_3m`
- `up_down_turnover_ratio_3m`

`up_down_turnover_ratio_3m` is often easier to interpret than raw correlation:
values above 1 mean turnover is higher on positive-return days than on negative
days.

## Output

The implementation should produce a ranked table with:

- identity fields
- market cap
- the raw metrics above
- percentile ranks for the three metric families
- one combined `attention_score`

No hard good/bad thresholds are locked yet. Thresholds should be inferred later
through backtesting and forward-return analysis.
