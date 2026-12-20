"""Run a forecast from the command line (used by the weekly scheduled job in AWS or a cron job)."""
from app.services import pipeline


def main() -> None:
    run_id = pipeline.start_run(None)
    pipeline.execute_run(run_id)
    print(f"Forecast run {run_id} finished")


if __name__ == "__main__":
    main()
