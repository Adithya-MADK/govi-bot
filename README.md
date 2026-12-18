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

# Daily job: today's CBSL report, Dambulla snapshot, weather and forecast, new HARTI daily bulletins
uv run govi update-daily
```

There is no built-in scheduler. Use cron or Windows Task Scheduler to run `update-daily` every day, and `backfill-harti-daily` plus `train` once a week (see [Weekly retraining](#weekly-retraining)).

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
- `update-daily` fetches HARTI daily bulletins dated in the last 14 days that are not stored yet, so forecasts start from the newest published price. Older gaps and HARTI weekly bulletins are left to the backfill commands. The weekly retraining job runs `backfill-harti-daily`, which retries them.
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
uv run govi predict --crop potato --market Pettah --variety "N'Eliya"
```

Real output on 2026-12-15, with prices up to 2026-12-14:

```text
Carrot at Dambulla: last price Rs 605 on 2026-12-13
  Wed 2026-12-16 (+1 market day): Rs 627  50%: 605-673  80%: 572-720  90%: 550-752  [model; point: model, range: model]
  Tue 2026-12-22 (+7 market days): Rs 654  50%: 608-750  80%: 556-851  90%: 510-901  [model; point: model, range: model]

Potato (Local) (N'Eliya) at Peliyagoda: last price Rs 420 on 2026-12-14
  Wed 2026-12-16 (+1 market day): Rs 420  50%: 412-434  80%: 398-450  90%: 388-464  [stable / low model confidence; point: last price, range: last price's recent errors]
  Tue 2026-12-22 (+7 market days): Rs 423  50%: 417-460  80%: 398-503  90%: 380-528  [model; point: model, range: model]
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
- **Per-crop choice.** For crops where the model showed no reliable gain over "tomorrow = today" in 2022-24, the bot gives the last price. It marks these forecasts **stable / low model confidence**. Their ranges go through the same weekly conformal step as the model's, applied to the last price's own recent errors, so they are calibrated too.
- **Evaluation.** Walk-forward backtest with quarterly refits, scored only on forecasts the model was not trained on:
  - all settings were chosen on 2022-24;
  - 2025-01-01 to 2026-12-11 was scored once, at the end;
  - predictions are stored in the `predictions` table (run `backtest_test_lag1`).

### Results on the 2025-26 test period

262,045 forecasts. "Avg miss" is the mean absolute percentage error. Width is the average 90% range width as a % of the price (so "±21%" means a range about 42% wide).

| | 1 day: avg miss | 1 day: up/down right | 1 day: 90% coverage | 1 day: 90% width | 7 days: avg miss | 7 days: up/down right | 7 days: 90% coverage | 7 days: 90% width |
|---|---|---|---|---|---|---|---|---|
| **Govi Bot (per-crop choice)** | **9.56%** | 68.1% | 90.3% | ±22% | **17.08%** | 68.4% | 89.9% | ±39% |
| Model everywhere | 9.47% | 68.0% | 90.3% | ±21% | 16.90% | 68.4% | 90.0% | ±38% |
| Last price (naive) | 10.32% | – | 91.5% | ±26% | 19.45% | – | 90.8% | ±47% |
| Last price + history-spread range | 10.32% | – | 90.8% | ±24% | 19.45% | – | 90.7% | ±45% |
| Last price + calibrated range | 10.32% | – | 90.3% | ±25% | 19.45% | – | 90.0% | ±46% |
| 7-day average | 13.60% | 55.4% | 90.9% | ±32% | 21.40% | 53.9% | 90.3% | ±50% |
| Same weekday last week | 17.79% | 54.5% | 90.8% | ±43% | 24.91% | 53.0% | 90.4% | ±60% |

- **Coverage holds per crop, not only on average.** The bot's 90% range covered 88.6-92.8% for every crop at 1 day, and 86.4-93.2% at 7 days. The lowest was Big Onion (Local) at 7 days, and the highest Banana (Sour). Its 50% and 80% ranges covered 50.1% and 80.3% overall at 1 day, and 49.8% and 79.7% at 7 days.
- **The per-crop choice cost a little on the test period.** Average miss is 0.09 points worse at 1 day and 0.18 points worse at 7 days than using the model everywhere. Most crops that showed no gain on 2022-24 had a small gain in 2025-26. The choice was made on dev, so this is the honest price of not tuning on the test period.
- **Calibrating the fallback ranges.** For the "stable" forecasts, history-spread ranges covered 92.7% (1 day) and 93.9% (7 days), wider than needed. With the conformal step they cover 90.9% at both horizons and are about 2 points narrower. The cost: their 7-day interval score is worse (87.3 vs 83.2), because the extra misses tend to be large ones.

![Forecasts vs actual prices for Carrot at Dambulla, June to December 2026](docs/img/forecast_fan_carrot.png)

The chart shows the last six months of the test period for Carrot at Dambulla. Most of this stretch was calm, so the actual price fell inside the 90% range more often than 90%. Over the whole 2025-26 test period, this series covered 90.0% at 1 day and 91.0% at 7 days.

![Coverage and 90% range width per crop](docs/img/coverage_width_by_crop.png)

Every crop sits close to the 90% target (left), while range widths differ by a factor of seven: ±9% for Potato (Local, N'Eliya) tomorrow, ±69% for Tomato in a week (right). Hollow markers are crops where the bot gives the last price with its calibrated range.
- **Leakage checks** (`govi leakage-check`):
  - With the training labels shuffled, the model loses its edge: 10.36% avg miss vs naive 10.32% at 1 day, up/down right 49.9% (a coin flip), and no crop shows a gain.
  - Rebuilding the features from data with everything after the cutoff deleted gives identical values on 8 dates from 2016 to 2026.

**Which crops are predictable** (skill = 1 − model error / naive error, with a 95% block-bootstrap confidence interval; [reports/backtest_test_lag1_skill.csv](reports/backtest_test_lag1_skill.csv)):

| Horizon | Clear gain (CI ≥ 5%) | Small gain | No reliable gain over naive |
|---|---|---|---|
| 1 day | 14 crops; best: Leeks +17%, Carrot +14%, Beans +12% | 11 | 8: Manioc, Potato (Local, N'Eliya), Potato (Local, Welimada), Potato (Imported), Big Onion (Local), Ash Plantain, Drumstick, Banana (Sour) |
| 7 days | 19 crops; best: Lime +23%, Bitter Gourd +22%, Knolkhol +22% | 7 | 7: Big Onion (Local), Big Onion (Imported), Pumpkin, Tomato, Cabbage (N'Eliya), Banana (Sour), Papaw |

![Model gain over the last price per crop, with 95% intervals](docs/img/skill_by_crop.png)

The stable, storable crops (potatoes, onions, manioc) barely move from day to day, so the last price is hard to beat. Tomato moves a lot but unpredictably: even the model misses by 32% on average at 7 days.

**Dev and test verdicts disagree for 15 of 66 crop × horizon pairs** ([reports/verdicts_dev_vs_test_lag1.csv](reports/verdicts_dev_vs_test_lag1.csv)). Most of these are crops whose confidence interval sits close to zero in both periods:

| Horizon | Gain on 2022-24, none on 2025-26 (bot uses the model) | None on 2022-24, gain on 2025-26 (bot uses the last price) |
|---|---|---|
| 1 day | Ash Plantain, Drumstick, Potato (Imported) | Big Onion (Imported), Cabbage (Kandy), Cabbage (N'Eliya), Lime, Papaw, Sweet Potato |
| 7 days | Big Onion (Local), Cabbage (N'Eliya), Pumpkin, Tomato | Lime, Manioc |

From 2022-24, the bot uses the last price for 11 crops at 1 day and 5 at 7 days ([reports/policy_lag1.csv](reports/policy_lag1.csv)). Papaw gets the last price with its calibrated range at both horizons. On dev, there was no crop where the model's point was better but its range was worse.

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
| `govi charts` | README charts from the test backtest (docs/img) |
| `govi store-backtest` | Save backtest predictions to the `predictions` table |
| `govi train [--until DATE]` | Fit the final model and its track record; save to models/ |
| `govi predict --crop C --market M [--date D]` | Forecast for the next 1 and 7 market days; saved as `live` |

### Weekly retraining

The model and its ranges should be retrained every week. The daily job already fetches new HARTI bulletins, so `predict` always starts from the newest published price. The weekly job retries any older bulletins that failed, then trains. Training takes about 10 minutes and writes `models/<date>-lag1/`, which `predict` uses from then on. On Windows, in Task Scheduler:

1. **Action → Create Task…** (not "Create Basic Task").
2. **General:** Name `govi train-weekly`. Select "Run only when user is logged on", the same as the daily task.
3. **Triggers → New:** Weekly, start on a Sunday at 20:00:00, recur every 1 week on **Sunday**. Make sure Enabled is ticked.
4. **Actions → New:** Start a program.
   - Program/script: `cmd.exe`
   - Add arguments (one line):
     ```text
     /c (C:\Users\<you>\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe compose up -d && ping -n 31 127.0.0.1 >nul && set "PYTHONIOENCODING=utf-8" && (C:\Users\<you>\AppData\Local\Programs\Python\Python313\Scripts\uv.exe run govi backfill-harti-daily --from 2015-01-01 & C:\Users\<you>\AppData\Local\Programs\Python\Python313\Scripts\uv.exe run govi train)) >> C:\Users\<you>\govi-train.log 2>&1
     ```
   - Start in: the project folder, for example `d:\Project\govi-bot`.
5. **Conditions:** untick "Start the task only if the computer is on AC power". Tick "Wake the computer to run this task".
6. **Settings:**
   - tick "Run task as soon as possible after a scheduled start is missed";
   - set "Stop the task if it runs longer than" to **3 hours** (the daily task's 1 hour is too short if many bulletins are new);
   - for "If the task is already running", choose "Do not start a new instance".
7. **OK**. Then right-click the task → **Run** once, and check `govi-train.log` ends with `saved models\<date>-lag1`.

`backfill-harti-daily` only downloads bulletins that are not yet stored. The single `&` means training still runs on the data already stored if the HARTI site is down. The same task from PowerShell:

```powershell
$uv = (Get-Command uv).Source
$docker = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe"
$cmd = "/c ($docker compose up -d && ping -n 31 127.0.0.1 >nul && set `"PYTHONIOENCODING=utf-8`" && ($uv run govi backfill-harti-daily --from 2015-01-01 & $uv run govi train)) >> $env:USERPROFILE\govi-train.log 2>&1"
$action = New-ScheduledTaskAction -Execute cmd.exe -Argument $cmd -WorkingDirectory "d:\Project\govi-bot"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 8pm
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "govi train-weekly" -Action $action -Trigger $trigger -Settings $settings
```

### Limitations

- **Retraining.** The ranges are calibrated on the track record saved at training time. Retrain weekly so they stay current. `predict` warns when the model is more than two weeks old.
- **Future market days.** Market days after the newest data are projected from the weekdays the market usually trades.
- **Historical dates.** A forecast for a past date uses the current model. For an honest check of a past date, train with `--until`.

## Phase 3: Telegram bot (first version)

Farmers type a crop name in Sinhala, Tamil, English or Sinhala in English letters ("carrot mila keeyada"), pick a market, and get the latest HARTI wholesale price, the next market day and 7 market days ahead, in their language.

```sh
# .env: TELEGRAM_BOT_TOKEN=<token from @BotFather>
docker compose up -d
uv run govi bot      # long polling; runs while this window is open
```

- Needs a trained model (`govi train`). At startup it computes all forecasts (about a minute), then refreshes them in the background after midnight and when `update-daily` adds prices.
- All bot text is in [config/bot_text.yaml](config/bot_text.yaml); the words farmers can type are in [config/crop_aliases.yaml](config/crop_aliases.yaml). **The Tamil needs review by a native speaker.** Restart the bot after editing.
- Market buttons only show crop and market pairs with a price in the last 14 days, starting with Dambulla, Peliyagoda (Colombo), Meegoda, Keppetipola and Nuwara Eliya.
- Of the bananas, only sour banana (ambul) is forecast. HARTI's daily bulletin also has Kolikuttu and Seeni per kg (Peliyagoda and Kandy), and Anamalu per fruit; the weekly bulletin adds Ambun per fruit. These are not parsed yet.
- "Up" or "down" means the forecast is at least 3% from the latest price. Crops where the model is no better than the last price are described as expected to stay close to it.
- `data/bot/usage.jsonl` records each question (time, crop, type, market, language, outcome) without names, user ids or typed text. `data/bot/users.json` keeps each user's language under a salted hash.

The bot runs 24/7 on an Azure VM; see [DEPLOYMENT.md](DEPLOYMENT.md).

## Roadmap

| Phase | Goal | Status |
|---|---|---|
| 0 | Data foundation: CBSL, Dambulla, weather, HARTI investigation | Done |
| 1 | **Price prediction**: 1- and 7-day forecasts with calibrated ranges, honest backtest | **Current** |
| Then | **Best-market advice**: where to sell, using prices and market locations | Planned |
| 3 | **Sinhala and Tamil bot** that farmers can ask in their own language | First version |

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
