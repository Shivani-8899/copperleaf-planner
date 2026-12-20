# CLAUDE.md: context for Claude Code

## What this project is
Copperleaf Demand Planner: demand forecasting and ingredient ordering for a FICTIONAL 8-location pizza chain.
All data is synthetic. Never add real company, customer or employee data, and never put real data into prompts.

## Business rules (do not change without being asked)
- 8 locations (L01–L08), 16 menu items (I01–I16), 19 ingredients, one distributor.
- Deliveries arrive **Monday and Thursday**; lead time 2 days. Orders go in **Saturday** (covers Mon–Wed) and **Tuesday** (covers Thu–Sun).
- Holiday Combo (I11) is on the menu **Nov 1 – Dec 31** only. Lunch Combo (I16) sells **Mon–Thu, 11am–2pm** only. BOGO50 Large (I12) is an everyday deal, **max one per check**. GF Cauliflower Specialty (I14) launched **2026-06-01**.
- Busiest months: December, then March, then October/January/February. Slowest: July, August, September. Friday sales ≈ +50% vs Thursday; orders ≈ +62%.
- Stores are closed on Christmas Day.
- Stock is used first-in-first-out and thrown away at the end of its shelf life. Orders are whole cases.

## Modelling conventions
- Holdout / backtest: **2026-09-01 to 2026-11-30**. Never train on it. Forecasts for a date must come from a model trained at least 2 days earlier (order lead time).
- Train only on non-stockout days with a known `units_sold` (stockout days understate demand).
- Score against `validation.true_demand`, never use it as a training input.
- Baseline = mean of the same weekday at lags 7, 14, 21, 28 days of observed sales.
- Metrics: WAPE = Σ|F−A| / ΣA; bias = Σ(F−A) / ΣA; MAPE only at weekly item level where A > 0.
- Report results honestly, including where the tool is not better (for example, waste is about the same).

## AI summary rules
- Claude may only use numbers from `build_facts()`. Every summary goes through `verify()`; a failed check must be shown as failed, never hidden.

## Code conventions
- Python 3.12, FastAPI, SQLAlchemy Core with `text()` and bound parameters (never string-format user input into SQL).
- Reads use `db.read()` (replica with fallback); writes use `db.write()` (primary).
- Every data-changing or security action calls `audit()`.
- Errors: raise `AppError(status, code, message)` for expected failures with a message the user can act on.
  Never put stack traces, SQL or hostnames in responses; `app/errors.py` turns everything into
  `{"error": {code, message, request_id}}` and logs details with the request id. Add a test in `tests/test_errors.py`.
- Frontend: show failures with `errorBox(err, retry)`; never swallow errors silently.
- Frontend is plain JavaScript: build DOM with the `h()` helper and `textContent`, never `innerHTML` with data.
- Secrets come from environment variables only. `.env` is never committed.

## Commands
- Tests: `cd backend && TEST_DATABASE_URL=postgresql+psycopg://... pytest -q`
- Load data: `cd backend && python -m scripts.load_data --data-dir ../data --schema ../db/schema.sql`
- Run API: `cd backend && uvicorn app.main:app --reload`
- Full stack: `python tools/setup_env.py` once, then `docker compose up --build` → http://localhost:8088
- Check local setup: `python tools/doctor.py`
- Reset a password: `docker compose exec backend-1 python -m scripts.set_password <email>`
- Forecast from the command line: `cd backend && python -m scripts.run_forecast`
