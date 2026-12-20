"""
Create the schema and load the Copperleaf CSV extracts into PostgreSQL.

Usage (from backend/):
    python -m scripts.load_data --data-dir ../data             # WIPES and reloads everything
    python -m scripts.load_data --data-dir ../data --if-empty  # loads only if no data yet (safe on restart)
Reads DATABASE_URL from the environment (.env supported). Always loads into the PRIMARY (writer).
"""
import argparse
import io
import os
import sys
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

load_dotenv()

TABLES = [  # (csv file, target table, column renames) in foreign-key order
    ("raw/locations.csv", "planning.locations", {}),
    ("raw/menu_items.csv", "planning.menu_items", {}),
    ("raw/ingredients.csv", "planning.ingredients", {}),
    ("raw/recipes_bom.csv", "planning.recipes_bom", {}),
    ("raw/promotions.csv", "planning.promotions", {"item_ids": "item_id"}),
    ("raw/calendar.csv", "planning.calendar", {}),
    ("raw/sales_daily.csv", "planning.sales_daily", {}),
    ("raw/location_daily.csv", "planning.location_daily", {}),
    ("raw/inventory_daily.csv", "planning.inventory_daily", {}),
    ("validation/answer_key_true_demand.csv", "validation.true_demand", {}),
]
BOOL_COLS = {"store_open_flag", "holiday_flag", "game_day_flag", "rain_flag", "stockout_flag"}


def to_sqlalchemy_free_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


def copy_frame(cur, table: str, df: pd.DataFrame) -> None:
    for c in df.columns:
        if c in BOOL_COLS:
            df[c] = df[c].astype(int).astype(bool)
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N")
    buf.seek(0)
    cols = ", ".join(df.columns)
    with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')") as cp:
        cp.write(buf.read())


def fail(message: str, code: int = 1) -> None:
    print(f"\nERROR: {message}", file=sys.stderr)
    sys.exit(code)


def main() -> None:
    try:
        run()
    except psycopg.OperationalError as exc:
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
        fail("Cannot connect to PostgreSQL.\n"
             f"  Details: {first}\n"
             "  Check that the database is running and that DATABASE_URL (host, port, user, password) is right.\n"
             "  With Docker: docker compose ps   (db-primary should be 'healthy')")
    except psycopg.errors.InsufficientPrivilege as exc:
        fail(f"The database user may not create schemas or tables: {exc}")
    except psycopg.Error as exc:
        fail(f"Database error while loading ({exc.__class__.__name__}): {str(exc).strip().splitlines()[0]}\n"
             "  Nothing was saved (the load runs in one transaction). Fix the problem and run the loader again.")
    except KeyboardInterrupt:
        fail("Cancelled. Nothing was saved.", 130)


def run() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.getenv("DATA_DIR", "../data"))
    ap.add_argument("--schema", default=os.getenv("SCHEMA_FILE", "../db/schema.sql"))
    ap.add_argument("--if-empty", action="store_true", help="skip if planning data is already loaded")
    args = ap.parse_args()

    url = os.environ.get("DATABASE_URL")
    if not url:
        fail("DATABASE_URL is not set. Put it in .env or the environment, e.g.\n"
             "  DATABASE_URL=postgresql://postgres:PASSWORD@localhost:5432/copperleaf")
    data_dir = Path(args.data_dir)
    schema = Path(args.schema)
    missing = [str(data_dir / f) for f, _, _ in TABLES if not (data_dir / f).is_file()]
    if not schema.is_file():
        missing.insert(0, str(schema))
    if missing:
        fail("These input files were not found:\n  " + "\n  ".join(missing) +
             "\n  Run the loader from the backend/ folder, or pass --data-dir and --schema.")

    with psycopg.connect(to_sqlalchemy_free_url(url), autocommit=False) as conn:
        if args.if_empty:
            exists = conn.execute("SELECT to_regclass('planning.sales_daily') IS NOT NULL").fetchone()[0]
            if exists and conn.execute("SELECT EXISTS (SELECT 1 FROM planning.sales_daily)").fetchone()[0]:
                print("Data already loaded; nothing to do.")
                return
            conn.rollback()
        with conn.cursor() as cur:
            print("Creating schema ...")
            cur.execute(schema.read_text(encoding="utf-8"))
            for file, table, renames in TABLES:
                try:
                    df = pd.read_csv(data_dir / file, keep_default_na=True).rename(columns=renames)
                except (pd.errors.ParserError, UnicodeDecodeError) as exc:
                    fail(f"{file} could not be read as CSV: {exc}")
                if table == "planning.sales_daily":
                    df["promo_id"] = df["promo_id"].where(df["promo_id"].notna(), None)
                copy_frame(cur, table, df)
                print(f"  {table:<32} {len(df):>8,} rows")
        conn.commit()
    print("Done.")


if __name__ == "__main__":
    main()
