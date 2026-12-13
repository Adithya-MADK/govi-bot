# Govi Bot

A price assistant for Sri Lankan farmers, built in stages. *Govi* (ගොවි) means farmer in Sinhala.

The project is in **Phase 0: the data foundation**. It collects, parses and stores price and weather data. It does not yet predict prices, give advice or chat.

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

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Data foundation: CBSL, Dambulla, weather, HARTI investigation | **Current** |
| Next | **Price prediction** from price history, weather and the reasons given in report summaries | Planned |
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
