"""
AI planner summary with a built-in fact check.

1. build_facts() pulls every number the note may use from the database (already rounded and formatted).
2. Claude writes a short weekly note using ONLY those facts.
3. verify() extracts every number and menu-item name in the note and rejects the note if any number is
   not in the facts or an item is mentioned that the facts do not contain.
Without an ANTHROPIC_API_KEY a deterministic template note is produced, so the app still works offline.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from sqlalchemy import text

from ..config import settings
from ..errors import AppError

SYSTEM_PROMPT = """You are a demand planning analyst at Copperleaf Pizza Co. (8 locations).
Write a weekly note for store managers and the supply planner.
Rules:
- Use ONLY the facts in the JSON you are given. Never invent, estimate or recompute numbers.
- Copy numbers exactly as written in the facts (same rounding, same units).
- Mention menu items and ingredients only if they appear in the facts.
- At most 180 words. Plain language, no jargon. Use short paragraphs or up to 5 bullets.
- Cover: how good the forecast is, what changed versus the current ordering rule, what to watch in the
  coming days, and what to order for the next delivery."""

NUMBER_RE = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?%?")
SMALL_COUNTS = {1.0, 2.0, 3.0}   # "top 3", "2 deliveries": counts written in prose


def pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f}%"


def build_facts(conn, run_id: int) -> dict:
    run = conn.execute(text("SELECT * FROM app.forecast_runs WHERE run_id=:r"), {"r": run_id}).mappings().first()
    m = conn.execute(text("SELECT * FROM app.forecast_metrics WHERE run_id=:r AND scope='overall' "
                          "AND grain='weekly_item'"), {"r": run_id}).mappings().first()
    sims = {r["policy"]: r for r in conn.execute(text(
        "SELECT * FROM app.simulation_results WHERE run_id=:r"), {"r": run_id}).mappings()}
    if run is None or m is None or not {"current_rule", "forecast_based"} <= sims.keys():
        raise AppError(409, "run_incomplete", f"Forecast run {run_id} has no complete results. Run a new forecast.")
    cur, new = sims["current_rule"], sims["forecast_based"]

    hs = run["horizon_start"]
    movers = conn.execute(text("""
        WITH nxt AS (
            SELECT item_id, SUM(forecast) / 7.0 AS per_day FROM app.forecasts
            WHERE run_id = :r AND date < :h7 GROUP BY item_id),
        lst AS (
            SELECT item_id, SUM(units_sold) / 28.0 AS per_day FROM planning.sales_daily
            WHERE date >= :h28 AND date < :hs GROUP BY item_id)
        SELECT m.item_name, ROUND(l.per_day::numeric, 1) AS last_28d, ROUND(n.per_day::numeric, 1) AS next_7d,
               ROUND(((n.per_day - l.per_day) / NULLIF(l.per_day, 0) * 100)::numeric, 0) AS change_pct
        FROM nxt n JOIN lst l USING (item_id) JOIN planning.menu_items m USING (item_id)
        ORDER BY ABS((n.per_day - l.per_day) / NULLIF(l.per_day, 0)) DESC NULLS LAST LIMIT 3"""),
        {"r": run_id, "hs": hs, "h7": hs + timedelta(days=7), "h28": hs - timedelta(days=28)}).mappings().all()

    nxt = conn.execute(text("SELECT MIN(delivery_date) FROM app.order_plans WHERE run_id=:r"), {"r": run_id}).scalar()
    order_total, top_ings = 0.0, []
    if nxt is not None:
        order_total = float(conn.execute(text("SELECT COALESCE(SUM(order_cost),0) FROM app.order_plans "
                                              "WHERE run_id=:r AND delivery_date=:d"), {"r": run_id, "d": nxt}).scalar())
        top_ings = conn.execute(text("""
            SELECT i.ingredient_name, SUM(o.order_cases)::int AS cases, ROUND(SUM(o.order_cost)::numeric, 0) AS cost
            FROM app.order_plans o JOIN planning.ingredients i USING (ingredient_id)
            WHERE o.run_id=:r AND o.delivery_date=:d GROUP BY i.ingredient_name ORDER BY 3 DESC LIMIT 3"""),
            {"r": run_id, "d": nxt}).mappings().all()

    def fmt_date(d: date) -> str:
        return f"{d.strftime('%a')} {d.strftime('%b')} {d.day}"

    return {
        "backtest_period": f"{fmt_date(run['holdout_start'])} to {fmt_date(run['holdout_end'])}, {run['holdout_end'].year}",
        "forecast_accuracy": {
            "weekly_error_model_wape": pct(float(m["wape_model"])),
            "weekly_error_current_baseline_wape": pct(float(m["wape_baseline"])),
            "error_reduction_vs_baseline": pct(1 - float(m["wape_model"]) / float(m["wape_baseline"]), 0),
            "model_bias": pct(float(m["bias_model"])),
        },
        "ordering_simulation_on_backtest": {
            "stockout_item_days_current_rule": pct(float(cur["stockout_rate"])),
            "stockout_item_days_forecast_plan": pct(float(new["stockout_rate"])),
            "lost_sales_current_rule": pct(float(cur["lost_units_pct"])),
            "lost_sales_forecast_plan": pct(float(new["lost_units_pct"])),
            "waste_share_of_purchases_current_rule": pct(float(cur["waste_pct_cost"])),
            "waste_share_of_purchases_forecast_plan": pct(float(new["waste_pct_cost"])),
        },
        "planning_horizon": f"{fmt_date(run['horizon_start'])} to {fmt_date(run['horizon_end'])}",
        "comparison_windows": {"recent_history_days": "28", "forecast_window_days": "7"},
        "biggest_demand_changes_next_7_days": [
            {"item": r["item_name"], "avg_units_per_day_last_28_days": f"{r['last_28d']}",
             "forecast_units_per_day_next_7_days": f"{r['next_7d']}", "change": f"{int(r['change_pct']):+d}%"}
            for r in movers],
        "next_delivery": {
            "date": fmt_date(nxt) if nxt else "none planned",
            "total_order_cost_all_locations": f"${order_total:,.0f}",
            "largest_items": [{"ingredient": r["ingredient_name"], "cases": f"{r['cases']}",
                               "cost": f"${float(r['cost']):,.0f}"} for r in top_ings],
        },
        "standing_rules": ["Deliveries arrive Monday and Thursday", "Lunch Combo runs Monday to Thursday",
                           "Holiday Combo is on the menu through December"],
    }


def template_summary(facts: dict) -> str:
    a, s, nd = facts["forecast_accuracy"], facts["ordering_simulation_on_backtest"], facts["next_delivery"]
    lines = [
        f"Forecast quality: over {facts['backtest_period']}, weekly forecast error was "
        f"{a['weekly_error_model_wape']} versus {a['weekly_error_current_baseline_wape']} for the current method "
        f"({a['error_reduction_vs_baseline']} lower).",
        f"Ordering: the forecast plan cut lost sales from {s['lost_sales_current_rule']} to "
        f"{s['lost_sales_forecast_plan']}, with waste at {s['waste_share_of_purchases_forecast_plan']} of purchases "
        f"versus {s['waste_share_of_purchases_current_rule']}.",
    ]
    if facts["biggest_demand_changes_next_7_days"]:
        movers = "; ".join(f"{m['item']} {m['change']}" for m in facts["biggest_demand_changes_next_7_days"])
        lines.append(f"Watch next week: {movers} versus the last 28 days.")
    if nd["largest_items"]:
        big = ", ".join(f"{i['ingredient']} ({i['cases']} cases)" for i in nd["largest_items"])
        lines.append(f"Next delivery {nd['date']}: {nd['total_order_cost_all_locations']} across all locations. "
                     f"Largest lines: {big}.")
    return "\n\n".join(lines)


def call_claude(facts: dict) -> str:
    """Call the Claude API. Known failures become AppErrors with a message an admin can act on."""
    import anthropic  # imported here so the app runs without the package configured

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=60.0, max_retries=2)
    try:
        msg = client.messages.create(
            model=settings.anthropic_model, max_tokens=700, system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": "Facts (JSON):\n" + json.dumps(facts, indent=2)}])
    except anthropic.AuthenticationError:
        raise AppError(502, "ai_auth_failed", "The Claude API key was rejected. Check ANTHROPIC_API_KEY.")
    except anthropic.PermissionDeniedError:
        raise AppError(502, "ai_permission_denied", "The Claude API key does not have access to this model.")
    except anthropic.NotFoundError:
        raise AppError(502, "ai_model_not_found",
                       f"Claude model '{settings.anthropic_model}' was not found. Check ANTHROPIC_MODEL.")
    except anthropic.RateLimitError:
        raise AppError(503, "ai_rate_limited", "The Claude API is rate limiting requests. Try again in a minute.")
    except anthropic.APITimeoutError:
        raise AppError(504, "ai_timeout", "The Claude API took too long to answer. Try again.")
    except anthropic.APIConnectionError:
        raise AppError(502, "ai_unreachable", "Could not reach the Claude API. Check the server's internet access.")
    except anthropic.APIStatusError as exc:
        raise AppError(502, "ai_error", f"The Claude API returned an error (HTTP {exc.status_code}). Try again.")
    text_out = "".join(block.text for block in msg.content if getattr(block, "type", "") == "text").strip()
    if not text_out:
        raise AppError(502, "ai_empty", "The Claude API returned an empty answer. Try again.")
    return text_out


def _numbers(s: str) -> list[float]:
    out = []
    for tok in NUMBER_RE.findall(s):
        try:
            out.append(float(tok.replace("$", "").replace(",", "").replace("%", "")))
        except ValueError:
            pass
    return out


def _flatten(obj) -> list[str]:
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _flatten(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _flatten(v)]
    return [str(obj)]


def verify(summary: str, facts: dict, menu_names: list[str], ingredient_names: list[str]) -> dict:
    facts_text = " | ".join(_flatten(facts))
    allowed = set(_numbers(facts_text)) | SMALL_COUNTS
    found = _numbers(summary)
    bad = [n for n in found if not any(abs(n - a) <= 0.051 for a in allowed)]
    mentioned_unknown = [name for name in menu_names + ingredient_names
                         if name.lower() in summary.lower() and name.lower() not in facts_text.lower()]
    return {"passed": not bad and not mentioned_unknown, "numbers_checked": len(found),
            "unmatched_numbers": bad, "unknown_names": mentioned_unknown}


def generate(conn, run_id: int) -> tuple[str, str, dict, dict]:
    """Returns (model_name, text, facts, check)."""
    facts = build_facts(conn, run_id)
    menu = [r[0] for r in conn.execute(text("SELECT item_name FROM planning.menu_items"))]
    ings = [r[0] for r in conn.execute(text("SELECT ingredient_name FROM planning.ingredients"))]
    if settings.anthropic_api_key:
        model_name = settings.anthropic_model
        summary = call_claude(facts)
    else:
        model_name, summary = "template (no API key set)", template_summary(facts)
    return model_name, summary, facts, verify(summary, facts, menu, ings)
