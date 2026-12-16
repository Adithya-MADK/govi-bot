import pandas as pd

from govi.forecast.data import TEST_START
from govi.forecast.examples import build_examples
from govi.forecast.splits import walk_forward
from tests.forecast_helpers import random_panel


def test_folds_are_quarterly_contiguous_and_end_at_the_last_day():
    folds = walk_forward(TEST_START, pd.Timestamp("2026-12-11"), lag_days=1)
    assert folds[0].test_start == pd.Timestamp("2025-01-01")
    assert [f.test_start.month for f in folds[:4]] == [1, 4, 7, 10]
    for a, b in zip(folds, folds[1:], strict=False):
        assert a.test_end + pd.Timedelta(days=1) == b.test_start
    assert folds[-1].test_end == pd.Timestamp("2026-12-11")


def test_train_cal_test_are_disjoint_and_labels_are_known_in_time():
    panel = random_panel(n_days=1000)
    ex = build_examples(panel, lag_days=1)
    for f in walk_forward(pd.Timestamp("2024-01-01"), pd.Timestamp("2024-09-26"), lag_days=1):
        tr, ca, te = f.train(ex), f.cal(ex), f.test(ex)
        assert te.any() and ca.any() and tr.any()
        assert not (tr & ca).any() and not (tr & te).any() and not (ca & te).any()
        # purging: no training label inside the calibration window
        assert (ex.loc[tr, "target_date"] < f.cal_start).all()
        # every label used for fitting or calibrating was published before the fold starts
        assert (ex.loc[tr | ca, "target_date"] <= f.test_start - pd.Timedelta(days=1)).all()
        assert ex.loc[te, "issue_date"].between(f.test_start, f.test_end).all()
