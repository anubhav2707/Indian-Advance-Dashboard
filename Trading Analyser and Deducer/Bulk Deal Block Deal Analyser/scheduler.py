"""
Scheduler — runs the daily fetch + alert pipeline.
Supports both:
  - schedule lib (simple, blocking loop)
  - APScheduler (background daemon, non-blocking)

Usage:
  python scheduler.py          → start with APScheduler (daemon)
  python scheduler.py --simple → start with blocking schedule loop
"""

import argparse
import logging
import sys
from datetime import date
from main import run_daily_fetch, run_daily_analysis

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# Job
# ──────────────────────────────────────────────────────────────────────────────

def scheduled_job():
    logger.info("=== Scheduled job starting ===")
    today = date.today()
    if today.weekday() >= 5:  # Saturday=5, Sunday=6
        logger.info("Weekend — skipping fetch.")
        return
    try:
        run_daily_fetch(today)
    except Exception as e:
        logger.error(f"Scheduled fetch failed: {e}", exc_info=True)
        return
    # Dispatch big-player watchlist alerts in a separate guard so a delivery
    # failure never marks the fetch itself failed.
    try:
        run_daily_analysis(today)
    except Exception as e:
        logger.error(f"Scheduled analysis/alerts failed: {e}", exc_info=True)
    logger.info("=== Scheduled job complete ===")


# ──────────────────────────────────────────────────────────────────────────────
# APScheduler (recommended)
# ──────────────────────────────────────────────────────────────────────────────

def start_apscheduler(run_time: str = "18:30"):
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger
    from config import DAILY_RUN_TIME

    run_time = run_time or DAILY_RUN_TIME
    hour, minute = map(int, run_time.split(":"))

    scheduler = BlockingScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(
        scheduled_job,
        trigger=CronTrigger(hour=hour, minute=minute, day_of_week="mon-fri"),
        id="daily_deal_fetch",
        name="NSE Bulk/Block Deal Daily Fetch",
        misfire_grace_time=3600,
    )

    logger.info(f"Scheduler started. Daily job at {run_time} IST (Mon–Fri).")
    logger.info("Press Ctrl+C to stop.")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")


# ──────────────────────────────────────────────────────────────────────────────
# Simple schedule lib (blocking loop)
# ──────────────────────────────────────────────────────────────────────────────

def start_simple_scheduler(run_time: str = "18:30"):
    import schedule
    import time
    from config import DAILY_RUN_TIME

    run_time = run_time or DAILY_RUN_TIME
    schedule.every().monday.at(run_time).do(scheduled_job)
    schedule.every().tuesday.at(run_time).do(scheduled_job)
    schedule.every().wednesday.at(run_time).do(scheduled_job)
    schedule.every().thursday.at(run_time).do(scheduled_job)
    schedule.every().friday.at(run_time).do(scheduled_job)

    logger.info(f"Simple scheduler started. Running at {run_time} on weekdays.")
    logger.info("Press Ctrl+C to stop.")

    while True:
        schedule.run_pending()
        time.sleep(30)


# ──────────────────────────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bulk/Block Deal Scheduler")
    parser.add_argument("--simple",    action="store_true",
                        help="Use simple schedule lib instead of APScheduler")
    parser.add_argument("--time",      default=None,
                        help="Run time in HH:MM format (IST). Default: config.DAILY_RUN_TIME")
    parser.add_argument("--run-now",   action="store_true",
                        help="Run the job immediately then exit")
    args = parser.parse_args()

    if args.run_now:
        scheduled_job()
        sys.exit(0)

    if args.simple:
        start_simple_scheduler(args.time)
    else:
        start_apscheduler(args.time)
