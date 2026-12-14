# Step 1 - Data review (HARTI daily wholesale prices)

Generated 2026-12-14 by `govi data-review`. Main dataset: the per-market wholesale vegetable table of HARTI's Daily Food Commodities Bulletin, stored in `range_prices` (`source = 'harti_daily'`). Each row is a min-max range in Rs/kg; we forecast the **mid price** `(min + max) / 2`.

## 1. What is in the panel

- 571,158 rows from 2015-06-21 to 2026-12-11, 11 market names, 31 crops, 375 crop/variety/market series.
- Dropped 223 rows (0.04%) whose max is more than 3x the min. These are typos such as 60-6060 or 45-450 (a digit added). The rule looks at the row alone, so it can also be applied on the day a prediction is made.
- **Pettah -> Peliyagoda merged.** The Colombo column was renamed when the wholesale market moved: the two names never appear on the same date (they alternate through 2021), and both sit a median 10.5% above Dambulla for the same crop and day. They are one series, kept under the current name, Peliyagoda.
- **Brinjal / Bitter Gourd 'Other' merged with the unlabelled row.** The 2022-23 Min/Max layout dropped the word 'Other'; the two labels never share a date and market. 'Village' rows stop in 2022 and stay a separate (too short) series.
- After cleaning: 570,933 rows, 323 series, 10 markets.

Other sources and why they are not modelled in Phase 1:

| Source | Coverage | Phase 1 use |
|---|---|---|
| HARTI weekly bulletins (wholesale, retail, farmgate, ~30 locations) | 2015-06 to 2026-11, weekly | Not a feature: one row per week, published after the week ends, so it adds little at a 1-7 market-day horizon and is easy to leak. Kept for later phases (farmgate margins). |
| Dambulla DEC snapshots | 8 days (Dec 2026) | Too short. Useful later as a live cross-check. |
| CBSL daily reports | 2 reports parsed | Too short. |
| Open-Meteo weather (10 growing areas) | 10 of 10 areas have full history since 2015 | Rainfall features, observed values only (never forecasts). |

| location | first | last | days |
|---|---|---|---|
| Anuradhapura | 2015-01-01 | 2026-12-14 | 4366 |
| Bandarawela | 2015-01-01 | 2026-12-14 | 4366 |
| Embilipitiya | 2015-01-01 | 2026-12-14 | 4366 |
| Galewela | 2015-01-01 | 2026-12-14 | 4366 |
| Hanguranketha | 2015-01-01 | 2026-12-14 | 4366 |
| Mahiyanganaya | 2015-01-01 | 2026-12-14 | 4366 |
| Nuwara Eliya | 2015-01-01 | 2026-12-14 | 4366 |
| Puttalam | 2015-01-01 | 2026-12-14 | 4366 |
| Thambuttegama | 2015-01-01 | 2026-12-14 | 4366 |
| Welimada | 2015-01-01 | 2026-12-14 | 4366 |

## 2. Coverage per market and year

![Market days per year](img/coverage_market_year.png)

| market | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Bandarawela | 0 | 0 | 0 | 0 | 0 | 0 | 18 | 276 | 40 | 186 | 281 | 272 |
| Dambulla | 123 | 240 | 218 | 230 | 234 | 184 | 204 | 325 | 339 | 342 | 336 | 324 |
| Kandy | 124 | 240 | 217 | 229 | 231 | 182 | 212 | 323 | 339 | 346 | 334 | 324 |
| Keppetipola | 0 | 0 | 133 | 129 | 211 | 119 | 206 | 316 | 325 | 325 | 284 | 277 |
| Meegoda | 118 | 228 | 208 | 222 | 219 | 167 | 195 | 298 | 315 | 322 | 309 | 303 |
| Norochchole | 124 | 240 | 219 | 212 | 229 | 99 | 152 | 316 | 324 | 312 | 295 | 248 |
| Nuwara Eliya | 0 | 0 | 190 | 231 | 232 | 185 | 211 | 325 | 335 | 332 | 313 | 312 |
| Peliyagoda | 124 | 240 | 217 | 230 | 233 | 149 | 212 | 326 | 339 | 345 | 337 | 324 |
| Thambuththegama | 123 | 113 | 212 | 217 | 222 | 185 | 208 | 321 | 332 | 343 | 329 | 316 |
| Veyangoda | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 276 | 324 | 256 | 315 | 279 |

- Coverage is thinner before 2022 (about 220-290 bulletin days a year) than after (about 345). 2020 is low because of COVID-19 lockdowns.
- Peliyagoda (Colombo) runs from 2015 with Pettah merged in; Keppetipola and Nuwara Eliya start in 2017, Bandarawela in late 2021, Veyangoda in 2022. Kandy and Norochchole are in the data too.

## 3. Gaps and how missing market days are handled

Gap between consecutive observations of the same series:

| days_between_observations | share_pct |
|---|---|
| 1 | 84.0 |
| 2 | 4.5 |
| 3 | 8.2 |
| 4 | 1.8 |
| 5 | 0.8 |
| 6 | 0.2 |
| 7 | 0.1 |
| >7 | 0.4 |

3 stretches of 10+ days with no bulletin from any market:

| last_before | next_after | days_without_data |
|---|---|---|
| 2017-01-31 | 2017-02-28 | 27 |
| 2020-03-13 | 2020-06-14 | 92 |
| 2021-05-21 | 2021-06-08 | 17 |

**Policy (decided here, used by every model and baseline):**

1. Each market has its own **trading-day calendar**: the dates on which it reported any crop.
   "1 market day ahead" means that market's next trading day; "7 market days ahead" the 7th.
2. A missing price is **never filled in as a target**. If the crop has no price on the target
   day, that forecast is not scored (it cannot be checked), and not used for training.
3. If the calendar jumps across an outage (more than 5 calendar days for h=1, more than 14 for
   h=7), the row is dropped: it is not really a 1-day or 7-day forecast.
4. Features use the **last known price and its age in days**, and rolling windows in calendar
   days, so a missing day only makes the information a bit older; nothing is interpolated.

## 4. Price behaviour

### Volatility

![Volatility per crop](img/volatility.png)

The average day-to-day move ranges from 3% (Potato (Local)) to 11% (Green Chilli). That is large: a naive 'same as yesterday' forecast is already off by that much on an average day, so this is the bar every model must beat. Some crops are sticky: Manioc, Ash Plantain, Sweet Potato and the potatoes keep the same quoted price on most days (see `unchanged_days_pct` below), so their few moves are hard to time.

Autocorrelation of daily changes (median over crops): **-0.20**. A negative value means a jump tends to be partly reversed the next day (noise in the quoted range plus real mean reversion), which a model can use and a naive forecast cannot.

### Seasonality

![Seasonality heatmap](img/seasonality.png)

Peak-to-trough seasonal swing (median year, % of the yearly average): Drumstick 308%, Lime 240%, Beetroot 172%, Knolkhol 121%, Green Chilli 110%, Tomato 108%; smallest: Sweet Potato 37%, Potato (Imported) 32%, Manioc 15%.
Seasonal swings are large (often 50-150% between the cheapest and dearest month) but slow: over 1-7 market days they move the price by a few percent at most. They matter most as the level a price tends to return to after a shock. Month, day-of-year and the distance from the 365-day average are features.

### Day of week

| weekday | median | mean | count | share_of_days |
|---|---|---|---|---|
| Mon | 0.00 | 1.44 | 90590 | 15.76 |
| Tue | 0.00 | 0.59 | 96422 | 15.85 |
| Wed | 0.00 | -0.08 | 95070 | 15.82 |
| Thu | 0.00 | -0.44 | 95881 | 15.76 |
| Fri | 0.00 | -0.40 | 87302 | 15.21 |
| Sat | 0.00 | 0.30 | 48976 | 6.96 |
| Sun | 0.00 | 0.83 | 56037 | 14.64 |

`median`/`mean` = % difference from the surrounding 7-observation median. The median is 0 everywhere because most prices repeat from day to day. On average Monday prices sit about 1.4% above the surrounding days and Thursday/Friday slightly below; Saturday bulletins are rare. The effect is small next to daily volatility, but day of week is a cheap feature.

### Does Dambulla lead Colombo?

| commodity | variety | days | same_day | Dambulla_leads | Peliyagoda_leads |
|---|---|---|---|---|---|
| Ash Plantain |  | 3035 | 0.026 | 0.015 | 0.008 |
| Beans |  | 3030 | 0.373 | 0.103 | 0.120 |
| Beetroot |  | 2988 | 0.150 | 0.153 | 0.023 |
| Beetroot | N'Eliya | 2191 | 0.210 | 0.094 | 0.025 |
| Big Onion (Imported) |  | 1985 | 0.426 | 0.122 | 0.098 |
| Big Onion (Local) |  | 477 | 0.359 | 0.225 | 0.029 |
| Bitter Gourd |  | 3006 | 0.100 | 0.104 | 0.031 |
| Brinjal |  | 3033 | 0.166 | 0.113 | 0.059 |
| Cabbage | Kandy | 2852 | 0.167 | 0.041 | 0.050 |
| Cabbage | N'Eliya | 557 | 0.118 | 0.054 | 0.062 |
| Capsicum |  | 3031 | 0.183 | 0.048 | 0.045 |
| Carrot |  | 3035 | 0.283 | 0.043 | 0.094 |
| Cucumber |  | 3034 | 0.145 | 0.083 | 0.014 |
| Drumstick |  | 321 | 0.161 | 0.063 | 0.086 |
| Elabatu |  | 1271 | 0.107 | 0.038 | 0.002 |
| Green Chilli |  | 3032 | 0.323 | 0.113 | 0.012 |
| Knolkhol |  | 3008 | 0.111 | -0.027 | 0.013 |
| Ladies Fingers |  | 3038 | 0.124 | 0.078 | 0.023 |
| Leeks |  | 3037 | 0.261 | -0.022 | 0.023 |
| Lime |  | 3035 | 0.148 | 0.110 | 0.116 |
| Long Beans |  | 3038 | 0.174 | 0.057 | 0.064 |
| Manioc |  | 2778 | 0.015 | 0.039 | 0.003 |
| Potato (Imported) |  | 1261 | 0.200 | 0.075 | 0.049 |
| Potato (Local) | N'Eliya | 1492 | 0.118 | 0.068 | 0.092 |
| Potato (Local) | Welimada | 1003 | 0.163 | 0.072 | 0.114 |
| Pumpkin |  | 2888 | 0.120 | 0.075 | 0.051 |
| Radish |  | 3038 | 0.073 | 0.043 | 0.024 |
| Ridge Gourd |  | 3034 | 0.100 | 0.097 | 0.045 |
| Snake Gourd |  | 3033 | 0.082 | 0.056 | 0.054 |
| Sweet Potato |  | 2789 | 0.048 | 0.047 | 0.019 |
| Tomato |  | 3036 | 0.332 | 0.225 | 0.089 |

Median over crops: same day 0.15, Dambulla today -> Peliyagoda tomorrow 0.07, Peliyagoda today -> Dambulla tomorrow 0.05. Most of the co-movement happens on the same day. Dambulla leads weakly but clearly for a few crops (largest gaps: Big Onion (Local), Tomato, Beetroot, Green Chilli). So other markets' latest prices are features; how much they help is measured by an ablation in the backtest, not assumed.

![Carrot price history](img/history_carrot.png)

Two things stand out. First, markets move together: the three lines are hard to tell apart. Second, the price **level** jumped in 2022, when Sri Lanka's economic crisis (rupee collapse, inflation) hit: the median mid price across all crops went from Rs 105 in 2021 to Rs 165 in 2023. A model trained on raw rupee prices would learn the wrong level from the early years; modelling the **relative change** from today's price avoids that.

## 5. Which series have enough data to model

Rule: at least 500 observations before 2025 (to learn from) and at least 150 in 2025-26 (so the test is meaningful).

**227 of 323 series pass**, covering 30 crops and 10 markets.

| commodity | variety | markets | modelable_markets | obs | test_obs | median_price | daily_move_pct | unchanged_days_pct |
|---|---|---|---|---|---|---|---|---|
| Radish |  | 10 | 10 | 25151 | 6095.0 | 65.0 | 8.3 | 37.0 |
| Tomato |  | 10 | 10 | 22309 | 5849.0 | 135.0 | 11.1 | 20.5 |
| Capsicum |  | 10 | 9 | 23915 | 5971.0 | 302.5 | 6.9 | 22.9 |
| Green Chilli |  | 10 | 9 | 22653 | 5486.0 | 277.5 | 10.7 | 17.4 |
| Leeks |  | 10 | 9 | 22582 | 5568.0 | 157.5 | 6.5 | 25.7 |
| Carrot |  | 10 | 9 | 22569 | 5568.0 | 192.5 | 7.7 | 19.9 |
| Cucumber |  | 10 | 9 | 22070 | 5458.0 | 65.0 | 10.4 | 35.1 |
| Brinjal |  | 10 | 9 | 21796 | 5345.0 | 150.0 | 9.7 | 21.4 |
| Beans |  | 10 | 9 | 21545 | 5568.0 | 262.5 | 10.0 | 12.7 |
| Pumpkin |  | 10 | 9 | 20336 | 5166.0 | 78.8 | 6.3 | 36.8 |
| Knolkhol |  | 10 | 8 | 20144 | 5011.0 | 110.0 | 7.4 | 29.8 |
| Sweet Potato |  | 9 | 8 | 18859 | 4909.0 | 90.0 | 4.8 | 47.8 |
| Manioc |  | 9 | 8 | 17697 | 4776.0 | 85.0 | 4.5 | 60.2 |
| Big Onion (Imported) |  | 9 | 8 | 17188 | 4719.0 | 137.5 | 4.1 | 25.5 |
| Ladies Fingers |  | 9 | 7 | 19990 | 4911.0 | 95.0 | 9.3 | 31.0 |
| Long Beans |  | 9 | 7 | 19937 | 4891.0 | 135.0 | 8.1 | 26.8 |
| Ridge Gourd |  | 9 | 7 | 19683 | 4825.0 | 140.0 | 7.2 | 27.8 |
| Bitter Gourd |  | 9 | 7 | 19344 | 4786.0 | 210.0 | 6.5 | 26.0 |
| Snake Gourd |  | 9 | 7 | 19124 | 4813.0 | 125.0 | 7.1 | 31.9 |
| Ash Plantain |  | 9 | 7 | 18703 | 4675.0 | 80.0 | 3.7 | 55.2 |
| Cabbage | Kandy | 9 | 7 | 16540 | 3825.0 | 95.0 | 8.3 | 26.3 |
| Potato (Imported) |  | 7 | 7 | 10723 | 4176.0 | 167.5 | 3.1 | 26.5 |
| Beetroot |  | 9 | 6 | 18710 | 4334.0 | 115.0 | 8.0 | 25.0 |
| Lime |  | 9 | 6 | 17636 | 4391.0 | 210.0 | 7.9 | 31.9 |
| Potato (Local) | N'Eliya | 10 | 6 | 15366 | 3278.0 | 225.0 | 2.8 | 34.5 |
| Potato (Local) | Welimada | 10 | 6 | 10595 | 2825.0 | 202.5 | 3.0 | 35.1 |
| Beetroot | N'Eliya | 9 | 5 | 16174 | 3562.0 | 132.5 | 5.5 | 34.5 |
| Cabbage | N'Eliya | 10 | 5 | 15014 | 2890.0 | 115.0 | 6.9 | 28.5 |
| Elabatu |  | 8 | 5 | 8781 | 4769.0 | 232.5 | 5.6 | 28.7 |
| Drumstick |  | 9 | 4 | 6902 | 2222.0 | 170.0 | 7.9 | 36.5 |
| Big Onion (Local) |  | 8 | 2 | 4102 | 1253.0 | 160.0 | 3.5 | 30.2 |
| Banana (Sour) |  | 5 | 1 | 3597 | 921.0 | 135.0 | 4.1 | 62.5 |
| Papaw |  | 4 | 1 | 3581 | 919.0 | 122.5 | 5.9 | 47.5 |
| Brinjal | Village | 8 | 0 | 3583 | 0.0 | 86.2 | 10.0 | 26.4 |
| Bitter Gourd | Village | 6 | 0 | 2305 | 0.0 | 131.9 | 7.6 | 30.5 |
| Cabbage |  | 10 | 0 | 1323 | 0.0 | 140.0 | 8.0 | 26.0 |
| Black Gram |  | 1 | 0 | 406 | 0.0 | 385.0 | 0.8 | 72.4 |

Not modelled (96 series; 83 have too little history, 71 too little test data). By market: Bandarawela 19, Keppetipola 14, Norochchole 14, Thambuththegama 13, Veyangoda 8, Dambulla 6, Peliyagoda 6, Kandy 6, Nuwara Eliya 6, Meegoda 4. Bandarawela only starts in late 2021 with a gap in 2023; Norochchole stops in 2026-10. The rest are crops a market quotes only now and then, 'Village' varieties and unlabelled Cabbage (stopped 2022-23), and Black Gram (one market). Their prices still feed other series as cross-market features where available.

Full per-series table: `docs/data_review_series.csv`.

## 6. Calendar data

Sri Lankan public holidays, including every Poya day, come from the `holidays` package (country `LK`), which covers 2003-2027. It is checked in `tests/test_forecast_calendar.py`. Forecasts made for dates after 2027 need a newer version of the package.
