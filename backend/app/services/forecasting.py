"""
Demand forecasting for Copperleaf menu items (the "SKUs").

Two forecasts are compared on a holdout period (Sep-Nov 2026) that is never used for training:
  * Baseline (seasonal naive): average of the same weekday over the previous 4 weeks of observed
    sales (lags 7, 14, 21, 28 days). It is what a planner could compute today.
  * Model: gradient boosting (Poisson loss) on information known in advance: weekday, season,
    holidays, game days, planned promotions, menu availability and price.
    Retrained every Saturday on all data up to the day before (rolling origin), and each date is
    forecast by a model trained at least 2 days earlier, matching the order lead time. No future data leaks.

Training excludes stockout days, because sales on those days understate true demand (censored demand).
Scoring uses validation.true_demand (true demand before stockouts).
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sqlalchemy import text

HOLDOUT_START = date(2026, 9, 1)
HOLDOUT_END = date(2026, 11, 30)
HORIZON_DAYS = 21
MODEL_NAME = "HistGradientBoosting (Poisson) vs seasonal naive"

FIXED_HOLIDAYS = {(12, 24): "Christmas Eve", (12, 25): "Christmas Day - closed", (12, 31): "New Year's Eve",
                  (1, 1): "New Year's Day", (7, 4): "Independence Day", (10, 31): "Halloween"}
# Feature set chosen on the backtest: adding a linear trend or a 90-day store-item level made the model
# less accurate and more biased, so the store-item level is learned from the item and location codes.
FEATURES = ["item_code", "location_code", "dow", "month", "doy_sin", "doy_cos", "holiday_code",
            "game_day", "promo_discount", "promo_active", "category_promo", "post_promo", "days_since_launch",
            "price"]
CATEGORICAL = ["item_code", "location_code", "holiday_code"]


@dataclass
class Frames:
    sales: pd.DataFrame
    calendar: pd.DataFrame
    promotions: pd.DataFrame
    menu: pd.DataFrame
    true_demand: pd.DataFrame
    bom: pd.DataFrame
    ingredients: pd.DataFrame
    inventory: pd.DataFrame
    locations: pd.DataFrame


def load_frames(conn) -> Frames:
    q = lambda sql: pd.read_sql(text(sql), conn)  # noqa: E731
    f = Frames(
        sales=q("SELECT date, location_id, item_id, units_sold, list_price, discount_pct, promo_id, stockout_flag "
                "FROM planning.sales_daily"),
        calendar=q("SELECT * FROM planning.calendar"),
        promotions=q("SELECT * FROM planning.promotions"),
        menu=q("SELECT * FROM planning.menu_items ORDER BY item_id"),
        true_demand=q("SELECT date, location_id, item_id, true_demand FROM validation.true_demand"),
        bom=q("SELECT item_id, ingredient_id, qty_per_item FROM planning.recipes_bom"),
        ingredients=q("SELECT * FROM planning.ingredients ORDER BY ingredient_id"),
        inventory=q("SELECT date, location_id, ingredient_id, used, on_hand_end FROM planning.inventory_daily "
                    "WHERE date >= DATE '2026-08-01'"),
        locations=q("SELECT location_id FROM planning.locations ORDER BY location_id"),
    )
    for df in (f.sales, f.calendar, f.true_demand, f.inventory):
        df["date"] = pd.to_datetime(df["date"])
    for c in ("start_date", "end_date"):
        f.promotions[c] = pd.to_datetime(f.promotions[c])
    f.menu["launch_date"] = pd.to_datetime(f.menu["launch_date"])
    for c in ("units_sold", "list_price", "discount_pct"):
        f.sales[c] = f.sales[c].astype(float)
    f.bom["qty_per_item"] = f.bom["qty_per_item"].astype(float)
    for c in ("unit_cost", "case_size"):
        f.ingredients[c] = f.ingredients[c].astype(float)
    for c in ("used", "on_hand_end"):
        f.inventory[c] = f.inventory[c].astype(float)
    return f


# ------------------------------------------------------------------ calendar and menu rules
def extend_calendar(cal: pd.DataFrame, until: date) -> pd.DataFrame:
    """Add future dates with rules known in advance (fixed holidays, Christmas closure)."""
    last = cal["date"].max()
    future = pd.date_range(last + timedelta(days=1), pd.Timestamp(until), freq="D")
    if len(future) == 0:
        return cal
    names = [FIXED_HOLIDAYS.get((d.month, d.day), "") for d in future]
    ext = pd.DataFrame({"date": future, "day_of_week": future.day_name(),
                        "store_open_flag": [n != "Christmas Day - closed" for n in names],
                        "holiday_flag": [n != "" for n in names], "holiday_name": names,
                        "game_day_flag": False, "weather_temp_f": np.nan, "rain_flag": False})
    return pd.concat([cal, ext], ignore_index=True)


def on_menu(item_id: str, d: pd.Timestamp, menu: pd.DataFrame) -> bool:
    row = menu.loc[menu["item_id"] == item_id].iloc[0]
    if pd.notna(row["launch_date"]) and d < row["launch_date"]:
        return False
    if item_id == "I11":                      # Holiday Combo: November and December
        return d.month in (11, 12)
    if item_id == "I16":                      # Lunch Combo: Monday to Thursday
        return d.dayofweek <= 3
    return True


def future_keys(f: Frames, start: date, end: date) -> pd.DataFrame:
    cal = extend_calendar(f.calendar, end)
    days = cal[(cal["date"] >= pd.Timestamp(start)) & (cal["date"] <= pd.Timestamp(end)) & cal["store_open_flag"]]
    rows = [(d, loc, it) for d in days["date"] for loc in f.locations["location_id"] for it in f.menu["item_id"]
            if on_menu(it, d, f.menu)]
    return pd.DataFrame(rows, columns=["date", "location_id", "item_id"])


# ------------------------------------------------------------------ features
def build_features(keys: pd.DataFrame, f: Frames, train_end: pd.Timestamp, history: pd.DataFrame) -> pd.DataFrame:
    df = keys.copy()
    cal = extend_calendar(f.calendar, df["date"].max().date())
    df = df.merge(cal[["date", "holiday_name", "game_day_flag"]], on="date", how="left")
    item_codes = {it: i for i, it in enumerate(f.menu["item_id"])}
    loc_codes = {loc: i for i, loc in enumerate(f.locations["location_id"])}
    hol_names = sorted(set(cal["holiday_name"].fillna("")))
    hol_codes = {h: i for i, h in enumerate(hol_names)}
    df["item_code"] = df["item_id"].map(item_codes)
    df["location_code"] = df["location_id"].map(loc_codes)
    df["holiday_code"] = df["holiday_name"].fillna("").map(hol_codes)
    df["game_day"] = df["game_day_flag"].fillna(False).astype(int)
    df["dow"] = df["date"].dt.dayofweek
    df["month"] = df["date"].dt.month
    doy = df["date"].dt.dayofyear
    df["doy_sin"], df["doy_cos"] = np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)
    df["trend"] = (df["date"] - pd.Timestamp("2024-12-01")).dt.days

    # Planned promotions (discount campaigns are known in advance)
    camp = f.promotions[f.promotions["promo_type"] == "Discount campaign"]
    cat = f.menu.set_index("item_id")["category"]
    df["promo_discount"] = 0.0
    df["category_promo"] = 0
    df["post_promo"] = 0
    for _, p in camp.iterrows():
        inwin = (df["date"] >= p["start_date"]) & (df["date"] <= p["end_date"])
        df.loc[inwin & (df["item_id"] == p["item_id"]), "promo_discount"] = float(p["discount_pct"])
        same_cat = df["item_id"].map(cat) == cat[p["item_id"]]
        df.loc[inwin & same_cat & (df["item_id"] != p["item_id"]), "category_promo"] = 1
        post = (df["date"] > p["end_date"]) & (df["date"] <= p["end_date"] + timedelta(days=7))
        df.loc[post & (df["item_id"] == p["item_id"]), "post_promo"] = 1
    df["promo_active"] = (df["promo_discount"] > 0).astype(int)

    launch = df["item_id"].map(f.menu.set_index("item_id")["launch_date"])
    df["days_since_launch"] = np.where(launch.notna(), (df["date"] - launch).dt.days.clip(0, 180), 180)

    # Price: last observed list price for the item up to the forecast date (future: last known)
    last_price = (history.sort_values("date").groupby("item_id")["list_price"].last())
    price_hist = history[["date", "item_id", "list_price"]].drop_duplicates(["date", "item_id"])
    df = df.merge(price_hist, on=["date", "item_id"], how="left")
    df["price"] = df["list_price"].fillna(df["item_id"].map(last_price))

    # Store-item level: mean daily sales over the last 90 days before the cutoff (non-stockout days)
    recent = history[(history["date"] > train_end - timedelta(days=90)) & (history["date"] <= train_end)
                     & ~history["stockout_flag"] & history["units_sold"].notna()]
    level = recent.groupby(["location_id", "item_id"])["units_sold"].mean().rename("level_90d")
    df = df.merge(level.reset_index(), on=["location_id", "item_id"], how="left")
    item_level = recent.groupby("item_id")["units_sold"].mean()
    df["level_90d"] = df["level_90d"].fillna(df["item_id"].map(item_level)).fillna(0)
    return df


def fit_model(f: Frames, train_end: pd.Timestamp) -> tuple[HistGradientBoostingRegressor, pd.DataFrame]:
    hist = f.sales[f.sales["date"] <= train_end]
    train = hist[hist["units_sold"].notna() & ~hist["stockout_flag"]]
    X = build_features(train[["date", "location_id", "item_id"]], f, train_end, hist)
    model = HistGradientBoostingRegressor(loss="poisson", learning_rate=0.06, max_iter=500, max_leaf_nodes=31,
                                          min_samples_leaf=40, l2_regularization=1.0,
                                          categorical_features=[FEATURES.index(c) for c in CATEGORICAL],
                                          random_state=42)
    model.fit(X[FEATURES], train["units_sold"].to_numpy())
    fitted = train[["date", "location_id", "item_id", "units_sold"]].copy()
    fitted["fitted"] = model.predict(X[FEATURES])
    return model, fitted


def predict(model, keys: pd.DataFrame, f: Frames, train_end: pd.Timestamp) -> np.ndarray:
    hist = f.sales[f.sales["date"] <= train_end]
    X = build_features(keys, f, train_end, hist)
    return np.clip(model.predict(X[FEATURES]), 0, None)


def rolling_forecast(f: Frames, keys: pd.DataFrame, start: date) -> tuple[np.ndarray, pd.DataFrame]:
    """Weekly retrained forecasts for `keys` (dates >= start). Returns forecasts and the last model's fit."""
    start_ts = pd.Timestamp(start)
    end_ts = keys["date"].max()
    saturdays = [d for d in pd.date_range(start_ts, end_ts, freq="D") if d.dayofweek == 5]
    origins = [start_ts] + [d for d in saturdays if d > start_ts]
    # forecast for date t comes from the latest origin <= t - 2 days (or the first origin)
    origin_of = keys["date"].map(lambda t: max([o for o in origins if o <= t - timedelta(days=2)] or [start_ts]))
    out = np.zeros(len(keys))
    fitted = None
    for o in sorted(origin_of.unique()):
        mask = (origin_of == o).to_numpy()
        model, fitted = fit_model(f, o - timedelta(days=1))
        out[mask] = predict(model, keys.loc[mask].reset_index(drop=True), f, o - timedelta(days=1))
    return out, fitted


def seasonal_naive(keys: pd.DataFrame, sales: pd.DataFrame) -> np.ndarray:
    """Mean of observed sales at lags 7, 14, 21, 28 days for the same store-item (same weekday)."""
    s = sales.set_index(["date", "location_id", "item_id"])["units_sold"]
    lags = []
    for k in (7, 14, 21, 28):
        idx = pd.MultiIndex.from_arrays([keys["date"] - timedelta(days=k), keys["location_id"], keys["item_id"]])
        lags.append(s.reindex(idx).to_numpy())
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        base = np.nanmean(np.vstack(lags), axis=0) if len(keys) else np.array([])
    # Fallback (no recent history, e.g. first weeks of a seasonal item): store-item mean of its last 30 selling days
    missing = np.isnan(base)
    if missing.any():
        fallback = (sales.dropna(subset=["units_sold"]).sort_values("date")
                         .groupby(["location_id", "item_id"]).tail(30)
                         .groupby(["location_id", "item_id"])["units_sold"].mean())
        fb = pd.MultiIndex.from_arrays([keys["location_id"], keys["item_id"]])
        base[missing] = fallback.reindex(fb).to_numpy()[missing]
    return np.nan_to_num(base, nan=0.0)


def residual_std(fitted: pd.DataFrame) -> pd.Series:
    """Daily forecast error spread per store-item, used for safety stock."""
    r = fitted.assign(err=fitted["units_sold"] - fitted["fitted"])
    return r.groupby(["location_id", "item_id"])["err"].std().fillna(1.0)
