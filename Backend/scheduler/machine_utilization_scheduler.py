
import logging
import os

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from services.machine_utilization_service import send_machine_utilization_report

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def _run_machine_report_job():
    logger.info("Scheduled machine utilization email job triggered")
    if send_machine_utilization_report():
        logger.info("Daily machine utilization email sent successfully")
    else:
        logger.error("Daily machine utilization email FAILED — check logs above")


def start_machine_scheduler() -> BackgroundScheduler:
    """Starts the scheduler. Safe to call multiple times."""
    global _scheduler

    if _scheduler and _scheduler.running:
        logger.info("Machine scheduler already running — skipping re-init")
        return _scheduler

    # .env start hone ke time par fresh padho (import time par nahi)
    if load_dotenv:
        load_dotenv(override=True)
    timezone = os.getenv("REPORT_TIMEZONE", "Asia/Kolkata")
    hour     = int(os.getenv("MACHINE_REPORT_HOUR", "10"))
    minute   = int(os.getenv("MACHINE_REPORT_MINUTE", "0"))

    _scheduler = BackgroundScheduler(timezone=timezone)
    _scheduler.add_job(
        func=_run_machine_report_job,
        trigger=CronTrigger(hour=hour, minute=minute, timezone=timezone),
        id="daily_machine_utilization_report",
        name="Daily Machine Utilization Email",
        replace_existing=True,
        misfire_grace_time=300,
    )
    _scheduler.start()

    logger.info("Machine email scheduler started — report fires daily at %02d:%02d (%s)",
                hour, minute, timezone)
    return _scheduler


def stop_machine_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Machine email scheduler stopped")