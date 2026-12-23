"""API de backup hacia Google Drive."""
from __future__ import annotations

import secrets
from datetime import datetime
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, redirect, request
from flask_jwt_extended import jwt_required

from ..acl import current_staff_user, log_activity
from ..backup import drive as drive_api
from ..backup import service as backup_service
from ..extensions import db
from ..models.backup import BackupRun
from ..models.setting import Setting
from ..timezone import iso_utc

ADMIN_SETTINGS_PATH = "/4dmin/settings"

bp = Blueprint("backup", __name__, url_prefix="/api/backup")
# Callback OAuth sin JWT (redirect de Google).
oauth_bp = Blueprint("backup_oauth", __name__, url_prefix="/api/backup")


def _get(key: str, default: str | None = None) -> str | None:
    s = Setting.query.get(key)
    if s is None or s.value is None:
        return default
    value = str(s.value).strip()
    return value if value else default


def _set(key: str, value: str) -> None:
    row = Setting.query.get(key)
    if row is None:
        db.session.add(Setting(key=key, value=value))
    else:
        row.value = value


def _clear(key: str) -> None:
    row = Setting.query.get(key)
    if row is not None:
        db.session.delete(row)


def _run_dict(run: BackupRun) -> dict:
    return {
        "id": run.id,
        "started_at": iso_utc(run.started_at) if run.started_at else None,
        "finished_at": iso_utc(run.finished_at) if run.finished_at else None,
        "status": run.status,
        "trigger": run.trigger,
        "db_bytes": int(run.db_bytes or 0),
        "files_uploaded": int(run.files_uploaded or 0),
        "files_skipped": int(run.files_skipped or 0),
        "error": run.error,
    }


def _frontend_settings_url(query: str = "") -> str:
    origins = current_app.config.get("CORS_ORIGINS") or []
    base = ""
    if isinstance(origins, (list, tuple)) and origins:
        base = str(origins[0]).rstrip("/")
    if not base:
        base = (current_app.config.get("PORTAL_PUBLIC_URL") or "").rstrip("/")
    if not base:
        proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "http").split(",")[0].strip()
        host = (request.headers.get("X-Forwarded-Host") or request.host or "").split(",")[0].strip()
        if host:
            base = f"{proto}://{host}"
    if not base:
        base = "http://localhost:3000"
    path = f"{base}{ADMIN_SETTINGS_PATH}"
    return f"{path}?{query}" if query else path


@bp.get("/status")
@jwt_required(optional=True)
def backup_status():
    cfg = backup_service.backup_config()
    last = BackupRun.query.order_by(BackupRun.started_at.desc()).first()
    return jsonify({
        **cfg,
        "last_run": _run_dict(last) if last else None,
    })


@bp.put("/config")
@jwt_required(optional=True)
def backup_config_put():
    data = request.get_json(force=True) or {}
    if "enabled" in data:
        _set("backup.enabled", "true" if data.get("enabled") else "false")
    if "run_hour" in data:
        try:
            hour = max(0, min(23, int(data.get("run_hour"))))
        except (TypeError, ValueError):
            return jsonify({"error": "invalid_run_hour", "message": "La hora debe ser un número entre 0 y 23."}), 400
        _set("backup.run_hour", str(hour))
    if "retention_days" in data:
        try:
            days = max(1, min(365, int(data.get("retention_days"))))
        except (TypeError, ValueError):
            return jsonify({"error": "invalid_retention", "message": "La retención debe ser entre 1 y 365 días."}), 400
        _set("backup.retention_days", str(days))
    if "client_id" in data:
        cid = str(data.get("client_id") or "").strip()
        _set("backup.google.client_id", cid)
    if "client_secret" in data:
        secret = str(data.get("client_secret") or "").strip()
        if secret:
            _set("backup.google.client_secret", secret)
    db.session.commit()
    log_activity(
        action="UPDATE",
        module="settings",
        summary="Actualizó la configuración de backup a Google Drive",
        user=current_staff_user(),
        status_code=200,
    )
    return jsonify(backup_service.backup_config())


@bp.get("/oauth/start")
@jwt_required(optional=True)
def oauth_start():
    client_id = _get("backup.google.client_id") or ""
    client_secret = _get("backup.google.client_secret") or ""
    if not client_id or not client_secret:
        return jsonify({
            "error": "missing_credentials",
            "message": "Guardá primero el Client ID y el Client Secret de Google.",
        }), 400
    state = secrets.token_urlsafe(24)
    _set("backup.google.oauth_state", f"{state}:{int(datetime.utcnow().timestamp())}")
    db.session.commit()
    redirect_uri = backup_service.oauth_redirect_uri()
    try:
        url = drive_api.auth_url(client_id, client_secret, redirect_uri, state)
    except Exception as e:
        return jsonify({"error": "oauth_start_failed", "message": str(e)}), 400
    return jsonify({"url": url, "redirect_uri": redirect_uri})


@oauth_bp.get("/oauth/callback")
def oauth_callback():
    err = (request.args.get("error") or "").strip()
    if err:
        return redirect(_frontend_settings_url(f"backup_oauth=error&message={quote(err)}"))
    code = (request.args.get("code") or "").strip()
    state = (request.args.get("state") or "").strip()
    expected = _get("backup.google.oauth_state") or ""
    expected_state = expected.split(":", 1)[0] if expected else ""
    if not code or not state or not expected_state or state != expected_state:
        return redirect(_frontend_settings_url("backup_oauth=error&message=" + quote("Estado OAuth inválido")))
    client_id = _get("backup.google.client_id") or ""
    client_secret = _get("backup.google.client_secret") or ""
    redirect_uri = backup_service.oauth_redirect_uri()
    try:
        creds = drive_api.exchange_code(client_id, client_secret, redirect_uri, code)
        _set("backup.google.refresh_token", creds.refresh_token)
        _clear("backup.google.oauth_state")
        folder_id = drive_api.ensure_folder(creds, drive_api.ROOT_FOLDER_NAME)
        _set("backup.google.folder_id", folder_id)
        db.session.commit()
    except drive_api.DriveError as e:
        db.session.rollback()
        return redirect(_frontend_settings_url(f"backup_oauth=error&message={quote(e.message)}"))
    except Exception as e:
        db.session.rollback()
        return redirect(_frontend_settings_url(f"backup_oauth=error&message={quote(str(e)[:200])}"))
    return redirect(_frontend_settings_url("backup_oauth=ok"))


@bp.post("/disconnect")
@jwt_required(optional=True)
def disconnect():
    for key in (
        "backup.google.refresh_token",
        "backup.google.folder_id",
        "backup.google.oauth_state",
    ):
        _clear(key)
    db.session.commit()
    log_activity(
        action="UPDATE",
        module="settings",
        summary="Desconectó Google Drive del backup",
        user=current_staff_user(),
        status_code=200,
    )
    return jsonify(backup_service.backup_config())


@bp.post("/run-now")
@jwt_required(optional=True)
def run_now():
    if not _get("backup.google.refresh_token"):
        return jsonify({
            "error": "not_connected",
            "message": "Conectá Google Drive antes de ejecutar el backup.",
        }), 400
    try:
        run = backup_service.run_backup(trigger="MANUAL")
        return jsonify({"status": "ok", "run": _run_dict(run)})
    except drive_api.DriveError as e:
        return jsonify({"error": e.code, "message": e.message}), 400
    except Exception as e:
        last = BackupRun.query.order_by(BackupRun.started_at.desc()).first()
        return jsonify({
            "error": "backup_failed",
            "message": str(e)[:800],
            "run": _run_dict(last) if last else None,
        }), 500


@bp.get("/runs")
@jwt_required(optional=True)
def list_runs():
    limit = min(50, max(1, int(request.args.get("limit") or 10)))
    rows = BackupRun.query.order_by(BackupRun.started_at.desc()).limit(limit).all()
    return jsonify({"items": [_run_dict(r) for r in rows]})
