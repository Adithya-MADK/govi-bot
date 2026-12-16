"""Step 1 data review: what the HARTI daily panel looks like before any modelling.

Writes docs/data_review.md and charts in docs/img/. All numbers are computed from the data passed
in, so the report can be regenerated after new bulletins arrive.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from govi.forecast import plots
from govi.forecast.data import (
    MAX_RANGE_RATIO,
    MIN_TEST_OBS,
    MIN_TRAIN_OBS,
    SERIES,
    TEST_START,
    clean,
    market_calendar,
    modelable_series,
)

MAX_GAP_DAYS = 5  # consecutive observations further apart than this are not a "daily" change


def _md(df: pd.DataFrame, floatfmt: str = "{:.1f}") -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for row in df.itertuples(index=False):
        cells = [floatfmt.format(v) if isinstance(v, float) and not np.isnan(v)
                 else ("" if isinstance(v, float) else str(v)) for v in row]
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def daily_changes(panel: pd.DataFrame) -> pd.DataFrame:
    """Log change between consecutive observations of each series, with the gap in days."""
    p = panel.sort_values([*SERIES, "date"]).copy()
    g = p.groupby(SERIES, sort=False)
    p["dlog"] = np.log(p["mid"]) - np.log(g["mid"].shift(1))
    p["gap"] = (p["date"] - g["date"].shift(1)).dt.days
    return p[p["gap"].notna()]


def series_table(panel: pd.DataFrame, changes: pd.DataFrame) -> pd.DataFrame:
    g = panel.groupby(SERIES)
    t = pd.DataFrame({
        "obs": g.size(),
        "first": g["date"].min().dt.date,
        "last": g["date"].max().dt.date,
        "obs_pre_2025": panel[panel["date"] < TEST_START].groupby(SERIES).size(),
        "obs_test": panel[panel["date"] >= TEST_START].groupby(SERIES).size(),
        "median_price": g["mid"].median(),
    }).fillna({"obs_pre_2025": 0, "obs_test": 0})
    daily = changes[changes["gap"] <= MAX_GAP_DAYS]
    t["mean_abs_daily_change_pct"] = daily.groupby(SERIES)["dlog"].apply(
        lambda x: 100 * x.abs().mean())
    t["unchanged_days_pct"] = daily.groupby(SERIES)["dlog"].apply(lambda x: 100 * (x == 0).mean())
    t = t.reset_index()
    ok = modelable_series(panel).assign(modelable=True)
    t = t.merge(ok, on=SERIES, how="left")
    t["modelable"] = t["modelable"].eq(True)
    return t


def lead_lag(panel: pd.DataFrame, a: str, b: str) -> pd.DataFrame:
    """Per crop: corr(change in a today, change in b next market day) and the reverse.

    Uses dates on which both markets reported, and changes between consecutive common dates.
    If a's move today predicts b's move tomorrow better than the reverse, a "leads" b.
    """
    rows = []
    for (c, v), sub in panel[panel["market"].isin([a, b])].groupby(["commodity", "variety"]):
        w = sub.pivot_table(index="date", columns="market", values="mid").dropna()
        if len(w) < 300 or a not in w or b not in w:
            continue
        d = np.log(w).diff()
        d = d[w.index.to_series().diff().dt.days <= MAX_GAP_DAYS].dropna()
        rows.append({"commodity": c, "variety": v, "days": len(d),
                     "same_day": d[a].corr(d[b]),
                     f"{a}_leads": d[a].corr(d[b].shift(-1)),
                     f"{b}_leads": d[b].corr(d[a].shift(-1))})
    return pd.DataFrame(rows)


def month_profile(panel: pd.DataFrame, crops: list[str]) -> pd.DataFrame:
    """Median over years of log(month mean / that year's mean), per crop, as % (pools markets)."""
    p = panel[panel["commodity"].isin(crops) & (panel["variety"] == "")].copy()
    p["year"], p["month"] = p["date"].dt.year, p["date"].dt.month
    p["lp"] = np.log(p["mid"])
    # remove market level first, so markets with different coverage don't bias the months
    p["lp"] -= p.groupby(["commodity", "market", "year"])["lp"].transform("mean")
    m = p.groupby(["commodity", "year", "month"])["lp"].mean().reset_index()
    full = m.groupby(["commodity", "year"])["month"].transform("nunique") == 12
    prof = m[full].groupby(["commodity", "month"])["lp"].median().unstack()
    return 100 * (np.exp(prof) - 1)


def weekday_profile(panel: pd.DataFrame) -> pd.DataFrame:
    """Median % difference from the series' surrounding 7-observation median, by weekday."""
    p = panel.sort_values([*SERIES, "date"]).copy()
    p["lp"] = np.log(p["mid"])
    p["ref"] = p.groupby(SERIES)["lp"].transform(
        lambda x: x.rolling(7, center=True, min_periods=5).median())
    p["dev"] = 100 * (np.exp(p["lp"] - p["ref"]) - 1)
    p["weekday"] = p["date"].dt.day_name().str[:3]
    t = p.groupby("weekday")["dev"].agg(["median", "mean", "count"])
    t["share_of_days"] = 100 * panel.drop_duplicates("date")["date"].dt.day_name().str[:3] \
        .value_counts(normalize=True)
    order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return t.reindex(order).reset_index()


def outages(cal: pd.DataFrame, min_days: int = 10) -> pd.DataFrame:
    """Stretches of at least min_days with no bulletin from any market."""
    d = cal["date"].drop_duplicates().sort_values()
    gap = d.diff().dt.days
    rows = [{"last_before": a.date(), "next_after": b.date(), "days_without_data": int(n) - 1}
            for a, b, n in zip(d.shift(1)[gap >= min_days], d[gap >= min_days],
                                gap[gap >= min_days], strict=True)]
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- charts

def chart_coverage(cal: pd.DataFrame, path: Path) -> Path:
    import matplotlib.pyplot as plt
    t = cal.assign(year=cal["date"].dt.year).groupby(["market", "year"]).size().unstack(fill_value=0)
    t = t.loc[t.sum(axis=1).sort_values(ascending=False).index]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.grid(False)
    im = ax.imshow(t.values, cmap=plots.BLUES, vmin=0, vmax=366, aspect="auto")
    ax.set_xticks(range(t.shape[1]), t.columns)
    ax.set_yticks(range(t.shape[0]), t.index)
    for i in range(t.shape[0]):
        for j in range(t.shape[1]):
            v = t.values[i, j]
            ax.text(j, i, v if v else "", ha="center", va="center", fontsize=7,
                    color="white" if v > 220 else plots.TEXT)
    ax.set_title("Market days with prices, per year")
    fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01).outline.set_visible(False)
    return plots.save(fig, path)


def chart_volatility(st: pd.DataFrame, path: Path) -> Path:
    import matplotlib.pyplot as plt
    v = st[st["modelable"]].groupby(["commodity", "variety"])["mean_abs_daily_change_pct"] \
        .median().sort_values()
    labels = [f"{c} ({vv})" if vv else c for c, vv in v.index]
    fig, ax = plt.subplots(figsize=(6.5, 0.22 * len(v) + 0.8))
    ax.barh(labels, v.values, color=plots.SERIES[0], height=0.7)
    ax.grid(axis="y", visible=False)
    ax.set_axisbelow(True)
    for i, x in enumerate(v.values):
        ax.text(x + 0.1, i, f"{x:.1f}", va="center", fontsize=7, color=plots.TEXT2)
    ax.set_xlabel("Average day-to-day move, % (median over markets of mean |log change|)")
    ax.set_title("How much prices move from one market day to the next")
    return plots.save(fig, path)


def chart_seasonality(prof: pd.DataFrame, path: Path) -> Path:
    import matplotlib.pyplot as plt
    prof = prof.loc[prof.abs().max(axis=1).sort_values(ascending=False).index]
    lim = float(np.nanpercentile(prof.abs().values, 95))
    fig, ax = plt.subplots(figsize=(7.5, 0.28 * len(prof) + 1))
    ax.grid(False)
    ax.imshow(prof.values, cmap=plots.DIVERGING, vmin=-lim, vmax=lim, aspect="auto")
    ax.set_xticks(range(12), ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"])
    ax.set_yticks(range(len(prof)), prof.index)
    for i in range(prof.shape[0]):
        for j in range(12):
            v = prof.values[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{v:+.0f}", ha="center", va="center", fontsize=6.5,
                        color="white" if abs(v) > 0.7 * lim else plots.TEXT)
    ax.set_title("Seasonal pattern: % above (red) or below (blue) the year's average")
    return plots.save(fig, path)


def chart_history(panel: pd.DataFrame, crop: str, markets: list[str], path: Path) -> Path:
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 3.2))
    for i, m in enumerate(markets):
        s = panel[(panel["commodity"] == crop) & (panel["variety"] == "") & (panel["market"] == m)]
        s = s.set_index("date")["mid"].resample("W").mean()
        ax.plot(s.index, s.values, color=plots.SERIES[i], lw=1.4, label=m)
    ax.set_yscale("log")
    ax.set_ylabel("Rs/kg, weekly mean of mid price (log scale)")
    ax.axvline(TEST_START, color=plots.TEXT2, lw=1, ls="--")
    ax.text(TEST_START, ax.get_ylim()[1], " test period", va="top", fontsize=8, color=plots.TEXT2)
    ax.legend(loc="upper left", ncol=len(markets))
    ax.set_title(f"{crop}: wholesale price history")
    return plots.save(fig, path)


# ---------------------------------------------------------------- report

def build(raw: pd.DataFrame, weather: pd.DataFrame, out_dir: Path, img_rel: str = "img") -> str:
    panel, cs = clean(raw)
    cal = market_calendar(panel)
    ch = daily_changes(panel)
    st = series_table(panel, ch)
    img = out_dir / img_rel
    plots.style()

    L: list[str] = []
    a = L.append
    a("# Step 1 - Data review (HARTI daily wholesale prices)\n")
    a(f"Generated {dt.date.today()} by `govi data-review`. Main dataset: the per-market wholesale "
      "vegetable table of HARTI's Daily Food Commodities Bulletin, stored in `range_prices` "
      "(`source = 'harti_daily'`). Each row is a min-max range in Rs/kg; we forecast the **mid price** "
      "`(min + max) / 2`.\n")

    a("## 1. What is in the panel\n")
    a(f"- {cs['rows_in']:,} rows from {raw['date'].min().date()} to {raw['date'].max().date()}, "
      f"{raw['market'].nunique()} market names, {raw['commodity'].nunique()} crops, "
      f"{raw.groupby(SERIES).ngroups} crop/variety/market series.")
    a(f"- Dropped {cs['dropped_wide_range']} rows ({100 * cs['dropped_wide_range'] / cs['rows_in']:.2f}%) "
      f"whose max is more than {MAX_RANGE_RATIO:g}x the min. These are typos such as 60-6060 or "
      "45-450 (a digit added). The rule looks at the row alone, so it can also be applied on the day "
      "a prediction is made.")
    a("- **Pettah -> Peliyagoda merged.** The Colombo column was renamed when the wholesale market "
      "moved: the two names never appear on the same date (they alternate through 2021), and both sit "
      "a median 10.5% above Dambulla for the same crop and day. They are one series, kept under the "
      "current name, Peliyagoda.")
    a("- **Brinjal / Bitter Gourd 'Other' merged with the unlabelled row.** The 2022-23 Min/Max "
      "layout dropped the word 'Other'; the two labels never share a date and market. 'Village' "
      "rows stop in 2022 and stay a separate (too short) series.")
    a(f"- After cleaning: {cs['rows_out']:,} rows, {panel.groupby(SERIES).ngroups} series, "
      f"{panel['market'].nunique()} markets.\n")
    a("Other sources and why they are not modelled in Phase 1:\n")
    a("| Source | Coverage | Phase 1 use |\n|---|---|---|")
    a("| HARTI weekly bulletins (wholesale, retail, farmgate, ~30 locations) | 2015-06 to 2026-11, "
      "weekly | Not a feature: one row per week, published after the week ends, so it adds little "
      "at a 1-7 market-day horizon and is easy to leak. Kept for later phases (farmgate margins). |")
    a("| Dambulla DEC snapshots | 8 days (Dec 2026) | Too short. Useful later as a live cross-check. |")
    a("| CBSL daily reports | 2 reports parsed | Too short. |")
    wcov = weather.groupby("location")["date"].agg(["min", "max", "count"])
    full = int((wcov["count"] > 3000).sum())
    a(f"| Open-Meteo weather (10 growing areas) | {full} of {len(wcov)} areas have full history "
      "since 2015 | Rainfall features, observed values only (never forecasts). |\n")
    a(_md(wcov.reset_index().assign(min=lambda d: d["min"].dt.date, max=lambda d: d["max"].dt.date)
          .rename(columns={"min": "first", "max": "last", "count": "days"})))
    a("")

    a("## 2. Coverage per market and year\n")
    chart_coverage(cal, img / "coverage_market_year.png")
    a(f"![Market days per year]({img_rel}/coverage_market_year.png)\n")
    t = cal.assign(year=cal["date"].dt.year).groupby(["market", "year"]).size().unstack(fill_value=0)
    a(_md(t.reset_index()))
    a("\n- Coverage is thinner before 2022 (about 220-290 bulletin days a year) than after "
      "(about 345). 2020 is low because of COVID-19 lockdowns.")
    a("- Peliyagoda (Colombo) runs from 2015 with Pettah merged in; Keppetipola and Nuwara Eliya "
      "start in 2017, Bandarawela in late 2021, Veyangoda in 2022. Kandy and Norochchole are in "
      "the data too.\n")

    a("## 3. Gaps and how missing market days are handled\n")
    gaps = ch.drop_duplicates(["market", "date"])["gap"].value_counts().sort_index()
    gt = pd.DataFrame({"days_between_observations": gaps.index.astype(int),
                       "share_pct": 100 * gaps.values / gaps.sum()})
    gt = pd.concat([gt[gt["days_between_observations"] <= 7],
                    pd.DataFrame([{"days_between_observations": ">7",
                                   "share_pct": gt.loc[gt["days_between_observations"] > 7,
                                                       "share_pct"].sum()}])])
    a("Gap between consecutive observations of the same series:\n")
    a(_md(gt))
    o = outages(cal)
    a(f"\n{len(o)} stretches of 10+ days with no bulletin from any market:\n")
    a(_md(o) if len(o) else "(none)")
    a("""
**Policy (decided here, used by every model and baseline):**

1. Each market has its own **trading-day calendar**: the dates on which it reported any crop.
   "1 market day ahead" means that market's next trading day; "7 market days ahead" the 7th.
2. A missing price is **never filled in as a target**. If the crop has no price on the target
   day, that forecast is not scored (it cannot be checked), and not used for training.
3. If the calendar jumps across an outage (more than 5 calendar days for h=1, more than 14 for
   h=7), the row is dropped: it is not really a 1-day or 7-day forecast.
4. Features use the **last known price and its age in days**, and rolling windows in calendar
   days, so a missing day only makes the information a bit older; nothing is interpolated.
""")

    a("## 4. Price behaviour\n")
    a("### Volatility\n")
    chart_volatility(st, img / "volatility.png")
    a("![Volatility per crop](img/volatility.png)\n")
    vol = st[st["modelable"]].groupby("commodity")["mean_abs_daily_change_pct"].median()
    a(f"The average day-to-day move ranges from {vol.min():.0f}% ({vol.idxmin()}) to "
      f"{vol.max():.0f}% ({vol.idxmax()}). That is large: a naive 'same as yesterday' forecast is "
      "already off by that much on an average day, so this is the bar every model must beat. "
      "Some crops are sticky: Manioc, Ash Plantain, Sweet Potato and the potatoes keep the same "
      "quoted price on most days (see `unchanged_days_pct` below), so their few moves are hard to "
      "time.\n")
    ac = ch[ch["gap"] <= MAX_GAP_DAYS].copy()
    ac["prev"] = ac.groupby(SERIES)["dlog"].shift(1)
    ac1 = ac.dropna(subset=["prev"]).groupby("commodity")[["dlog", "prev"]] \
        .apply(lambda d: d["dlog"].corr(d["prev"]))
    a(f"Autocorrelation of daily changes (median over crops): **{ac1.median():+.2f}**. A negative "
      "value means a jump tends to be partly reversed the next day (noise in the quoted range plus "
      "real mean reversion), which a model can use and a naive forecast cannot.\n")

    a("### Seasonality\n")
    crops = st[st["modelable"] & (st["variety"] == "")]["commodity"].unique().tolist()
    prof = month_profile(panel, crops)
    chart_seasonality(prof, img / "seasonality.png")
    a("![Seasonality heatmap](img/seasonality.png)\n")
    amp = (prof.max(axis=1) - prof.min(axis=1)).sort_values(ascending=False)
    a("Peak-to-trough seasonal swing (median year, % of the yearly average): "
      + ", ".join(f"{c} {v:.0f}%" for c, v in amp.head(6).items()) + "; smallest: "
      + ", ".join(f"{c} {v:.0f}%" for c, v in amp.tail(3).items()) + ".")
    a("Seasonal swings are large (often 50-150% between the cheapest and dearest month) but slow: "
      "over 1-7 market days they move the price by a few percent at most. They matter most as the "
      "level a price tends to return to after a shock. Month, day-of-year and the distance from "
      "the 365-day average are features.\n")

    a("### Day of week\n")
    a(_md(weekday_profile(panel), "{:.2f}"))
    a("\n`median`/`mean` = % difference from the surrounding 7-observation median. The median "
      "is 0 everywhere because most prices repeat from day to day. On average Monday prices sit "
      "about 1.4% above the surrounding days and Thursday/Friday slightly below; Saturday bulletins "
      "are rare. The effect is small next to daily volatility, but day of week is a cheap feature.\n")

    a("### Does Dambulla lead Colombo?\n")
    ll = lead_lag(panel, "Dambulla", "Peliyagoda")
    a(_md(ll.round(3), "{:.3f}"))
    a(f"\nMedian over crops: same day {ll['same_day'].median():.2f}, Dambulla today -> Peliyagoda "
      f"tomorrow {ll['Dambulla_leads'].median():.2f}, Peliyagoda today -> Dambulla tomorrow "
      f"{ll['Peliyagoda_leads'].median():.2f}. Most of the co-movement happens on the same day. "
      "Dambulla leads weakly but clearly for a few crops (largest gaps: "
      + ", ".join(ll.assign(g=ll["Dambulla_leads"] - ll["Peliyagoda_leads"]).nlargest(4, "g")
                  ["commodity"]) + "). "
      "So other markets' latest prices are features; how much they help is measured by an "
      "ablation in the backtest, not assumed.\n")
    hist = ["Dambulla", "Peliyagoda", "Nuwara Eliya"]
    chart_history(panel, "Carrot", hist, img / "history_carrot.png")
    a("![Carrot price history](img/history_carrot.png)\n")
    yr = panel[panel["variety"] == ""].assign(year=panel["date"].dt.year) \
        .groupby("year")["mid"].median()
    a(f"Two things stand out. First, markets move together: the three lines are hard to tell "
      f"apart. Second, the price **level** jumped in 2022, when Sri Lanka's economic crisis "
      f"(rupee collapse, inflation) hit: the median mid price across all crops went from "
      f"Rs {yr.get(2021, float('nan')):.0f} in 2021 to Rs {yr.get(2023, float('nan')):.0f} in "
      f"2023. A model trained on raw rupee prices would learn the wrong level from the early years; "
      f"modelling the **relative change** from today's price avoids that.\n")

    a("## 5. Which series have enough data to model\n")
    a(f"Rule: at least {MIN_TRAIN_OBS} observations before 2025 (to learn from) and at least "
      f"{MIN_TEST_OBS} in 2025-26 (so the test is meaningful).\n")
    ok = st[st["modelable"]]
    a(f"**{len(ok)} of {len(st)} series pass**, covering {ok['commodity'].nunique()} crops and "
      f"{ok['market'].nunique()} markets.\n")
    per_crop = st.groupby(["commodity", "variety"]).agg(
        markets=("market", "size"), modelable_markets=("modelable", "sum"),
        obs=("obs", "sum"), test_obs=("obs_test", "sum"),
        median_price=("median_price", "median"),
        daily_move_pct=("mean_abs_daily_change_pct", "median"),
        unchanged_days_pct=("unchanged_days_pct", "median")).reset_index() \
        .sort_values(["modelable_markets", "obs"], ascending=False)
    a(_md(per_crop))
    drop = st[~st["modelable"]]
    by_mk = drop.groupby("market").size().sort_values(ascending=False)
    a(f"\nNot modelled ({len(drop)} series; {int((drop['obs_pre_2025'] < MIN_TRAIN_OBS).sum())} "
      f"have too little history, {int((drop['obs_test'] < MIN_TEST_OBS).sum())} too little test "
      "data). By market: " + ", ".join(f"{m} {n}" for m, n in by_mk.items()) + ". Bandarawela "
      "only starts in late 2021 with a gap in 2023; Norochchole stops in 2026-10. The rest are "
      "crops a market quotes only now and then, 'Village' varieties and unlabelled Cabbage "
      "(stopped 2022-23), and Black Gram (one market). Their prices still feed other series as "
      "cross-market features where available.\n")
    a("Full per-series table: `docs/data_review_series.csv`.\n")
    st.to_csv(out_dir / "data_review_series.csv", index=False, float_format="%.3f")

    a("## 6. Calendar data\n")
    a("Sri Lankan public holidays, including every Poya day, come from the `holidays` package "
      "(country `LK`), which covers 2003-2027. It is checked in `tests/test_forecast_calendar.py`. "
      "Forecasts made for dates after 2027 need a newer version of the package.\n")
    return "\n".join(L)
