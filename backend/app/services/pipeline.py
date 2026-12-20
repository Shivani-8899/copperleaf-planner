"""End-to-end planning run: backtest, scorecard, policy simulation, forward forecast and order plan."""
from __future__ import annotations

import logging
from datetime import timedelta

import pandas as pd
from sqlalchemy import text

from ..database import db
from . import forecasting as fc
from . import metrics
from . import ordering as od

log = logging.getLogger("copperleaf.pipeline")


def start_run(user_id: int | None) -> int:
    with db.write() as conn:
        return conn.execute(text(
            "INSERT INTO app.forecast_runs (created_by, status, model_name, train_end, holdout_start, holdout_end) "
            "VALUES (:u, 'running', :m, :te, :hs, :he) RETURNING run_id"),
            {"u": user_id, "m": fc.MODEL_NAME, "te": fc.HOLDOUT_START - timedelta(days=1),
             "hs": fc.HOLDOUT_START, "he": fc.HOLDOUT_END}).scalar_one()


def execute_run(run_id: int) -> None:
    try:
        _execute(run_id)
    except Exception as exc:  # noqa: BLE001 - record any failure on the run
        if isinstance(exc, DataProblem):
            log.error("Forecast run %s stopped: %s", run_id, exc)
            message = str(exc)
        else:
            log.exception("Forecast run %s failed", run_id)
            message = f"Unexpected error ({exc.__class__.__name__}). See the backend logs for run {run_id}."
        try:
            with db.write() as conn:
                conn.execute(text("UPDATE app.forecast_runs SET status='failed', finished_at=now(), "
                                  "error_message=:e WHERE run_id=:r"), {"e": message[:2000], "r": run_id})
        except Exception:  # noqa: BLE001 - database itself may be down; the log line above remains
            log.exception("Could not record failure of forecast run %s", run_id)


class DataProblem(ValueError):
    """The input data cannot support a forecast run. The message is shown to the admin."""


def validate_inputs(f: fc.Frames) -> None:
    problems = []
    if f.sales.empty:
        problems.append("no sales history is loaded (run the data loader)")
    elif f.sales["date"].max() < pd.Timestamp(fc.HOLDOUT_END):
        problems.append(f"sales history ends {f.sales['date'].max().date()}, before the backtest end {fc.HOLDOUT_END}")
    if f.true_demand.empty:
        problems.append("validation.true_demand is empty (needed to score the backtest)")
    if f.bom.empty:
        problems.append("no recipes (bill of materials) are loaded")
    missing_bom = set(f.menu["item_id"]) - set(f.bom["item_id"])
    if missing_bom:
        problems.append(f"menu items without a recipe: {', '.join(sorted(missing_bom))}")
    if f.inventory.empty:
        problems.append("no inventory history is loaded")
    if problems:
        raise DataProblem("Cannot run the forecast: " + "; ".join(problems) + ".")


def _execute(run_id: int) -> None:
    with db.read() as conn:
        f = fc.load_frames(conn)
    validate_inputs(f)

    # ---- 1. Backtest on the holdout (weekly retrained model vs seasonal naive), scored on true demand
    hs, he = pd.Timestamp(fc.HOLDOUT_START), pd.Timestamp(fc.HOLDOUT_END)
    ctx = od.Context(f, fc.HOLDOUT_START, fc.HOLDOUT_END)
    keys = f.sales[(f.sales["date"] >= hs) & (f.sales["date"] <= he)][["date", "location_id", "item_id"]]
    keys = keys.reset_index(drop=True)
    pad = fc.future_keys(f, fc.HOLDOUT_END + timedelta(days=1), ctx.dates[-1].date())
    all_keys = pd.concat([keys, pad], ignore_index=True)
    all_keys["forecast"], fitted = fc.rolling_forecast(f, all_keys, fc.HOLDOUT_START)

    bt = all_keys.iloc[:len(keys)].copy()
    bt["baseline"] = fc.seasonal_naive(keys, f.sales)
    bt = bt.merge(f.true_demand, on=["date", "location_id", "item_id"], how="left")
    bt = bt.merge(f.sales[["date", "location_id", "item_id", "units_sold"]], on=["date", "location_id", "item_id"],
                  how="left").rename(columns={"true_demand": "actual"})
    score = metrics.scorecard(bt.dropna(subset=["actual"]))

    # ---- 2. Replay both ordering policies on true demand
    fcube = ctx.cube(all_keys, "forecast")
    demand = ctx.cube(f.true_demand.rename(columns={"true_demand": "v"}), "v")
    demand[ctx.n_days:] = 0
    sigma = od.sigma_matrix(ctx, fc.residual_std(fitted))
    sims = [od.simulate(ctx, demand, p, f.inventory, fc.HOLDOUT_START, fcube, sigma)
            for p in ("current_rule", "forecast_based")]

    # ---- 3. Forward forecast and order plan from the latest data
    last = f.sales["date"].max()
    h_start, h_end = (last + timedelta(days=1)).date(), (last + timedelta(days=fc.HORIZON_DAYS)).date()
    model, fitted_all = fc.fit_model(f, last)
    ctx2 = od.Context(f, h_start, h_end)
    fkeys = fc.future_keys(f, h_start, ctx2.dates[-1].date())
    fkeys["forecast"] = fc.predict(model, fkeys, f, last)
    plan = od.plan_orders(ctx2, ctx2.cube(fkeys, "forecast"), od.sigma_matrix(ctx2, fc.residual_std(fitted_all)),
                          f.inventory, h_start)
    fwd = fkeys[fkeys["date"] <= pd.Timestamp(h_end)]

    # ---- 4. Save
    with db.write() as conn:
        conn.execute(text("INSERT INTO app.backtest_forecasts (run_id, date, location_id, item_id, actual, "
                          "units_sold, baseline, forecast) VALUES (:r, :date, :location_id, :item_id, :actual, "
                          ":units_sold, :baseline, :forecast)"),
                     [_clean(dict(row, r=run_id)) for row in bt.round(3).to_dict("records")])
        conn.execute(text("INSERT INTO app.forecasts (run_id, date, location_id, item_id, forecast) "
                          "VALUES (:r, :date, :location_id, :item_id, :forecast)"),
                     [_clean(dict(row, r=run_id)) for row in fwd.round(3).to_dict("records")])
        conn.execute(text("INSERT INTO app.forecast_metrics (run_id, scope, grain, wape_model, wape_baseline, "
                          "mape_model, mape_baseline, bias_model, bias_baseline, fva) VALUES (:r, :scope, :grain, "
                          ":wape_model, :wape_baseline, :mape_model, :mape_baseline, :bias_model, :bias_baseline, :fva)"),
                     [_clean(dict(row, r=run_id)) for row in score])
        conn.execute(text("INSERT INTO app.simulation_results (run_id, policy, stockout_rate, lost_units_pct, "
                          "waste_cost, purchase_cost, waste_pct_cost) VALUES (:r, :policy, :stockout_rate, "
                          ":lost_units_pct, :waste_cost, :purchase_cost, :waste_pct_cost)"),
                     [{k: (float(v) if k != "policy" else v) for k, v in s.items()} | {"r": run_id} for s in sims])
        if len(plan):
            conn.execute(text("INSERT INTO app.order_plans (run_id, order_date, delivery_date, location_id, "
                              "ingredient_id, forecast_usage, safety_stock, on_hand_est, order_qty, order_cases, "
                              "order_cost) VALUES (:r, :order_date, :delivery_date, :location_id, :ingredient_id, "
                              ":forecast_usage, :safety_stock, :on_hand_est, :order_qty, :order_cases, :order_cost)"),
                         [dict(row, r=run_id) for row in plan.to_dict("records")])
        conn.execute(text("UPDATE app.forecast_runs SET status='succeeded', finished_at=now(), horizon_start=:hs, "
                          "horizon_end=:he WHERE run_id=:r"), {"hs": h_start, "he": h_end, "r": run_id})
    log.info("Forecast run %s succeeded", run_id)


def _clean(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, pd.Timestamp):
            v = v.date()
        elif isinstance(v, float) and v != v:   # NaN -> NULL
            v = None
        out[k] = v
    return out
