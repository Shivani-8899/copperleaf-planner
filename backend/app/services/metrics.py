"""Forecast accuracy measures. Kept as plain functions so they can be checked by hand in Excel."""
import numpy as np
import pandas as pd


def wape(actual, forecast) -> float:
    """Weighted absolute percentage error = sum|F - A| / sum A."""
    a, f = np.asarray(actual, float), np.asarray(forecast, float)
    denom = a.sum()
    return float(np.abs(f - a).sum() / denom) if denom > 0 else float("nan")


def mape(actual, forecast) -> float:
    """Mean absolute percentage error over periods with actual > 0 (undefined when actual = 0)."""
    a, f = np.asarray(actual, float), np.asarray(forecast, float)
    mask = a > 0
    return float(np.mean(np.abs(f[mask] - a[mask]) / a[mask])) if mask.any() else float("nan")


def bias(actual, forecast) -> float:
    """Forecast bias = sum(F - A) / sum A. Positive = over-forecast, negative = under-forecast."""
    a, f = np.asarray(actual, float), np.asarray(forecast, float)
    denom = a.sum()
    return float((f - a).sum() / denom) if denom > 0 else float("nan")


def scorecard(df: pd.DataFrame) -> list[dict]:
    """
    df columns: date, location_id, item_id, actual, baseline, forecast.
    Returns rows for scope = 'overall' and each item, at two grains:
      daily_item_location: every date x location x item
      weekly_item: summed over locations by ISO week (what planners review)
    """
    rows = []
    weekly = (df.assign(week=pd.to_datetime(df["date"]).dt.to_period("W-SUN"))
                .groupby(["week", "item_id"], as_index=False)[["actual", "baseline", "forecast"]].sum())
    for grain, frame in (("daily_item_location", df), ("weekly_item", weekly)):
        scopes = [("overall", frame)] + [(item, g) for item, g in frame.groupby("item_id")]
        for scope, g in scopes:
            wm, wb = wape(g["actual"], g["forecast"]), wape(g["actual"], g["baseline"])
            rows.append({
                "scope": scope, "grain": grain,
                "wape_model": wm, "wape_baseline": wb,
                "mape_model": mape(g["actual"], g["forecast"]) if grain == "weekly_item" else None,
                "mape_baseline": mape(g["actual"], g["baseline"]) if grain == "weekly_item" else None,
                "bias_model": bias(g["actual"], g["forecast"]), "bias_baseline": bias(g["actual"], g["baseline"]),
                "fva": wb - wm,
            })
    return rows
