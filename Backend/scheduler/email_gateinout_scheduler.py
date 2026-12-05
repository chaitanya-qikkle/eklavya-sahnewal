
import logging
import os

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from services.gate_inout_report_service import send_gate_in_out_report

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def _run_gate_report_job():
    logger.info("Scheduled gate in/out email job triggered")
    if send_gate_in_out_report():
        logger.info("Daily gate in/out email sent successfully")
    else:
        logger.error("Daily gate in/out email FAILED — check logs above")


def start_gate_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler and _scheduler.running:
        logger.info("Gate scheduler already running — skipping re-init")
        return _scheduler

    if load_dotenv:
        load_dotenv(override=True)
    timezone = os.getenv("REPORT_TIMEZONE", "Asia/Kolkata")
    hour     = int(os.getenv("GATE_REPORT_HOUR", "0"))
    minute   = int(os.getenv("GATE_REPORT_MINUTE", "35"))

    _scheduler = BackgroundScheduler(timezone=timezone)
    _scheduler.add_job(
        func=_run_gate_report_job,
        trigger=CronTrigger(hour=hour, minute=minute, timezone=timezone),
        id="daily_gate_in_out_report",
        name="Daily Gate In/Out Email",
        replace_existing=True,
        misfire_grace_time=600,
    )
    _scheduler.start()
    logger.info("Gate email scheduler started — fires daily at %02d:%02d (%s)",
                hour, minute, timezone)
    return _scheduler


def stop_gate_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Gate email scheduler stopped")