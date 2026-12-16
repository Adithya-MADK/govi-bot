"""Walk-forward folds with purging.

At the start F of each fold (every 3 months) we pretend it is day F:
- known:  rows whose target price was already published on F (target_date <= F - lag).
- cal:    known rows issued in the 365 days before F. Used to calibrate intervals.
- train:  rows whose target date is before the calibration window starts, so no training
          label falls inside the calibration window ("purging").
- test:   rows issued in [F, next fold start). Scored, never used for fitting.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

CAL_DAYS = 365
STEP_MONTHS = 3
DEV_START, DEV_END = pd.Timestamp("2022-01-01"), pd.Timestamp("2024-12-31")


@dataclass(frozen=True)
class Fold:
    test_start: pd.Timestamp
    test_end: pd.Timestamp  # inclusive
    lag_days: int

    @property
    def known_until(self) -> pd.Timestamp:
        return self.test_start - pd.Timedelta(days=self.lag_days)

    @property
    def cal_start(self) -> pd.Timestamp:
        return self.test_start - pd.Timedelta(days=CAL_DAYS)

    def known(self, ex: pd.DataFrame) -> pd.Series:
        return ex["target_date"] <= self.known_until

    def train(self, ex: pd.DataFrame) -> pd.Series:
        return ex["target_date"] < self.cal_start

    def cal(self, ex: pd.DataFrame) -> pd.Series:
        return self.known(ex) & (ex["issue_date"] >= self.cal_start)

    def test(self, ex: pd.DataFrame) -> pd.Series:
        return (ex["issue_date"] >= self.test_start) & (ex["issue_date"] <= self.test_end)


def walk_forward(start: pd.Timestamp, end: pd.Timestamp, lag_days: int,
                 step_months: int = STEP_MONTHS) -> list[Fold]:
    folds = []
    f = pd.Timestamp(start)
    while f <= end:
        nxt = f + pd.DateOffset(months=step_months)
        folds.append(Fold(f, min(nxt - pd.Timedelta(days=1), pd.Timestamp(end)), lag_days))
        f = nxt
    return folds
