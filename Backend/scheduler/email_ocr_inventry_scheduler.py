

import logging
import os

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from services.ocr_inventory_report_service import send_ocr_inventory_report

logger = logging.getLogger(__name__)

TIMEZONE       = os.getenv("REPORT_TIMEZONE", "Asia/Kolkata")
MORNING_HOUR   = int(os.getenv("OCR_INV_MORNING_HOUR",   "8"))
MORNING_MINUTE = int(os.getenv("OCR_INV_MORNING_MINUTE", "0"))
NIGHT_HOUR     = int(os.getenv("OCR_INV_NIGHT_HOUR",     "0"))
NIGHT_MINUTE   = int(os.getenv("OCR_INV_NIGHT_MINUTE",   "5"))

_scheduler: BackgroundScheduler | None = None


def _run_job(slot_label: str):
    logger.info("OCR inventory email job triggered (%s)", slot_label)
    if send_ocr_inventory_report(slot_label):
        logger.info("OCR inventory email sent successfully (%s)", slot_label)
    else:
        logger.error("OCR inventory email FAILED (%s) — check logs above", slot_label)


def start_ocr_scheduler() -> BackgroundScheduler:
    global _scheduler

    if _scheduler and _scheduler.running:
        logger.info("OCR scheduler already running — skipping re-init")
        return _scheduler

    _scheduler = BackgroundScheduler(timezone=TIMEZONE)

    _scheduler.add_job(
        func=_run_job,
        args=[f"{MORNING_HOUR:02d}:{MORNING_MINUTE:02d} AM"],
        trigger=CronTrigger(hour=MORNING_HOUR, minute=MORNING_MINUTE, timezone=TIMEZONE),
        id="ocr_inventory_report_morning",
        name="OCR Inventory 24 Hrs Report - Morning",
        replace_existing=True,
        misfire_grace_time=300,
    )

    _scheduler.add_job(
        func=_run_job,
        args=["12:05 AM (Midnight)"],
        trigger=CronTrigger(hour=NIGHT_HOUR, minute=NIGHT_MINUTE, timezone=TIMEZONE),
        id="ocr_inventory_report_midnight",
        name="OCR Inventory 24 Hrs Report - Midnight",
        replace_existing=True,
        misfire_grace_time=300,
    )

    _scheduler.start()
    logger.info(
        "OCR inventory scheduler started — %02d:%02d and %02d:%02d (%s)",
        MORNING_HOUR, MORNING_MINUTE, NIGHT_HOUR, NIGHT_MINUTE, TIMEZONE,
    )
    return _scheduler


def stop_ocr_scheduler():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("OCR inventory scheduler stopped")