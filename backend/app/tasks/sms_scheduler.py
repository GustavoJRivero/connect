"""
Scheduler diario de recordatorios de pago por SMS.

Corre una vez por día dentro de una ventana corta desde `sms.run_hour`, para que
un reinicio o una activación fuera de horario no mande SMS a deshora.
"""
from __future__ import annotations

import logging
import threading
import time

from flask import Flask

from ..timezone import now_local

logger = logging.getLogger(__name__)

WINDOW_HOURS = 2
_scheduler_started = False


def due_now(cfg: dict, now, last_run_date: str) -> bool:
    if not cfg["enabled"]:
        return False
    if last_run_date == now.date().isoformat():
        return False
    if cfg["weekdays_only"] and now.weekday() >= 5:
        return False
    return cfg["run_hour"] <= now.hour < cfg["run_hour"] + WINDOW_HOURS


def tick() -> dict | None:
    from ..extensions import db
    from ..logging_utils import slog
    from ..sms import service

    now = now_local()
    cfg = service.config()
    if not due_now(cfg, now, service.get_setting("sms.last_run_date")):
        return None

    result = service.run_reminders(now.date())
    if result.get("skipped") in ("running", "disabled"):
        return result
    summary = service.summarize(result)
    service.set_setting("sms.last_run_date", now.date().isoformat())
    service.set_setting("sms.last_run_summary", summary[:500])
    db.session.commit()
    slog(
        module="BILLING",
        action="REMINDERS_RUN",
        level="WARNING" if result.get("aborted") or result.get("skipped") else "INFO",
        message=f"Recordatorios por SMS: {summary}",
        details=result,
    )
    return result


def _loop(app: Flask):
    while True:
        try:
            with app.app_context():
                tick()
        except Exception:
            logger.exception("SMS scheduler: error en el envío diario")
            time.sleep(300)
            continue
        time.sleep(60)


def start_sms_scheduler(app: Flask):
    global _scheduler_started
    if _scheduler_started:
        return
    threading.Thread(target=_loop, args=(app,), daemon=True, name="sms-scheduler").start()
    _scheduler_started = True
