"""
Scheduler de backup diario hacia Google Drive.

Settings (BD):
  backup.enabled   — "true" / "false"
  backup.run_hour  — 0-23 (hora local APP_TIMEZONE)

Una corrida COMPLETED por día (idempotente vía BackupRun).
"""
from __future__ import annotations

import logging
import threading
import time

from flask import Flask

from ..timezone import now_local, today_local, to_local

logger = logging.getLogger(__name__)

_scheduler_started = False


def _flag(raw: str) -> bool:
    return raw.lower() in ("1", "true", "yes", "on")


def _scheduler_config_from_db() -> tuple[bool, int]:
    from ..models.setting import Setting

    def _get(key: str, default: str = "") -> str:
        s = Setting.query.get(key)
        if s is None or s.value is None:
            return default
        value = str(s.value).strip()
        return value if value else default

    enabled = _flag(_get("backup.enabled", "false") or "false")
    try:
        hour = int(_get("backup.run_hour", "3") or "3")
    except ValueError:
        hour = 3
    hour = max(0, min(23, hour))
    return enabled, hour


def _drive_connected() -> bool:
    from ..models.setting import Setting

    row = Setting.query.get("backup.google.refresh_token")
    return bool(row and (row.value or "").strip())


def _already_completed_today() -> bool:
    from ..models.backup import BackupRun

    today = today_local()
    recent = (
        BackupRun.query.filter_by(status="COMPLETED")
        .order_by(BackupRun.started_at.desc())
        .limit(20)
        .all()
    )
    for run in recent:
        if not run.started_at:
            continue
        local_dt = to_local(run.started_at)
        if local_dt and local_dt.date() == today:
            return True
    return False


def _run_daily(app: Flask):
    with app.app_context():
        enabled, _hour = _scheduler_config_from_db()
        if not enabled:
            return
        if not _drive_connected():
            logger.info("Backup scheduler: omitido (Drive no conectado)")
            return
        if _already_completed_today():
            logger.debug("Backup scheduler: ya hay un COMPLETED hoy")
            return

        from ..backup.service import run_backup
        from ..logging_utils import slog

        slog(
            module="SYSTEM",
            action="BACKUP_SCHEDULER_TRIGGER",
            message=f"Backup diario activado para {today_local().isoformat()}",
            details={"date": today_local().isoformat()},
        )
        try:
            run = run_backup(trigger="SCHEDULER")
            logger.info(
                "Backup scheduler: status=%s db_bytes=%s uploaded=%s skipped=%s",
                run.status,
                run.db_bytes,
                run.files_uploaded,
                run.files_skipped,
            )
        except Exception:
            logger.exception("Backup scheduler: falló la ejecución diaria")


def _scheduler_loop(app: Flask):
    last_run_date = None
    while True:
        try:
            with app.app_context():
                enabled, run_hour = _scheduler_config_from_db()
            if not enabled:
                time.sleep(60)
                continue
            now = now_local()
            today = now.date()
            if now.hour >= run_hour and last_run_date != today:
                try:
                    _run_daily(app)
                    last_run_date = today
                except Exception:
                    logger.exception("Backup scheduler: error en ejecución diaria")
                    time.sleep(300)
                    continue
        except Exception:
            logger.exception("Backup scheduler: error en loop")
            time.sleep(60)
            continue
        time.sleep(60)


def start_backup_scheduler(app: Flask):
    global _scheduler_started
    if _scheduler_started:
        return

    t = threading.Thread(
        target=_scheduler_loop, args=(app,), daemon=True, name="backup-scheduler"
    )
    t.start()
    _scheduler_started = True

    with app.app_context():
        from ..logging_utils import slog

        enabled, run_hour = _scheduler_config_from_db()
        slog(
            module="SYSTEM",
            action="BACKUP_SCHEDULER_STARTED",
            message=(
                "Hilo de scheduler de backup iniciado "
                f"(enabled={'on' if enabled else 'off'}; hora local: {run_hour:02d}:00)"
            ),
            details={"enabled": enabled, "run_hour": run_hour},
        )
