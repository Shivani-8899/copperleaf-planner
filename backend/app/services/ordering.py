"""
Ingredient ordering: convert item forecasts into ingredient orders, and compare ordering policies.

Delivery schedule (business rule): trucks arrive Monday and Thursday with a 2-day lead time, so
orders are placed Saturday (for Monday, covering Mon-Wed) and Tuesday (for Thursday, covering Thu-Sun).

Policies compared on the holdout period, replayed day by day on TRUE demand:
  current_rule   : order up to 14-day average usage x (lead + cover days) x 1.10, rounded up to cases
  forecast_based : order = forecast usage for the cover days + safety stock - stock still good at arrival
                   safety stock = z x sqrt(sum of daily forecast error variance), z = 1.28 (about 90% service)
Stock is used first-in-first-out and thrown away when it reaches its shelf life.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

ORDER_DAYS = {5: 3, 1: 4}   # order weekday -> days the delivery must cover (Sat -> Mon-Wed, Tue -> Thu-Sun)
Z_SERVICE = 1.28            # default safety factor (about 90% cycle service)
# Safety factors chosen on the Sep-Nov 2026 backtest: high protection for fast movers, low for slow movers
# whose case size already over-covers demand (more stock there only spoils).
Z_FAST, Z_SLOW = 2.05, 0.5
FAST_TURNS = 3.0            # usage within shelf life / case size; at or above this an ingredient is a fast mover
CURRENT_RULE_BUFFER = 1.10


class Context:
    """Arrays shared by the simulation and the planner."""

    def __init__(self, f, start: date, end: date, pad_days: int = 10):
        self.items = list(f.menu["item_id"])
        self.ings = list(f.ingredients["ingredient_id"])
        self.locs = list(f.locations["location_id"])
        self.dates = pd.date_range(pd.Timestamp(start), pd.Timestamp(end) + timedelta(days=pad_days), freq="D")
        self.n_days = (pd.Timestamp(end) - pd.Timestamp(start)).days + 1
        self.ii = {k: n for n, k in enumerate(self.items)}
        self.gi = {k: n for n, k in enumerate(self.ings)}
        self.li = {k: n for n, k in enumerate(self.locs)}
        self.di = {d: n for n, d in enumerate(self.dates)}
        self.bom = np.zeros((len(self.items), len(self.ings)))
        for r in f.bom.itertuples():
            self.bom[self.ii[r.item_id], self.gi[r.ingredient_id]] = r.qty_per_item
        ing = f.ingredients.set_index("ingredient_id").loc[self.ings]
        self.lead = ing["lead_time_days"].to_numpy(int)
        self.shelf = ing["shelf_life_days"].to_numpy(int)
        self.case = ing["case_size"].to_numpy(float)
        self.cost = ing["unit_cost"].to_numpy(float)

    def cube(self, df: pd.DataFrame, col: str) -> np.ndarray:
        """date x location x item array from a long frame (0 where missing)."""
        a = np.zeros((len(self.dates), len(self.locs), len(self.items)))
        d = df[df["date"].isin(self.di.keys())]
        a[d["date"].map(self.di).to_numpy(), d["location_id"].map(self.li).to_numpy(),
          d["item_id"].map(self.ii).to_numpy()] = d[col].to_numpy(float)
        return a

    def initial_lots(self, inventory: pd.DataFrame, as_of: pd.Timestamp):
        """Stock on hand at close of `as_of`. Age is unknown, so assume half the shelf life remains."""
        snap = inventory[inventory["date"] == as_of].set_index(["location_id", "ingredient_id"])["on_hand_end"]
        lots = [[[] for _ in self.ings] for _ in self.locs]
        for l, loc in enumerate(self.locs):
            for g, ing in enumerate(self.ings):
                q = float(snap.get((loc, ing), 0.0))
                if q > 0:
                    lots[l][g].append([q, max(1, self.shelf[g] // 2)])   # expiry as a day index
        return lots

    def usage_history(self, inventory: pd.DataFrame, as_of: pd.Timestamp, days: int = 14) -> np.ndarray:
        h = inventory[(inventory["date"] > as_of - timedelta(days=days)) & (inventory["date"] <= as_of)]
        avg = h.groupby(["location_id", "ingredient_id"])["used"].sum() / days
        out = np.zeros((len(self.locs), len(self.ings)))
        for (loc, ing), v in avg.items():
            out[self.li[loc], self.gi[ing]] = v
        return out


def forecast_order(ctx: Context, fcube: np.ndarray, sigma: np.ndarray, lots_lg: list, l: int, g: int,
                   d: int, cover: int, scale: float = 1.0, z: float | None = None) -> dict:
    """Order quantity for one location x ingredient on order day index d.

    Projects existing stock forward day by day (first-in-first-out, a lot only counts while it is
    still within its shelf life), finds the forecast usage it cannot cover during the delivery's
    cover days, and adds safety stock. `scale` multiplies the forecast; `z` is the safety factor.
    """
    z = Z_SERVICE if z is None else z
    a = d + ctx.lead[g]
    bom_g = ctx.bom[:, g]
    daily = (fcube[d + 1:a + cover, l, :] @ bom_g) * scale            # forecast usage, day d+1 .. end of cover
    stock = sorted(([q, e] for q, e in lots_lg), key=lambda x: x[1])
    shortfall = 0.0
    for k, use in enumerate(daily):
        t = d + 1 + k
        stock = [lot for lot in stock if lot[1] > t]                   # spoiled lots are gone
        rem = use
        for lot in stock:
            take = min(lot[0], rem)
            lot[0] -= take
            rem -= take
            if rem <= 1e-9:
                break
        if t >= a:
            shortfall += rem
    end = a + cover - 1
    leftover = sum(q for q, e in stock if e > end + 1)
    need = float(daily[a - (d + 1):].sum())
    n_days = len(daily)
    var = float(((bom_g ** 2) * (sigma[l] ** 2)).sum() * n_days)
    ss = z * np.sqrt(var)
    raw = max(0.0, shortfall + ss - leftover)
    cases = int(np.ceil(raw / ctx.case[g] - 1e-9)) if raw > 0 else 0
    return {"need": need, "ss": ss, "projected": max(0.0, need - shortfall), "cases": cases,
            "qty": cases * ctx.case[g]}


def simulate(ctx: Context, demand: np.ndarray, policy: str, inventory: pd.DataFrame, start: date,
             fcube: np.ndarray | None = None, sigma: np.ndarray | None = None) -> dict:
    """Replay the period on true demand. Returns stockout, lost sales and waste measures."""
    L, G, I = len(ctx.locs), len(ctx.ings), len(ctx.items)
    as_of = pd.Timestamp(start) - timedelta(days=1)
    lots = ctx.initial_lots(inventory, as_of)
    hist = np.repeat(ctx.usage_history(inventory, as_of)[None], 14, axis=0)   # rolling 14-day usage window
    pipeline: dict[int, np.ndarray] = {}
    z_matrix = safety_factors(ctx, fcube) if fcube is not None else None
    scales = np.ones((L, G))
    stockout_rows = total_rows = 0
    lost = dem_total = waste_cost = purchase_cost = 0.0
    for d in range(ctx.n_days):
        dow = ctx.dates[d].dayofweek
        arr = pipeline.pop(d, None)
        if arr is not None:
            for l in range(L):
                for g in range(G):
                    if arr[l, g] > 0:
                        lots[l][g].append([arr[l, g], d + ctx.shelf[g]])
                        purchase_cost += arr[l, g] * ctx.cost[g]
        used_today = np.zeros((L, G))
        for l in range(L):
            dem = demand[d, l]
            avail = np.array([sum(q for q, _ in lots[l][g]) for g in range(G)])
            need = dem @ ctx.bom
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(need > 0, np.minimum(1, avail / need), 1)
            frac = np.array([ratio[ctx.bom[i] > 0].min() if (ctx.bom[i] > 0).any() else 1 for i in range(I)])
            sold = np.floor(dem * frac + 1e-9)
            rows = dem > 0
            total_rows += int(rows.sum())
            stockout_rows += int((sold < dem).sum())
            lost += float((dem - sold).sum())
            dem_total += float(dem.sum())
            used = sold @ ctx.bom
            used_today[l] = used
            for g in range(G):
                rem = used[g]
                for lot in lots[l][g]:
                    take = min(lot[0], rem)
                    lot[0] -= take
                    rem -= take
                    if rem <= 1e-9:
                        break
                keep = []
                for lot in lots[l][g]:
                    if lot[0] <= 1e-9:
                        continue
                    if lot[1] <= d + 1:
                        waste_cost += lot[0] * ctx.cost[g]
                    else:
                        keep.append(lot)
                lots[l][g] = keep
        hist = np.vstack([hist[1:], used_today[None]])
        if dow in ORDER_DAYS:
            cover = ORDER_DAYS[dow]
            order = np.zeros((L, G))
            on_order = sum(pipeline.values()) if pipeline else np.zeros((L, G))
            avg14 = hist.mean(axis=0)
            for l in range(L):
                for g in range(G):
                    if policy == "current_rule":
                        target = avg14[l, g] * (ctx.lead[g] + cover) * CURRENT_RULE_BUFFER
                        good = sum(q for q, e in lots[l][g] if e > d + ctx.lead[g] + 1)
                        q = max(0.0, target - good - on_order[l, g])
                        order[l, g] = np.ceil(q / ctx.case[g] - 1e-9) * ctx.case[g] if q > 0 else 0
                    else:
                        order[l, g] = forecast_order(ctx, fcube, sigma, lots[l][g], l, g, d, cover,
                                                     scale=scales[l, g], z=z_matrix[l, g])["qty"]
            for g in range(G):
                a = d + ctx.lead[g]
                pipeline.setdefault(a, np.zeros((L, G)))[:, g] += order[:, g]
    return {"policy": policy,
            "stockout_rate": stockout_rows / max(total_rows, 1),
            "lost_units_pct": lost / max(dem_total, 1e-9),
            "waste_cost": waste_cost, "purchase_cost": purchase_cost,
            "waste_pct_cost": waste_cost / max(purchase_cost, 1e-9)}


def safety_factors(ctx: Context, fcube: np.ndarray) -> np.ndarray:
    """Higher protection for fast movers; slow movers rely on the case-size overage (avoids spoilage)."""
    daily_use = fcube[:ctx.n_days].mean(axis=0) @ ctx.bom                 # L x G
    turns = daily_use * ctx.shelf[None, :] / ctx.case[None, :]
    return np.where(turns >= FAST_TURNS, Z_FAST, Z_SLOW)


def sigma_matrix(ctx: Context, resid: pd.Series) -> np.ndarray:
    s = np.ones((len(ctx.locs), len(ctx.items)))
    for (loc, item), v in resid.items():
        if loc in ctx.li and item in ctx.ii:
            s[ctx.li[loc], ctx.ii[item]] = v
    return s


def plan_orders(ctx: Context, fcube: np.ndarray, sigma: np.ndarray, inventory: pd.DataFrame,
                start: date, scales: np.ndarray | None = None) -> pd.DataFrame:
    """Forward order plan from the forecast: projects stock day by day and places orders on order days."""
    L, G = len(ctx.locs), len(ctx.ings)
    as_of = pd.Timestamp(start) - timedelta(days=1)
    lots = ctx.initial_lots(inventory, as_of)
    pipeline: dict[int, np.ndarray] = {}
    z_matrix = safety_factors(ctx, fcube)
    scales = np.ones((L, G)) if scales is None else scales
    rows = []
    for d in range(ctx.n_days):
        dow = ctx.dates[d].dayofweek
        arr = pipeline.pop(d, None)
        if arr is not None:
            for l in range(L):
                for g in range(G):
                    if arr[l, g] > 0:
                        lots[l][g].append([arr[l, g], d + ctx.shelf[g]])
        expected_use = (fcube[d] @ ctx.bom) * scales
        for l in range(L):
            for g in range(G):
                rem = expected_use[l, g]
                for lot in lots[l][g]:
                    take = min(lot[0], rem)
                    lot[0] -= take
                    rem -= take
                    if rem <= 1e-9:
                        break
                lots[l][g] = [lot for lot in lots[l][g] if lot[0] > 1e-9 and lot[1] > d + 1]
        if dow in ORDER_DAYS:
            cover = ORDER_DAYS[dow]
            for l in range(L):
                for g in range(G):
                    a = d + ctx.lead[g]
                    if a >= ctx.n_days:
                        continue
                    o = forecast_order(ctx, fcube, sigma, lots[l][g], l, g, d, cover,
                                       scale=scales[l, g], z=z_matrix[l, g])
                    if o["qty"] > 0:
                        pipeline.setdefault(a, np.zeros((L, G)))[l, g] += o["qty"]
                    rows.append({"order_date": ctx.dates[d].date(), "delivery_date": ctx.dates[a].date(),
                                 "location_id": ctx.locs[l], "ingredient_id": ctx.ings[g],
                                 "forecast_usage": round(o["need"], 2), "safety_stock": round(o["ss"], 2),
                                 "on_hand_est": round(o["projected"], 2), "order_qty": round(o["qty"], 2),
                                 "order_cases": o["cases"], "order_cost": round(o["qty"] * ctx.cost[g], 2)})
    return pd.DataFrame(rows)
