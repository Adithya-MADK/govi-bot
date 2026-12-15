# Govi Bot

A price assistant for Sri Lankan farmers, built in stages. *Govi* (ගොවි) means farmer in Sinhala.

The project is in **Phase 1: price forecasts**. Phase 0 collects, parses and stores price and weather data. Phase 1 forecasts HARTI wholesale prices 1 and 7 market days ahead, with calibrated 50/80/90% ranges. It does not yet give advice or chat.

## The problem

- **Low farm-gate prices.** A farmer is often paid far less for a crop than it later sells for in the city.
- **Middlemen.** Produce passes through collectors, economic-centre traders, wholesalers and retailers, each taking a margin. A farmer who does not know today's prices elsewhere is in a weak position to bargain.
- **Price swings.** Vegetable prices can move sharply within days as harvests, rain and transport change supply, so it is hard to decide what to plant, when to harvest and where to sell.

Useful price information exists, but much of it is published as PDFs, in separate places, mostly in English. Govi Bot aims to turn it into data first, then into plain advice in the farmer's own language.

## What Phase 0 does

### CBSL daily price reports

The Central Bank of Sri Lanka (CBSL) publishes a daily price report as a PDF. Govi Bot downloads each report, parses the tables and summary text, validates the result and stores it in Postgres.

The report format has changed over the years, so there are parsers for four layouts:

| Layout | Sample report in tests | Main features |
|---|---|---|
| `v1_2017_old` | 2017-05-08 | Tables only, "Previous 5 Days Average" column, no summary text |
| `v2_2017_summary` | 2017-11-30 | Summary page first, then tables |
| `v3_2019` | 2019-07-15 | "Previous Week / Today" columns, units in a sub-header line |
| `v4_grid` | 2023-06-12 to 2026-10-01 | Five price columns, with different markets for rice and fish |

- The layout is detected from the PDF's text, not from its date.
- Numbers are assigned to columns by their position on the page, so a missing price does not shift the others.
- A report that fails validation (too few rows, a missing market, a price out of range, a duplicate) is marked `parse_failed` and its prices are not stored.
- Markets covered: Pettah, Dambulla, Narahenpita, Marandagahamula (rice), Peliyagoda and Negombo (fish).
- Spot-checks of raw PDF lines against parsed values are in [docs/sample_comparison/](docs/sample_comparison/).

### Dambulla daily snapshots

Records the minimum and maximum price per product from the Dambulla Dedicated Economic Centre (DEC). Product names are matched to the same commodity list as the CBSL data. Each run fetches every published market day from the last 10 days that is not stored yet, under its market date, so non-trading days and missed runs lose nothing. Gaps older than 10 days are not filled.

### Weather

Stores daily rainfall and temperature (maximum, minimum, mean) from Open-Meteo for ten growing areas: Nuwara Eliya, Welimada, Bandarawela, Thambuttegama, Anuradhapura, Galewela, Puttalam, Embilipitiya, Mahiyanganaya and Hanguranketha. It covers history and a 7-day forecast. The list is in [config/locations.yaml](config/locations.yaml).

### HARTI bulletins

HARTI (Hector Kobbekaduwa Agrarian Research and Training Institute) publishes a weekly bulletin with min-max prices for many more crops and markets than CBSL. Govi Bot downloads the English bulletins from 2015 and reads three tables: wholesale vegetables by market, retail vegetables by market, and farmgate prices by producing area.

- Weeks with a table that has no readable title or column headings (seen in 2016 retail pages) are stored without that table.
- Rice, fruit, fish and meat tables are not read yet.

The daily bulletins give wholesale vegetable prices per market (6 markets in 2015, 10 by 2024). Govi Bot reads that table only, using the date printed above each market's column. Where the sheet splits a crop (for example N'Eliya and Kandy cabbage), the split is kept in `range_prices.variety`.

Notes are in [docs/harti_investigation.md](docs/harti_investigation.md).

## Data model

Postgres, defined in [src/govi/models.py](src/govi/models.py) and migrated with Alembic.

```mermaid
erDiagram
    commodities ||--o{ commodity_aliases : "known as"
    markets ||--o{ market_aliases : "known as"
    commodities ||--o{ prices : ""
    markets ||--o{ prices : ""
    source_documents |o--o{ prices : "parsed from"
    source_documents ||--o| report_summaries : "summary of"
    commodities |o--o{ dambulla_snapshots : "matched to"
    commodities ||--o{ range_prices : ""
    markets ||--o{ range_prices : ""
    source_documents ||--o{ range_prices : "parsed from"
```

| Table | One row per | Main columns |
|---|---|---|
| `commodities` | commodity | `canonical_name`, `category`, `default_unit` |
| `commodity_aliases` | spelling of a commodity | `alias`, `commodity_id` |
| `markets` | market | `name`, `kind`, `district`, `latitude`, `longitude` |
| `market_aliases` | spelling of a market | `alias`, `market_id` |
| `source_documents` | CBSL date or HARTI week attempted | `url`, `sha256`, `layout_version`, `status`, `error` |
| `prices` | date, commodity, market, price type, source | `price`, `unit`, `price_type` (wholesale or retail) |
| `range_prices` | period, commodity, variety, market, price type, source | `min_price`, `max_price`, `price_type` (wholesale, retail or farmgate) |
| `report_summaries` | parsed report with summary text | `report_date`, `text` |
| `unmapped_names` | name that matched no alias | `kind`, `raw_name`, `occurrences` |
| `weather_daily` | location and date | `rain_mm`, `temp_max_c`, `temp_min_c`, `temp_mean_c`, `is_forecast` |
| `dambulla_snapshots` | date and DEC product | `min_price`, `max_price`, `unit`, `commodity_id`, `raw` |

- Prices are in Sri Lankan rupees per `unit` (kg, litre, nut or each).
- `prices` currently holds CBSL data only. Dambulla snapshots and HARTI prices (`range_prices`) are min-max ranges, so they have their own tables.
- `source_documents.status` is `ok`, `not_found`, `parse_failed` or `fetch_error`.
- The commodity and market lists are in [config/](config/). Aliases are where Sinhala and Tamil names can be added later.

## How to run it

### Requirements

- Python 3.12 or later
- [uv](https://docs.astral.sh/uv/)
- Docker, for Postgres 16

### Setup

Run these from the project root:

```sh
uv sync
cp .env.example .env          # skip if you already have a .env
docker compose up -d          # Postgres on localhost:5433
uv run alembic upgrade head   # create the tables
uv run govi seed              # load commodities and markets
```

`.env` sets `DATABASE_URL` and the `USER_AGENT` sent with every request.

### Collect data

```sh
# CBSL history. Resumable; a full run from 2017 takes an hour or more.
uv run govi backfill-cbsl --from 2017-01-01

# HARTI weekly bulletins from 2015. About 500 large PDFs; takes a few hours.
uv run govi backfill-harti

# HARTI daily per-market prices. About 3,100 PDFs; takes several hours.
uv run govi backfill-harti-daily

# Weather history
uv run govi backfill-weather --from 2017-01-01

# Daily job: today's CBSL report, Dambulla snapshot, weather and forecast
uv run govi update-daily
```

There is no built-in scheduler. Use cron or Windows Task Scheduler to run `update-daily`.

### Check the data

```sh
uv run govi data-report        # coverage, missing days, parse failures, unmapped names
uv run govi remap-dambulla     # after adding aliases to config/commodities.yaml
uv run govi compare tests/fixtures/cbsl/2026-10-01.pdf 2026-10-01
```

Run `uv run govi --help` for all commands.

### Known limitations

- Run `update-daily` after CBSL has published the day's report. If it runs earlier, the date is recorded as `not_found`, and `backfill-cbsl` will skip it from then on.
- `backfill-cbsl` also skips `parse_failed` dates, so fixing a parser does not reprocess them automatically.
- `update-daily` does not collect HARTI bulletins. Run the HARTI backfill commands to pick up new ones.
- The backfill stops after five fetch errors in a row, in case the site is blocking requests. Run it again later to resume.

### Development

```sh
uv run pytest
uv run ruff check
```

## Phase 1: price forecasts

For each crop and market in HARTI's daily bulletin, Govi Bot forecasts the wholesale mid price ((min + max) / 2) for the next 1 and 7 market days. Each forecast has three ranges: 50% ("likely"), 80% and 90%. A 90% range should contain the actual price 90% of the time.

```sh
uv run govi train                                            # fit on all prices, save to models/
uv run govi predict --crop Carrot --market Dambulla          # today's forecast, saved to the database
uv run govi predict --date 2026-12-12 --crop potato --market Pettah --variety "N'Eliya"
```

```text
Potato (Local) (N'Eliya) at Peliyagoda: last price Rs 455 on 2026-12-11
  Sun 2026-12-13 (+1 market day): Rs 455  50%: 438-473  80%: 419-495  90%: 406-515  [stable / low model confidence; point: last price, range: history spread]
  Sat 2026-12-19 (+7 market days): Rs 448  50%: 442-485  80%: 425-526  90%: 407-553  [model; point: model, range: model]
```

### How it works

- **Data.** HARTI daily wholesale prices, 2015 to December 2026. The forecasts cover 227 crop × market series (30 crops, 10 markets) that have enough history. Pettah is merged into Peliyagoda, where Colombo's market moved. See [docs/data_review.md](docs/data_review.md).
- **Publication lag.** A bulletin for day D is assumed to be available on D + 1. So a forecast issued on day T only uses prices up to T − 1, and every score below includes that delay.
- **Model.** One LightGBM model for all crops and markets. It predicts the log change from the last known price, so a Rs 60 radish and a Rs 1,500 bean are on the same scale. Its inputs are:
  - the series' own recent price moves;
  - the same crop's prices in other markets;
  - the day of week and season, plus Sri Lankan holidays (Avurudu, Christmas, Poya days);
  - lagged rainfall in 10 growing areas.
- **Ranges.** Split conformal prediction on the model's own track record. Each week, the ranges are set from the percentiles of the model's recent errors on forecasts whose actual prices are already published. This is done separately per crop × horizon × volatility level (Mondrian conformal), so volatile crops get wide ranges and calm ones narrow ranges. Adaptive conformal inference then nudges the level each week if recent ranges missed too often or too rarely.
- **Per-crop choice.** For crops where the model showed no reliable gain over "tomorrow = today" in 2022-24, the bot gives the last price with a range from the series' historical price changes. It marks these forecasts **stable / low model confidence**.
- **Evaluation.** Walk-forward backtest with quarterly refits, scored only on forecasts the model was not trained on:
  - all settings were chosen on 2022-24;
  - 2025-01-01 to 2026-12-11 was scored once, at the end;
  - predictions are stored in the `predictions` table (run `backtest_test_lag1`).

### Results on the 2025-26 test period

262,045 forecasts. "Avg miss" is the mean absolute percentage error. Width is the average 90% range width as a % of the price (so "±21%" means a range about 42% wide).

| | 1 day: avg miss | 1 day: up/down right | 1 day: 90% coverage | 1 day: 90% width | 7 days: avg miss | 7 days: up/down right | 7 days: 90% coverage | 7 days: 90% width |
|---|---|---|---|---|---|---|---|---|
| **Govi Bot (per-crop choice)** | **9.56%** | 68.1% | 90.7% | ±22% | **17.08%** | 68.4% | 90.3% | ±39% |
| Model everywhere | 9.47% | 68.0% | 90.3% | ±21% | 16.90% | 68.4% | 90.0% | ±38% |
| Last price (naive) | 10.32% | – | 91.5% | ±26% | 19.45% | – | 90.8% | ±47% |
| Last price + history-spread range | 10.32% | – | 90.8% | ±24% | 19.45% | – | 90.7% | ±45% |
| 7-day average | 13.60% | 55.4% | 90.9% | ±32% | 21.40% | 53.9% | 90.3% | ±50% |
| Same weekday last week | 17.79% | 54.5% | 90.8% | ±43% | 24.91% | 53.0% | 90.4% | ±60% |

- **Coverage holds per crop, not only on average.** The model's 90% range covered 88.6-93.5% for every crop at 1 day, and 86.4-92.6% at 7 days. The lowest was Big Onion (Local) at 7 days. Its 50% and 80% ranges covered 50.2% and 80.3% overall at 1 day, and 49.9% and 79.8% at 7 days.
- **The per-crop choice cost a little on the test period.** Average miss is 0.09 points worse at 1 day and 0.18 points worse at 7 days than using the model everywhere. Most crops that showed no gain on 2022-24 had a small gain in 2025-26. The fallback ranges were also wider than needed: 92.7% coverage at 1 day and 93.9% at 7 days for the "stable" forecasts. The choice was made on dev, so this is the honest price of not tuning on the test period.
- **Leakage checks** (`govi leakage-check`):
  - With the training labels shuffled, the model loses its edge: 10.36% avg miss vs naive 10.32% at 1 day, up/down right 49.9% (a coin flip), and no crop shows a gain.
  - Rebuilding the features from data with everything after the cutoff deleted gives identical values on 8 dates from 2016 to 2026.

**Which crops are predictable** (skill = 1 − model error / naive error, with a 95% block-bootstrap confidence interval; [reports/backtest_test_lag1_skill.csv](reports/backtest_test_lag1_skill.csv)):

| Horizon | Clear gain (CI ≥ 5%) | Small gain | No reliable gain over naive |
|---|---|---|---|
| 1 day | 14 crops; best: Leeks +17%, Carrot +14%, Beans +12% | 11 | 8: Manioc, Potato (Local, N'Eliya), Potato (Local, Welimada), Potato (Imported), Big Onion (Local), Ash Plantain, Drumstick, Banana (Sour) |
| 7 days | 19 crops; best: Lime +23%, Bitter Gourd +22%, Knolkhol +22% | 7 | 7: Big Onion (Local), Big Onion (Imported), Pumpkin, Tomato, Cabbage (N'Eliya), Banana (Sour), Papaw |

The stable, storable crops (potatoes, onions, manioc) barely move from day to day, so the last price is hard to beat. Tomato moves a lot but unpredictably: even the model misses by 32% on average at 7 days.

**Dev and test verdicts disagree for 15 of 66 crop × horizon pairs** ([reports/verdicts_dev_vs_test_lag1.csv](reports/verdicts_dev_vs_test_lag1.csv)). Most of these are crops whose confidence interval sits close to zero in both periods:

| Horizon | Gain on 2022-24, none on 2025-26 (bot uses the model) | None on 2022-24, gain on 2025-26 (bot uses the last price) |
|---|---|---|
| 1 day | Ash Plantain, Drumstick, Potato (Imported) | Big Onion (Imported), Cabbage (Kandy), Cabbage (N'Eliya), Lime, Papaw, Sweet Potato |
| 7 days | Big Onion (Local), Cabbage (N'Eliya), Pumpkin, Tomato | Lime, Manioc |

From 2022-24, the bot uses the last price for 11 crops at 1 day and 5 at 7 days ([reports/policy_lag1.csv](reports/policy_lag1.csv)). Papaw uses the history-spread range at both horizons. On dev, there was no crop where the model's point was better but its range was worse.

**What each input adds** (increase in avg miss when the group is removed, test period):

| Removed | 1 day | 7 days |
|---|---|---|
| Other markets' prices | +0.68 | +0.59 |
| Weather (rainfall) | +0.02, nothing | +0.59 |
| Own price history | +0.17 | +0.16 |
| Calendar and holidays | +0.03 | +0.16 |

Prices in other markets are the most useful input. Weather adds nothing to 1-day forecasts but helps at 7 days. Some of that may be rainfall acting as a sign of the season and year rather than a direct supply effect.

### Commands

| Command | What it does |
|---|---|
| `govi data-review` | Data review report and charts (docs/data_review.md) |
| `govi backtest [--dev] [--ablation]` | Walk-forward backtest; writes reports/backtest_*.csv |
| `govi tune` | Compare model sizes and range schemes on 2022-24 only |
| `govi leakage-check` | Scrambled-label and deleted-future-data checks |
| `govi policy` | Choose model or last price per crop from dev; score the choice on test |
| `govi store-backtest` | Save backtest predictions to the `predictions` table |
| `govi train [--until DATE]` | Fit the final model and its track record; save to models/ |
| `govi predict --crop C --market M [--date D]` | Forecast for the next 1 and 7 market days; saved as `live` |

### Limitations

- **Retraining.** The ranges are calibrated on the track record saved at training time. Retrain weekly so they stay current. `predict` warns when the model is more than two weeks old.
- **Future market days.** Market days after the newest data are projected from the weekdays the market usually trades.
- **Historical dates.** A forecast for a past date uses the current model. For an honest check of a past date, train with `--until`.

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Data foundation: CBSL, Dambulla, weather, HARTI investigation | Done |
| 1 | **Price prediction**: 1- and 7-day forecasts with calibrated ranges, honest backtest | **Current** |
| Then | **Best-market advice**: where to sell, using prices and market locations | Planned |
| Later | **Sinhala and Tamil bot** that farmers can ask in their own language | Planned |

HARTI's daily bulletins give these phases day-by-day prices for more markets.

## Data sources and credits

| Source | What we use | Status |
|---|---|---|
| [Central Bank of Sri Lanka (CBSL)](https://www.cbsl.gov.lk/) | Daily price reports (PDF, English) | Collected |
| [Dambulla Dedicated Economic Centre](https://dambulladec.com/) | Daily min/max prices from its public API | Collected |
| [Open-Meteo](https://open-meteo.com/) | Historical and forecast weather. [Weather data by Open-Meteo.com](https://open-meteo.com/), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Collected |
| [HARTI](https://www.harti.gov.lk/) | Weekly and Daily Food Commodities Bulletins (PDF, English) | Collected |

HARTI price data comes from the Weekly and Daily Food Commodities Bulletins of the Hector Kobbekaduwa Agrarian Research and Training Institute, Sri Lanka. Credit HARTI wherever these prices are shown.

The price data belongs to its publishers. Check each source's terms before redistributing data or using it commercially; Open-Meteo's free API is for non-commercial use.

The program identifies itself with an honest User-Agent and waits at least one second between requests. Please keep it that way. Govi Bot is not affiliated with or endorsed by any of these organisations.
