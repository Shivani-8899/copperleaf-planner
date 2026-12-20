-- Copperleaf Pizza Co. demand planning: PostgreSQL schema
-- Fictional company, synthetic data. Safe to re-run: drops and recreates all objects.

BEGIN;

DROP SCHEMA IF EXISTS app CASCADE;
DROP SCHEMA IF EXISTS planning CASCADE;
DROP SCHEMA IF EXISTS validation CASCADE;

CREATE SCHEMA planning;    -- business data loaded from the source systems (CSV extracts here)
CREATE SCHEMA app;         -- application data: users, forecast runs, results, AI summaries, audit
CREATE SCHEMA validation;  -- true demand answer key, used only to score forecasts

-- ---------------------------------------------------------------- master data
CREATE TABLE planning.locations (
    location_id   TEXT PRIMARY KEY,
    location_name TEXT NOT NULL
);

CREATE TABLE planning.menu_items (
    item_id         TEXT PRIMARY KEY,
    item_name       TEXT NOT NULL,
    category        TEXT NOT NULL,
    list_price      NUMERIC(8,2) NOT NULL CHECK (list_price > 0),
    launch_date     DATE,
    seasonal_window TEXT
);

CREATE TABLE planning.ingredients (
    ingredient_id   TEXT PRIMARY KEY,
    ingredient_name TEXT NOT NULL,
    unit            TEXT NOT NULL,
    unit_cost       NUMERIC(8,2) NOT NULL CHECK (unit_cost >= 0),
    supplier        TEXT NOT NULL,
    lead_time_days  INT NOT NULL CHECK (lead_time_days >= 0),
    shelf_life_days INT NOT NULL CHECK (shelf_life_days > 0),
    case_size       NUMERIC(8,2) NOT NULL CHECK (case_size > 0)
);

CREATE TABLE planning.recipes_bom (
    item_id       TEXT NOT NULL REFERENCES planning.menu_items(item_id),
    ingredient_id TEXT NOT NULL REFERENCES planning.ingredients(ingredient_id),
    qty_per_item  NUMERIC(8,3) NOT NULL CHECK (qty_per_item > 0),
    unit          TEXT NOT NULL,
    PRIMARY KEY (item_id, ingredient_id)
);

CREATE TABLE planning.promotions (
    promo_id     TEXT PRIMARY KEY,
    promo_name   TEXT NOT NULL,
    start_date   DATE NOT NULL,
    end_date     DATE NOT NULL,
    item_id      TEXT NOT NULL REFERENCES planning.menu_items(item_id),
    discount_pct NUMERIC(5,2) NOT NULL DEFAULT 0,
    promo_type   TEXT NOT NULL,
    CHECK (end_date >= start_date)
);

CREATE TABLE planning.calendar (
    date            DATE PRIMARY KEY,
    day_of_week     TEXT NOT NULL,
    store_open_flag BOOLEAN NOT NULL,
    holiday_flag    BOOLEAN NOT NULL,
    holiday_name    TEXT,
    game_day_flag   BOOLEAN NOT NULL,
    weather_temp_f  INT,
    rain_flag       BOOLEAN NOT NULL
);

-- ---------------------------------------------------------------- transactions
CREATE TABLE planning.sales_daily (
    date          DATE NOT NULL REFERENCES planning.calendar(date),
    location_id   TEXT NOT NULL REFERENCES planning.locations(location_id),
    item_id       TEXT NOT NULL REFERENCES planning.menu_items(item_id),
    units_sold    NUMERIC(10,2),            -- NULL = POS sync gap (about 0.7% of rows)
    list_price    NUMERIC(8,2) NOT NULL,
    discount_pct  NUMERIC(5,2) NOT NULL DEFAULT 0,
    net_price     NUMERIC(8,2) NOT NULL,
    promo_id      TEXT REFERENCES planning.promotions(promo_id),
    stockout_flag BOOLEAN NOT NULL DEFAULT FALSE,
    net_sales     NUMERIC(12,2),
    PRIMARY KEY (date, location_id, item_id)
);
CREATE INDEX ix_sales_item_date ON planning.sales_daily (item_id, date);
CREATE INDEX ix_sales_location_date ON planning.sales_daily (location_id, date);

CREATE TABLE planning.location_daily (
    date        DATE NOT NULL REFERENCES planning.calendar(date),
    location_id TEXT NOT NULL REFERENCES planning.locations(location_id),
    orders      INT NOT NULL,
    guests      INT NOT NULL,
    items_sold  NUMERIC(10,2) NOT NULL,
    net_sales   NUMERIC(12,2) NOT NULL,
    avg_check   NUMERIC(8,2),
    PRIMARY KEY (date, location_id)
);

CREATE TABLE planning.inventory_daily (
    date             DATE NOT NULL REFERENCES planning.calendar(date),
    location_id      TEXT NOT NULL REFERENCES planning.locations(location_id),
    ingredient_id    TEXT NOT NULL REFERENCES planning.ingredients(ingredient_id),
    on_hand_start    NUMERIC(12,2) NOT NULL,
    received         NUMERIC(12,2) NOT NULL,
    used             NUMERIC(12,2) NOT NULL,
    waste            NUMERIC(12,2) NOT NULL,
    on_hand_end      NUMERIC(12,2) NOT NULL,
    order_placed_qty NUMERIC(12,2) NOT NULL,
    balance_check    NUMERIC(12,2),
    PRIMARY KEY (date, location_id, ingredient_id)
);
CREATE INDEX ix_inventory_ingredient_date ON planning.inventory_daily (ingredient_id, date);

CREATE TABLE validation.true_demand (
    date             DATE NOT NULL,
    location_id      TEXT NOT NULL REFERENCES planning.locations(location_id),
    item_id          TEXT NOT NULL REFERENCES planning.menu_items(item_id),
    true_demand      INT NOT NULL,
    units_sold       INT NOT NULL,
    lost_sales_units INT NOT NULL,
    PRIMARY KEY (date, location_id, item_id)
);

-- ---------------------------------------------------------------- application
CREATE TABLE app.users (
    user_id         SERIAL PRIMARY KEY,
    email           TEXT NOT NULL UNIQUE,
    full_name       TEXT NOT NULL,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    failed_attempts INT NOT NULL DEFAULT 0,
    locked_until    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at   TIMESTAMPTZ
);

CREATE TABLE app.forecast_runs (
    run_id        SERIAL PRIMARY KEY,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by    INT REFERENCES app.users(user_id),
    status        TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    model_name    TEXT NOT NULL,
    train_end     DATE NOT NULL,
    holdout_start DATE NOT NULL,
    holdout_end   DATE NOT NULL,
    horizon_start DATE,
    horizon_end   DATE,
    finished_at   TIMESTAMPTZ,
    error_message TEXT
);

-- Backtest forecasts on the holdout period (scored against true demand)
CREATE TABLE app.backtest_forecasts (
    run_id      INT NOT NULL REFERENCES app.forecast_runs(run_id) ON DELETE CASCADE,
    date        DATE NOT NULL,
    location_id TEXT NOT NULL REFERENCES planning.locations(location_id),
    item_id     TEXT NOT NULL REFERENCES planning.menu_items(item_id),
    actual      NUMERIC(10,2),     -- true demand
    units_sold  NUMERIC(10,2),     -- observed sales (censored by stockouts)
    baseline    NUMERIC(10,2) NOT NULL,
    forecast    NUMERIC(10,2) NOT NULL,
    PRIMARY KEY (run_id, date, location_id, item_id)
);

-- Forward forecasts for the planning horizon
CREATE TABLE app.forecasts (
    run_id      INT NOT NULL REFERENCES app.forecast_runs(run_id) ON DELETE CASCADE,
    date        DATE NOT NULL,
    location_id TEXT NOT NULL REFERENCES planning.locations(location_id),
    item_id     TEXT NOT NULL REFERENCES planning.menu_items(item_id),
    forecast    NUMERIC(10,2) NOT NULL,
    PRIMARY KEY (run_id, date, location_id, item_id)
);

CREATE TABLE app.forecast_metrics (
    run_id        INT NOT NULL REFERENCES app.forecast_runs(run_id) ON DELETE CASCADE,
    scope         TEXT NOT NULL,      -- 'overall' or an item_id
    grain         TEXT NOT NULL,      -- 'daily_item_location' or 'weekly_item'
    wape_model    NUMERIC(8,4),
    wape_baseline NUMERIC(8,4),
    mape_model    NUMERIC(8,4),
    mape_baseline NUMERIC(8,4),
    bias_model    NUMERIC(8,4),
    bias_baseline NUMERIC(8,4),
    fva           NUMERIC(8,4),       -- forecast value added = wape_baseline - wape_model
    PRIMARY KEY (run_id, scope, grain)
);

CREATE TABLE app.order_plans (
    run_id          INT NOT NULL REFERENCES app.forecast_runs(run_id) ON DELETE CASCADE,
    order_date      DATE NOT NULL,
    delivery_date   DATE NOT NULL,
    location_id     TEXT NOT NULL REFERENCES planning.locations(location_id),
    ingredient_id   TEXT NOT NULL REFERENCES planning.ingredients(ingredient_id),
    forecast_usage  NUMERIC(12,2) NOT NULL,
    safety_stock    NUMERIC(12,2) NOT NULL,
    on_hand_est     NUMERIC(12,2) NOT NULL,
    order_qty       NUMERIC(12,2) NOT NULL,
    order_cases     INT NOT NULL,
    order_cost      NUMERIC(12,2) NOT NULL,
    PRIMARY KEY (run_id, delivery_date, location_id, ingredient_id)
);

CREATE TABLE app.simulation_results (
    run_id          INT NOT NULL REFERENCES app.forecast_runs(run_id) ON DELETE CASCADE,
    policy          TEXT NOT NULL,    -- 'current_rule' or 'forecast_based'
    stockout_rate   NUMERIC(8,4) NOT NULL,   -- share of item-days with unmet demand
    lost_units_pct  NUMERIC(8,4) NOT NULL,   -- unmet demand / total demand
    waste_cost      NUMERIC(12,2) NOT NULL,
    purchase_cost   NUMERIC(12,2) NOT NULL,
    waste_pct_cost  NUMERIC(8,4) NOT NULL,
    PRIMARY KEY (run_id, policy)
);

CREATE TABLE app.ai_summaries (
    summary_id    SERIAL PRIMARY KEY,
    run_id        INT NOT NULL REFERENCES app.forecast_runs(run_id) ON DELETE CASCADE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by    INT REFERENCES app.users(user_id),
    model_name    TEXT NOT NULL,
    summary_text  TEXT NOT NULL,
    facts         JSONB NOT NULL,
    check_passed  BOOLEAN NOT NULL,
    check_details JSONB NOT NULL
);

CREATE TABLE app.audit_log (
    audit_id   BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id    INT REFERENCES app.users(user_id),
    action     TEXT NOT NULL,
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX ix_audit_at ON app.audit_log (at DESC);

-- ---------------------------------------------------------------- reporting views
CREATE VIEW planning.v_weekly_item_sales AS
SELECT date_trunc('week', s.date)::date AS week_start,
       s.item_id,
       m.item_name,
       SUM(s.units_sold)        AS units_sold,
       SUM(s.net_sales)         AS net_sales,
       SUM(s.stockout_flag::int) AS stockout_item_days
FROM planning.sales_daily s
JOIN planning.menu_items m USING (item_id)
GROUP BY 1, 2, 3;

CREATE VIEW planning.v_ingredient_demand_daily AS
SELECT s.date,
       s.location_id,
       b.ingredient_id,
       SUM(COALESCE(s.units_sold, 0) * b.qty_per_item) AS usage_from_sales
FROM planning.sales_daily s
JOIN planning.recipes_bom b USING (item_id)
GROUP BY 1, 2, 3;

CREATE VIEW planning.v_stockouts_by_weekday AS
SELECT c.day_of_week,
       ROUND(AVG(s.stockout_flag::int) * 100, 2) AS stockout_pct
FROM planning.sales_daily s
JOIN planning.calendar c USING (date)
GROUP BY 1;

COMMIT;
