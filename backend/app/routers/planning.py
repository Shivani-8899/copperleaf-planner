"""Read endpoints for dashboards, plus admin actions to run forecasts and AI summaries."""
import json
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import text

from ..audit import audit
from ..database import db
from ..security import current_user, require_admin
from ..services import ai_summary, pipeline

router = APIRouter(prefix="/api", tags=["planning"])


def _latest_run(conn) -> int:
    rid = conn.execute(text("SELECT MAX(run_id) FROM app.forecast_runs WHERE status='succeeded'")).scalar()
    if rid is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No successful forecast run yet. An admin can start one.")
    return rid


def _rows(conn, sql: str, **params) -> list[dict]:
    return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]


# ---------------------------------------------------------------- reference data
@router.get("/locations")
def locations(user: dict = Depends(current_user)):
    with db.read() as conn:
        return _rows(conn, "SELECT location_id, location_name FROM planning.locations ORDER BY location_id")


@router.get("/items")
def items(user: dict = Depends(current_user)):
    with db.read() as conn:
        return _rows(conn, "SELECT item_id, item_name, category, list_price, launch_date, seasonal_window "
                           "FROM planning.menu_items ORDER BY item_id")


@router.get("/ingredients")
def ingredients(user: dict = Depends(current_user)):
    with db.read() as conn:
        return _rows(conn, "SELECT * FROM planning.ingredients ORDER BY ingredient_id")


# ---------------------------------------------------------------- history
@router.get("/sales/weekly")
def weekly_sales(item_id: str | None = None, user: dict = Depends(current_user)):
    with db.read() as conn:
        return _rows(conn, """
            SELECT date_trunc('week', date)::date AS week_start, SUM(units_sold) AS units_sold,
                   SUM(net_sales) AS net_sales, COUNT(DISTINCT date) AS days_in_data
            FROM planning.sales_daily WHERE (CAST(:i AS text) IS NULL OR item_id = :i)
            GROUP BY 1 ORDER BY 1""", i=item_id)


@router.get("/stockouts/by-weekday")
def stockouts_by_weekday(user: dict = Depends(current_user)):
    with db.read() as conn:
        return _rows(conn, "SELECT * FROM planning.v_stockouts_by_weekday")


# ---------------------------------------------------------------- runs and results
@router.get("/runs")
def runs(user: dict = Depends(current_user)):
    with db.read() as conn:
        return _rows(conn, "SELECT r.*, u.email AS created_by_email FROM app.forecast_runs r "
                           "LEFT JOIN app.users u ON u.user_id = r.created_by ORDER BY run_id DESC LIMIT 20")


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def start_run(background: BackgroundTasks, admin: dict = Depends(require_admin)):
    with db.read() as conn:
        busy = conn.execute(text("SELECT COUNT(*) FROM app.forecast_runs WHERE status='running' "
                                 "AND created_at > now() - interval '30 minutes'")).scalar_one()
    if busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "A forecast run is already in progress")
    run_id = pipeline.start_run(admin["user_id"])
    background.add_task(pipeline.execute_run, run_id)
    audit(admin["user_id"], "forecast_run_started", run_id=run_id)
    return {"run_id": run_id, "status": "running"}


@router.get("/scorecard")
def scorecard(run_id: int | None = None, user: dict = Depends(current_user)):
    with db.read() as conn:
        rid = run_id or _latest_run(conn)
        rows = _rows(conn, """
            SELECT f.*, m.item_name FROM app.forecast_metrics f
            LEFT JOIN planning.menu_items m ON m.item_id = f.scope
            WHERE run_id = :r ORDER BY grain, scope""", r=rid)
        sims = _rows(conn, "SELECT * FROM app.simulation_results WHERE run_id=:r", r=rid)
        run = _rows(conn, "SELECT * FROM app.forecast_runs WHERE run_id=:r", r=rid)[0]
    return {"run": run, "metrics": rows, "simulation": sims}


def _check_item(conn, item_id: str | None) -> None:
    if item_id and conn.execute(text("SELECT 1 FROM planning.menu_items WHERE item_id=:i"), {"i": item_id}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown menu item: {item_id}")


def _check_location(conn, location_id: str | None) -> None:
    if location_id and conn.execute(text("SELECT 1 FROM planning.locations WHERE location_id=:l"),
                                    {"l": location_id}).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown location: {location_id}")


@router.get("/backtest")
def backtest(item_id: str, location_id: str | None = None, run_id: int | None = None,
             user: dict = Depends(current_user)):
    with db.read() as conn:
        _check_item(conn, item_id)
        _check_location(conn, location_id)
        rid = run_id or _latest_run(conn)
        return _rows(conn, """
            SELECT date, SUM(actual) AS actual, SUM(units_sold) AS units_sold,
                   SUM(baseline) AS baseline, SUM(forecast) AS forecast
            FROM app.backtest_forecasts
            WHERE run_id = :r AND item_id = :i AND (CAST(:l AS text) IS NULL OR location_id = :l)
            GROUP BY date ORDER BY date""", r=rid, i=item_id, l=location_id)


@router.get("/forecast")
def forecast(item_id: str | None = None, location_id: str | None = None, run_id: int | None = None,
             user: dict = Depends(current_user)):
    with db.read() as conn:
        _check_item(conn, item_id)
        _check_location(conn, location_id)
        rid = run_id or _latest_run(conn)
        return _rows(conn, """
            SELECT date, SUM(forecast) AS forecast FROM app.forecasts
            WHERE run_id = :r AND (CAST(:i AS text) IS NULL OR item_id = :i)
              AND (CAST(:l AS text) IS NULL OR location_id = :l)
            GROUP BY date ORDER BY date""", r=rid, i=item_id, l=location_id)


@router.get("/order-plan")
def order_plan(location_id: str | None = None, delivery_date: date | None = None, run_id: int | None = None,
               user: dict = Depends(current_user)):
    with db.read() as conn:
        rid = run_id or _latest_run(conn)
        return _rows(conn, """
            SELECT o.*, i.ingredient_name, i.unit, i.case_size FROM app.order_plans o
            JOIN planning.ingredients i USING (ingredient_id)
            WHERE run_id = :r AND (CAST(:l AS text) IS NULL OR location_id = :l)
              AND (CAST(:d AS date) IS NULL OR delivery_date = :d)
            ORDER BY delivery_date, location_id, ingredient_id""", r=rid, l=location_id, d=delivery_date)


# ---------------------------------------------------------------- AI summary
@router.get("/summaries/latest")
def latest_summary(user: dict = Depends(current_user)):
    with db.read() as conn:
        rows = _rows(conn, "SELECT * FROM app.ai_summaries ORDER BY summary_id DESC LIMIT 1")
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No summary yet")
    return rows[0]


@router.post("/summaries", status_code=status.HTTP_201_CREATED)
def create_summary(admin: dict = Depends(require_admin)):
    with db.read() as conn:
        rid = _latest_run(conn)
        model_name, summary, facts, check = ai_summary.generate(conn, rid)   # AppErrors carry clear messages
    with db.write() as conn:
        sid = conn.execute(text("""
            INSERT INTO app.ai_summaries (run_id, created_by, model_name, summary_text, facts, check_passed,
                                          check_details)
            VALUES (:r, :u, :m, :t, CAST(:f AS jsonb), :p, CAST(:c AS jsonb)) RETURNING summary_id"""),
            {"r": rid, "u": admin["user_id"], "m": model_name, "t": summary, "f": json.dumps(facts),
             "p": check["passed"], "c": json.dumps(check)}).scalar_one()
    audit(admin["user_id"], "ai_summary_created", summary_id=sid, check_passed=check["passed"])
    return {"summary_id": sid, "model_name": model_name, "summary_text": summary, "check": check}
