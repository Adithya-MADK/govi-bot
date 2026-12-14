import numpy as np
import pandas as pd


def make_panel(days, crops=("Carrot",), market="Dambulla", price=None, start="2024-01-01"):
    """Synthetic cleaned panel: one row per (day, crop). days = day offsets from start."""
    price = price or (lambda d, c: 100.0 + d)
    t0 = pd.Timestamp(start)
    rows = [(t0 + pd.Timedelta(days=int(d)), market, c, "", price(d, c))
            for d in days for c in crops]
    df = pd.DataFrame(rows, columns=["date", "market", "commodity", "variety", "mid"])
    df["lo"], df["hi"] = df["mid"], df["mid"]
    return df


def random_panel(n_days=900, seed=0, markets=("Dambulla", "Meegoda"), crops=("Carrot", "Beans")):
    """Random-walk prices on most days, with some missing days, for property-style tests."""
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp("2022-01-01")
    rows = []
    for m in markets:
        for c in crops:
            lp = np.log(100) + np.cumsum(rng.normal(0, 0.05, n_days))
            for d in range(n_days):
                if rng.random() < 0.85:
                    rows.append((t0 + pd.Timedelta(days=d), m, c, "", float(np.exp(lp[d]))))
    df = pd.DataFrame(rows, columns=["date", "market", "commodity", "variety", "mid"])
    df["lo"], df["hi"] = df["mid"], df["mid"]
    return df


def random_weather(n_days=900, seed=0, locations=("Nuwara Eliya", "Dambulla Area")):
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp("2021-10-01")
    rows = [(loc, t0 + pd.Timedelta(days=d), float(rng.gamma(0.5, 10)), 25.0)
            for loc in locations for d in range(n_days + 120)]
    return pd.DataFrame(rows, columns=["location", "date", "rain_mm", "temp_mean_c"])
