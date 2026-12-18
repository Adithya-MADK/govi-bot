import datetime as dt
import logging
from pathlib import Path

import typer

app = typer.Typer(help="Govi Bot data jobs", no_args_is_help=True)
log = logging.getLogger("govi")
MAX_CONSECUTIVE_ERRORS = 5


def _date(v: str) -> dt.date:
    return dt.date.today() if v == "today" else dt.date.fromisoformat(v)


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)


@app.command()
def seed() -> None:
    """Load commodities/markets (+ aliases) from config/*.yaml into the database."""
    from govi.cbsl.ingest import seed_reference
    from govi.db import get_session
    with get_session() as s:
        seed_reference(s)
    typer.echo("reference data seeded")


def _process_day(s, client, d: dt.date) -> str:
    """Fetch (or reuse cache), parse and store one CBSL day. Returns the status."""
    from govi.cbsl.fetch import fetch_report
    from govi.cbsl.ingest import record_document, store_report
    from govi.cbsl.parsers.detect import parse_report
    res = fetch_report(d, client)
    if res.status != "ok":
        record_document(s, d, res, None)
        s.commit()
        return res.status
    try:
        rep = parse_report(res.path, d)
    except Exception as e:  # noqa: BLE001 - any parser crash is recorded, not fatal
        record_document(s, d, res, None, error=f"{type(e).__name__}: {e}")
        s.commit()
        return "parse_failed"
    return store_report(s, d, res, rep).status


@app.command("backfill-cbsl")
def backfill_cbsl(
    from_: str = typer.Option("2017-01-01", "--from"),
    to: str = typer.Option("today", "--to"),
    include_weekends: bool = typer.Option(False, help="Also probe Saturdays/Sundays"),
    retry_errors: bool = typer.Option(True, help="Retry dates that previously hit fetch_error"),
) -> None:
    """Download + parse CBSL reports. Resumable: finished dates are skipped."""
    from sqlalchemy import select

    from govi.db import get_session
    from govi.http import PoliteClient
    from govi.models import SourceDocument
    start, end = _date(from_), _date(to)
    client = PoliteClient()
    counts: dict[str, int] = {}
    errors_in_row = 0
    with get_session() as s:
        done = {d: st for d, st in s.execute(
            select(SourceDocument.report_date, SourceDocument.status)
            .where(SourceDocument.source == "cbsl"))}
        d = start
        while d <= end:
            if (not include_weekends and d.weekday() >= 5) or \
               done.get(d) in ("ok", "not_found", "parse_failed") or \
               (done.get(d) == "fetch_error" and not retry_errors):
                d += dt.timedelta(days=1)
                continue
            st = _process_day(s, client, d)
            counts[st] = counts.get(st, 0) + 1
            log.info("%s %s", d, st)
            errors_in_row = errors_in_row + 1 if st == "fetch_error" else 0
            if errors_in_row >= MAX_CONSECUTIVE_ERRORS:
                typer.echo(f"Stopping: {errors_in_row} consecutive fetch errors (blocked? "
                           "see data-report). Re-run later to resume.", err=True)
                raise typer.Exit(2)
            d += dt.timedelta(days=1)
    client.close()
    typer.echo(f"done {start}..{end}: {counts}")


@app.command("backfill-harti")
def backfill_harti(
    from_: str = typer.Option("2015-01-01", "--from"),
    to: str = typer.Option("today", "--to"),
    reparse: bool = typer.Option(False, help="Parse weeks that are already stored again"),
) -> None:
    """Download + parse HARTI weekly bulletins. Cached files are not downloaded again."""
    from sqlalchemy import select

    from govi.db import get_session
    from govi.harti.fetch import Refused, download
    from govi.harti.ingest import SOURCE, ingest_weekly
    from govi.harti.listing import WEEKLY_PAGE, parse_weekly_listing
    from govi.http import PoliteClient
    from govi.models import SourceDocument
    start, end = _date(from_), _date(to)
    client = PoliteClient(timeout=90)
    page = client.get(WEEKLY_PAGE)
    page.raise_for_status()
    bulletins = [b for b in parse_weekly_listing(page.text)
                 if b.start is None or start <= b.start <= end or b.start.year > end.year + 1]
    counts: dict[str, int] = {}
    errors_in_row = 0
    with get_session() as s:
        done = set(s.scalars(select(SourceDocument.url).where(
            SourceDocument.source == SOURCE, SourceDocument.status != "parse_failed")))
        for b in reversed(bulletins):  # oldest first
            if b.url in done and not reparse:
                continue
            try:
                got, path = download(b, client)
            except Refused as e:
                typer.echo(f"Stopping: {e}", err=True)
                raise typer.Exit(2) from e
            st = ingest_weekly(s, b, path) if path else got
            counts[st] = counts.get(st, 0) + 1
            log.info("%s %s %s", b.start, st, b.cache_name)
            errors_in_row = errors_in_row + 1 if st == "fetch_error" else 0
            if errors_in_row >= MAX_CONSECUTIVE_ERRORS:
                typer.echo("Stopping: repeated fetch errors. Re-run later to resume.", err=True)
                break
    client.close()
    typer.echo(f"done: {counts}")


@app.command("backfill-harti-daily")
def backfill_harti_daily(
    from_: str = typer.Option("2015-01-01", "--from"),
    to: str = typer.Option("today", "--to"),
    reparse: bool = typer.Option(False, help="Parse days that are already stored again"),
) -> None:
    """Download + parse HARTI daily per-market vegetable prices. Cached files are reused."""
    from govi.db import get_session
    from govi.harti.fetch import Refused
    from govi.harti.update import daily_client, fetch_daily
    client = daily_client()
    try:
        with get_session() as s:
            counts = fetch_daily(s, client, _date(from_), _date(to), reparse,
                                 on_stop=lambda m: typer.echo(f"Stopping: {m}", err=True))
    except Refused as e:
        typer.echo(f"Stopping: {e}", err=True)
        raise typer.Exit(2) from e
    finally:
        client.close()
    typer.echo(f"done: {counts}")


def _snapshot_dambulla(s, day: dt.date, client) -> str:
    from govi.dambulla.snapshot import LOOKBACK_DAYS, snapshot_missing
    res = snapshot_missing(s, day, client)
    parts = [f"{d}: {n} products" for d, n in sorted(res.stored.items())]
    if res.failed:
        parts.append("source failed")
    return ", ".join(parts) or f"nothing new in the last {LOOKBACK_DAYS} days"


@app.command("update-daily")
def update_daily() -> None:
    """CBSL (today) + Dambulla days not yet stored + weather (recent days + 7-day forecast)
    + HARTI daily bulletins of the last HARTI_RECENT_DAYS not yet stored, so forecasts start
    from the newest published price."""
    from govi.db import get_session
    from govi.http import PoliteClient
    from govi.weather.ingest import ingest_recent_and_forecast
    today = dt.date.today()
    client = PoliteClient()
    with get_session() as s:
        typer.echo(f"CBSL {today}: {_process_day(s, client, today)}")
        typer.echo(f"Dambulla DEC: {_snapshot_dambulla(s, today, client)}")
        try:
            typer.echo(f"weather: {ingest_recent_and_forecast(s, client)} rows upserted")
        except Exception as e:  # noqa: BLE001
            typer.echo(f"weather failed: {e}", err=True)
        typer.echo(f"HARTI daily: {_harti_recent(s, today)}")
    client.close()


HARTI_RECENT_DAYS = 14


def _harti_recent(s, today: dt.date) -> str:
    """New HARTI daily bulletins dated in the last HARTI_RECENT_DAYS. Older gaps are left to
    backfill-harti-daily (the weekly job), so a daily run never retries years of failures."""
    from govi.harti.fetch import Refused
    from govi.harti.update import daily_client, fetch_daily
    client = daily_client()
    try:
        counts = fetch_daily(s, client, today - dt.timedelta(days=HARTI_RECENT_DAYS), today)
    except Refused as e:
        return f"stopped, server refused: {e}"
    except Exception as e:  # noqa: BLE001
        return f"failed: {e}"
    finally:
        client.close()
    return ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) or "nothing new"


@app.command("backfill-weather")
def backfill_weather(from_: str = typer.Option("2017-01-01", "--from"),
                     to: str = typer.Option("today", "--to")) -> None:
    """Historical daily rain/temperature for all configured locations."""
    from govi.db import get_session
    from govi.http import PoliteClient
    from govi.weather.ingest import ingest_history
    client = PoliteClient()
    with get_session() as s:
        typer.echo(f"{ingest_history(s, client, _date(from_), _date(to))} rows upserted")


@app.command("snapshot-dambulla")
def snapshot_dambulla(day: str = typer.Option("today")) -> None:
    """Store Dambulla DEC min/max prices for market days missing in the 10 days up to DAY."""
    from govi.db import get_session
    from govi.http import PoliteClient
    with get_session() as s:
        typer.echo(_snapshot_dambulla(s, _date(day), PoliteClient()))


@app.command("remap-dambulla")
def remap_dambulla() -> None:
    """Re-apply commodity aliases to stored Dambulla snapshots and list unmapped products."""
    from govi.cbsl.ingest import seed_reference
    from govi.dambulla.snapshot import remap_commodities, unmapped_products
    from govi.db import get_session
    from govi.normalise import _commodity_index
    _commodity_index.cache_clear()
    with get_session() as s:
        seed_reference(s)
        typer.echo(f"{remap_commodities(s)} snapshot rows re-linked")
        left = unmapped_products(s)
        typer.echo(f"unmapped products ({len(left)}): {left}")


@app.command("data-report")
def data_report(from_: str = typer.Option(None, "--from"), to: str = typer.Option(None, "--to")):
    """Rows per year, missing trading days, coverage, parse failures."""
    from govi.db import get_session
    from govi.reports.data_report import build
    with get_session() as s:
        typer.echo(build(s, _date(from_) if from_ else None, _date(to) if to else None))


@app.command("data-review")
def data_review(out_dir: str = typer.Option("docs", "--out", help="Folder for report and charts")):
    """Step 1 data review of the HARTI daily panel: writes data_review.md and charts."""
    out = Path(out_dir)
    from govi.db import get_session
    from govi.forecast.data import load_raw, load_weather
    from govi.forecast.review import build
    with get_session() as s:
        raw, weather = load_raw(s), load_weather(s)
    (out / "data_review.md").write_text(build(raw, weather, out), encoding="utf-8")
    typer.echo(f"wrote {out / 'data_review.md'}")


def _load_forecast_inputs(lag: int):
    from govi.db import get_session
    from govi.forecast.backtest import prepare
    from govi.forecast.data import load_panel, load_weather
    with get_session() as s:
        panel, weather = load_panel(s), load_weather(s)
    return panel, *prepare(panel, weather, lag)


@app.command("backtest")
def backtest(
    dev: bool = typer.Option(False, "--dev", help="Score 2022-2024 (for tuning) instead of 2025+"),
    lag: int = typer.Option(1, help="Days until prices are published (day D known on D+lag)"),
    ablation: bool = typer.Option(False, help="Also score the model without each feature group"),
    out_dir: str = typer.Option("reports", "--out", help="Folder for the summary CSVs"),
) -> None:
    """Walk-forward backtest of the baselines and the model, with no look-ahead."""
    import pandas as pd

    from govi.forecast.backtest import evaluate, write_reports
    from govi.forecast.data import TEST_START
    from govi.forecast.splits import DEV_END, DEV_START
    panel, ex, X = _load_forecast_inputs(lag)
    start, end = (DEV_START, DEV_END) if dev else (TEST_START, panel["date"].max())
    preds, imp = evaluate(panel, ex, X, start, end, lag, ablation)
    name = f"backtest_{'dev' if dev else 'test'}_lag{lag}"
    tables = write_reports(preds, out_dir, name)
    imp.groupby("feature")["gain"].mean().sort_values(ascending=False) \
        .to_csv(Path(out_dir) / f"{name}_importance.csv", float_format="%.1f")
    preds.to_csv(Path("data") / f"{name}_predictions.csv.gz", index=False)
    cols = ["h", "method", "n", "mae", "mape", "direction_acc", "coverage50", "coverage80",
            "coverage90", "width_pct90", "interval_score_pct90"]
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        typer.echo(f"{start.date()} to {end.date()}, lag {lag} day(s), {len(preds):,} predictions")
        typer.echo(tables["overall"][cols].round(2).to_string(index=False))
    typer.echo(f"tables in {out_dir}/{name}_*.csv")


@app.command("leakage-check")
def leakage_check(lag: int = typer.Option(1, help="Days until prices are published"),
                  out_dir: str = typer.Option("reports", "--out")) -> None:
    """Scrambled-target and truncated-data checks on the 2025+ test period."""
    import pandas as pd

    from govi.db import get_session
    from govi.forecast.backtest import prepare
    from govi.forecast.data import TEST_START, load_panel, load_weather
    from govi.forecast.metrics import summarize
    from govi.forecast.results import skill_table
    from govi.forecast.sanity import SCRAMBLED, scrambled_backtest, truncation_check
    with get_session() as s:
        panel, weather = load_panel(s), load_weather(s)
    ex, X = prepare(panel, weather, lag)
    out = Path(out_dir)
    trunc = truncation_check(ex, X, panel, weather)
    trunc.to_csv(out / f"leakage_truncation_lag{lag}.csv", index=False)
    preds = scrambled_backtest(panel, ex, X, TEST_START, panel["date"].max(), lag)
    overall = summarize(preds, ["h", "method"])
    skill = skill_table(preds, model=SCRAMBLED)
    overall.to_csv(out / f"leakage_scrambled_lag{lag}_overall.csv", index=False,
                   float_format="%.3f")
    skill.to_csv(out / f"leakage_scrambled_lag{lag}_skill.csv", index=False, float_format="%.3f")
    cols = ["h", "method", "n", "mae", "mape", "direction_acc", "coverage90", "width_pct90"]
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        typer.echo("Truncated-data check (features rebuilt with all later data deleted):")
        typer.echo(trunc.to_string(index=False))
        typer.echo("\nScrambled training labels, 2025+ test period:")
        typer.echo(overall[cols].round(2).to_string(index=False))
        typer.echo("\nPer-crop verdicts of the scrambled model vs naive:")
        typer.echo(skill.groupby("h")["verdict"].value_counts().to_string())


def _read_predictions(name: str):
    import pandas as pd
    p = pd.read_csv(Path("data") / f"{name}_predictions.csv.gz",
                    parse_dates=["issue_date", "target_date", "fold"],
                    keep_default_na=False, na_values=[""])
    p["variety"] = p["variety"].fillna("")
    return p


def _with_naive_conformal(name: str, lag: int):
    """A backtest's predictions, adding the calibrated last-price ranges if the file predates
    them (no model is refit; the file is updated)."""
    import pandas as pd

    from govi.forecast.backtest import NAIVE_CONFORMAL, run_naive_conformal
    from govi.forecast.splits import walk_forward
    preds = _read_predictions(name)
    if NAIVE_CONFORMAL in set(preds["method"]):
        return preds
    _, ex, X = _load_forecast_inputs(lag)
    folds = walk_forward(preds["fold"].min(), preds["issue_date"].max(), lag)
    preds = pd.concat([preds, run_naive_conformal(ex, X, folds)], ignore_index=True)
    preds.to_csv(Path("data") / f"{name}_predictions.csv.gz", index=False)
    return preds


@app.command("policy")
def policy_cmd(lag: int = typer.Option(1, help="Days until prices are published"),
               out_dir: str = typer.Option("reports", "--out")) -> None:
    """Choose model or naive per crop from the 2022-24 dev results, then score that choice on
    the 2025+ test predictions (which are not used to choose)."""
    import pandas as pd

    from govi.forecast.metrics import summarize
    from govi.forecast.policy import POLICY_METHOD, apply_policy, choose_policy, verdict_changes
    from govi.forecast.results import skill_table
    out = Path(out_dir)
    read = lambda f: pd.read_csv(out / f, keep_default_na=False, na_values=[""])  # noqa: E731
    dev = read(f"backtest_dev_lag{lag}_skill.csv")
    pol = choose_policy(dev)
    pol.to_csv(out / f"policy_lag{lag}.csv", index=False, float_format="%.3f")
    name = f"backtest_test_lag{lag}"
    preds = _with_naive_conformal(name, lag)
    preds = preds[preds["method"].isin(["lgbm", "naive", "history_spread", "naive_conformal"])]
    govi = apply_policy(preds, pol)
    allp = pd.concat([preds, govi], ignore_index=True)
    overall = summarize(allp, ["h", "method"])
    by_conf = summarize(govi, ["h", "confidence"])
    skill = skill_table(allp, model=POLICY_METHOD)
    changes = verdict_changes(dev, read(f"{name}_skill.csv"))
    f = "%.3f"
    overall.to_csv(out / f"policy_test_lag{lag}_overall.csv", index=False, float_format=f)
    by_conf.to_csv(out / f"policy_test_lag{lag}_by_confidence.csv", index=False, float_format=f)
    skill.to_csv(out / f"policy_test_lag{lag}_skill.csv", index=False, float_format=f)
    changes.to_csv(out / f"verdicts_dev_vs_test_lag{lag}.csv", index=False, float_format=f)
    cols = ["h", "method", "n", "mape", "direction_acc", "coverage50", "coverage80",
            "coverage90", "width_pct90", "interval_score_pct90"]
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        typer.echo("Per-crop choice (from dev):")
        typer.echo(pol.groupby(["h", "point", "range"]).size().to_string())
        typer.echo("\nTest 2025+ with that choice:")
        typer.echo(overall[cols].round(2).to_string(index=False))
        typer.echo("\nBy confidence label:")
        typer.echo(by_conf[cols[:1] + ["confidence"] + cols[2:]].round(2).to_string(index=False))
        typer.echo("\nDev and test verdicts that flip (gain vs no reliable gain):")
        typer.echo(changes[changes["flips"]][["commodity", "variety", "h", "verdict_dev",
                                              "verdict_test"]].to_string(index=False))


@app.command("charts")
def charts_cmd(lag: int = typer.Option(1, help="Days until prices are published"),
               reports: str = typer.Option("reports", "--reports"),
               out_dir: str = typer.Option("docs/img", "--out")) -> None:
    """README result charts from the 2025+ test backtest (run `govi policy` first)."""
    import pandas as pd

    from govi.forecast import charts
    from govi.forecast.policy import apply_policy
    r = Path(reports)
    read = lambda f: pd.read_csv(r / f, keep_default_na=False, na_values=[""])  # noqa: E731
    pol = read(f"policy_lag{lag}.csv")
    pol["variety"] = pol["variety"].fillna("")
    preds = _with_naive_conformal(f"backtest_test_lag{lag}", lag)
    govi = apply_policy(preds, pol)
    out = Path(out_dir)
    sk = read(f"policy_test_lag{lag}_skill.csv")
    sk["variety"] = sk["variety"].fillna("")
    sk = sk.merge(pol[["commodity", "variety", "h", "confidence"]],
                  on=["commodity", "variety", "h"])
    model_skill = read(f"backtest_test_lag{lag}_skill.csv")
    model_skill["variety"] = model_skill["variety"].fillna("")
    for p in (charts.fan_chart(govi, "Carrot", "Dambulla", out / "forecast_fan_carrot.png"),
              charts.coverage_width_chart(sk, out / "coverage_width_by_crop.png"),
              charts.skill_chart(model_skill, out / "skill_by_crop.png")):
        typer.echo(f"wrote {p}")


@app.command("store-backtest")
def store_backtest(lag: int = typer.Option(1, help="Days until prices are published"),
                   dev: bool = typer.Option(False, "--dev"),
                   out_dir: str = typer.Option("reports", "--out")) -> None:
    """Save a backtest's predictions (govi, lgbm, naive, naive_conformal, history_spread)."""
    import pandas as pd

    from govi.db import get_session
    from govi.forecast.policy import apply_policy
    from govi.forecast.store import store
    name = f"backtest_{'dev' if dev else 'test'}_lag{lag}"
    preds = _with_naive_conformal(name, lag)
    preds = preds[preds["method"].isin(["lgbm", "naive", "history_spread", "naive_conformal"])]
    pol = pd.read_csv(Path(out_dir) / f"policy_lag{lag}.csv", keep_default_na=False)
    allp = pd.concat([preds, apply_policy(preds, pol)], ignore_index=True)
    with get_session() as s:
        n = store(s, allp, run_id=name, run_kind="backtest", model_version="walk-forward",
                  lag_days=lag)
    typer.echo(f"stored {n:,} predictions as run {name}")


@app.command("train")
def train_cmd(lag: int = typer.Option(1, help="Days until prices are published"),
              until: str = typer.Option("", help="Newest price date to learn from (default: "
                                                 "the newest in the database)"),
              policy_file: str = typer.Option(
                  "", "--policy", help="Per-crop choice (default reports/policy_lag{lag}.csv)"),
              ) -> None:
    """Fit the final model, rebuild its track record for the ranges, save to models/."""
    import pandas as pd

    from govi.db import get_session
    from govi.forecast.data import load_panel, load_weather
    from govi.forecast.live import train
    with get_session() as s:
        panel, weather = load_panel(s), load_weather(s)
    pol = pd.read_csv(policy_file or f"reports/policy_lag{lag}.csv", keep_default_na=False)
    train(panel, weather, pol, lag, pd.Timestamp(until) if until else None, log=typer.echo)


@app.command("predict")
def predict_cmd(
    crop: str = typer.Option(..., "--crop", help="e.g. Carrot, Potato, 'Big Onion (Local)'"),
    market: str = typer.Option(..., "--market", help="e.g. Dambulla, Meegoda, Pettah"),
    date: str = typer.Option("today", "--date", help="Issue date (YYYY-MM-DD or today)"),
    variety: str = typer.Option(None, "--variety", help="Only this variety, e.g. N'Eliya"),
    version: str = typer.Option(None, "--version", help="Model version (default: latest)"),
    store_it: bool = typer.Option(True, "--store/--no-store", help="Save to the predictions table"),
) -> None:
    """Price forecast for the next 1 and 7 market days, with 50/80/90% ranges."""
    import pandas as pd

    from govi.db import get_session
    from govi.forecast.data import load_panel, load_weather
    from govi.forecast.live import STALE_DAYS, forecast, load, series_for
    from govi.forecast.store import store
    saved = load(version)
    issue = pd.Timestamp(_date(date))
    with get_session() as s:
        panel, weather = load_panel(s), load_weather(s)
    try:
        series = series_for(panel, crop, market, variety)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    lag = saved.manifest["lag_days"]
    if issue - pd.Timedelta(days=lag) < saved.until:
        typer.echo(f"note: the model learned from prices up to {saved.until.date()}, after this "
                   f"date's cutoff; for an honest historical check train with --until.")
    elif (issue - saved.until).days > STALE_DAYS:
        typer.echo(f"warning: model trained on data up to {saved.until.date()}; "
                   f"run `govi train` to refresh it.")
    f = forecast(saved, panel, weather, issue, series)
    if f.empty:
        typer.echo(f"no price in the 14 days before {issue.date()} to forecast from")
        raise typer.Exit(1)
    for (c, v, m), g in f.groupby(["commodity", "variety", "market"], sort=False):
        r0 = g.iloc[0]
        label = f"{c}{f' ({v})' if v else ''} at {m}"
        typer.echo(f"\n{label}: last price Rs {r0['p0']:,.0f} on {r0['info_date']:%Y-%m-%d}")
        for r in g.itertuples():
            src = "model" if r.point_source == "model" else "last price"
            rng = "model" if r.range_source == "model" else "last price's recent errors"
            actual = "" if pd.isna(r.y) else f"  actual Rs {r.y:,.0f}"
            gap = "" if r.gap_ok else "  (long gap: market closed days)"
            typer.echo(f"  {r.target_date:%a %Y-%m-%d} (+{r.h} market day{'s' if r.h > 1 else ''}):"
                       f" Rs {r.point:,.0f}  50%: {r.lo50:,.0f}-{r.hi50:,.0f}"
                       f"  80%: {r.lo80:,.0f}-{r.hi80:,.0f}  90%: {r.lo90:,.0f}-{r.hi90:,.0f}"
                       f"  [{r.confidence}; point: {src}, range: {rng}]{actual}{gap}")
    if store_it:
        with get_session() as s:
            n = store(s, f.assign(method="govi"), run_id=f"live-{issue:%Y-%m-%d}",
                      run_kind="live", model_version=saved.manifest["version"], lag_days=lag)
        typer.echo(f"\nsaved {n} predictions")


@app.command("forecast-all")
def forecast_all(date: str = typer.Option("today", "--date", help="Issue date (YYYY-MM-DD)")):
    """Forecast every modelled series and save them for the bot (data/bot/forecasts.json)."""
    from govi.bot.service import write_forecasts
    snap = write_forecasts(_date(date))
    typer.echo(f"forecasts for {snap.issue_date} with model {snap.model_version}: "
               f"{len(snap.fresh)} of {len(snap.series)} series have a recent price")


@app.command("bot")
def bot_cmd() -> None:
    """Start the Telegram bot (long polling). Needs TELEGRAM_BOT_TOKEN in .env and the forecasts
    file from `govi forecast-all`."""
    from govi.bot.app import run
    from govi.bot.snapshot import FORECASTS_FILE
    from govi.config import settings
    token = settings.telegram_bot_token.get_secret_value().strip()
    if not token:
        typer.echo("TELEGRAM_BOT_TOKEN is empty: add it to .env", err=True)
        raise typer.Exit(1)
    if not FORECASTS_FILE.exists():
        typer.echo("no forecasts yet: run `govi forecast-all` first", err=True)
        raise typer.Exit(1)
    try:
        run(token)
    except RuntimeError as e:
        typer.echo(f"bot stopped: {e}", err=True)
        raise typer.Exit(1) from None


@app.command("tune")
def tune(lag: int = typer.Option(1, help="Days until prices are published"),
         out_dir: str = typer.Option("reports", "--out")) -> None:
    """Compare model sizes and conformal schemes on the 2022-24 dev period only."""
    import pandas as pd

    from govi.forecast.backtest import write_reports
    from govi.forecast.tune import tune as run_tune
    _, ex, X = _load_forecast_inputs(lag)
    tables = write_reports(run_tune(ex, X, lag), out_dir, f"tune_dev_lag{lag}")
    cols = ["h", "method", "mape", "coverage50", "coverage80", "coverage90", "width_pct90",
            "interval_score_pct90"]
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        typer.echo(tables["overall"][cols].round(2).to_string(index=False))


@app.command("compare")
def compare(pdf: Path, date: str) -> None:
    """Print raw PDF lines next to the parsed rows (for manual spot-checks)."""
    from govi.cbsl.compare import comparison_markdown
    typer.echo(comparison_markdown(pdf, _date(date)))
