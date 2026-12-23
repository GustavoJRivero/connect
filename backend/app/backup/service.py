"""Orquestación del backup: dump MySQL + sync incremental de uploads → Drive."""
from __future__ import annotations

import gzip
import logging
import os
import re
import subprocess
from datetime import datetime, timedelta
from urllib.parse import unquote, urlparse

from flask import current_app, has_request_context, request

from ..extensions import db
from ..models.backup import BackupRun, BackupSyncedFile
from ..models.setting import Setting
from ..timezone import today_local
from . import drive as drive_api

logger = logging.getLogger(__name__)

DUMP_NAME_RE = re.compile(r"^sistemaconnect-(\d{4}-\d{2}-\d{2})\.sql\.gz$")


def _get_setting(key: str, default: str | None = None) -> str | None:
    s = Setting.query.get(key)
    if s is None or s.value is None:
        return default
    value = str(s.value).strip()
    return value if value else default


def _set_setting(key: str, value: str) -> None:
    row = Setting.query.get(key)
    if row is None:
        db.session.add(Setting(key=key, value=value))
    else:
        row.value = value


def backup_config() -> dict:
    connected = bool(_get_setting("backup.google.refresh_token"))
    try:
        run_hour = max(0, min(23, int(_get_setting("backup.run_hour", "3") or "3")))
    except ValueError:
        run_hour = 3
    try:
        retention = max(1, min(365, int(_get_setting("backup.retention_days", "14") or "14")))
    except ValueError:
        retention = 14
    return {
        "enabled": (_get_setting("backup.enabled", "false") or "false").lower() in ("1", "true", "yes", "on"),
        "run_hour": run_hour,
        "retention_days": retention,
        "client_id": _get_setting("backup.google.client_id", "") or "",
        "client_secret_set": bool(_get_setting("backup.google.client_secret")),
        "connected": connected,
        "folder_id": _get_setting("backup.google.folder_id", "") or "",
        "folder_name": drive_api.ROOT_FOLDER_NAME,
        "redirect_uri": oauth_redirect_uri(),
    }


def _is_local(value: str) -> bool:
    return "localhost" in value or "127.0.0.1" in value


def _request_origin() -> str:
    if not has_request_context():
        return ""
    proto = (request.headers.get("X-Forwarded-Proto") or request.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("X-Forwarded-Host") or request.host or "").split(",")[0].strip()
    return f"{proto}://{host}" if host else ""


def oauth_redirect_uri() -> str:
    base = (current_app.config.get("API_PUBLIC_URL") or "").rstrip("/")
    if not base or _is_local(base):
        req_origin = _request_origin()
        if req_origin and (not base or not _is_local(req_origin)):
            base = req_origin
    if not base:
        base = "http://localhost:5001"
    return f"{base}/api/backup/oauth/callback"


def _mysql_dump_args() -> tuple[list[str], dict]:
    raw = current_app.config.get("SQLALCHEMY_DATABASE_URI") or ""
    # mysql+pymysql://user:pass@host:3306/db
    u = urlparse(raw.replace("mysql+pymysql://", "mysql://", 1))
    if u.scheme not in ("mysql", "mysql+pymysql") and "mysql" not in raw:
        raise RuntimeError("DATABASE_URL no es MySQL")
    user = unquote(u.username or "root")
    password = unquote(u.password or "")
    host = u.hostname or "127.0.0.1"
    port = str(u.port or 3306)
    db_name = (u.path or "/sistemaconnect").lstrip("/") or "sistemaconnect"
    cmd = [
        "mysqldump",
        f"--host={host}",
        f"--port={port}",
        f"--user={user}",
        "--single-transaction",
        "--routines",
        "--triggers",
        "--databases",
        db_name,
    ]
    env = os.environ.copy()
    if password:
        env["MYSQL_PWD"] = password
    return cmd, env


def dump_database_gz() -> bytes:
    cmd, env = _mysql_dump_args()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            env=env,
            check=False,
            timeout=60 * 30,
        )
    except FileNotFoundError as e:
        raise RuntimeError(
            "mysqldump no está instalado en el contenedor backend. "
            "Reinstalá la imagen con el cliente MySQL."
        ) from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("mysqldump tardó demasiado y se canceló.") from e
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", errors="replace")[:800]
        raise RuntimeError(f"mysqldump falló: {err or proc.returncode}")
    return gzip.compress(proc.stdout)


def _iter_upload_files(base: str):
    if not os.path.isdir(base):
        return
    for root, _dirs, files in os.walk(base):
        for name in files:
            abs_path = os.path.join(root, name)
            rel = os.path.relpath(abs_path, base).replace("\\", "/")
            if rel.startswith(".."):
                continue
            try:
                st = os.stat(abs_path)
            except OSError:
                continue
            yield rel, abs_path, st.st_size, getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))


def _creds():
    client_id = _get_setting("backup.google.client_id") or ""
    client_secret = _get_setting("backup.google.client_secret") or ""
    refresh = _get_setting("backup.google.refresh_token") or ""
    if not client_id or not client_secret or not refresh:
        raise drive_api.DriveError("not_connected", "Google Drive no está conectado.")
    return drive_api.credentials_from_refresh(client_id, client_secret, refresh)


def ensure_root_folder(creds) -> str:
    folder_id = _get_setting("backup.google.folder_id") or ""
    if folder_id:
        return folder_id
    folder_id = drive_api.ensure_folder(creds, drive_api.ROOT_FOLDER_NAME)
    _set_setting("backup.google.folder_id", folder_id)
    db.session.commit()
    return folder_id


def _apply_retention(creds, db_folder_id: str, retention_days: int) -> int:
    cutoff = today_local() - timedelta(days=retention_days)
    deleted = 0
    for f in drive_api.list_files_in_folder(creds, db_folder_id, name_prefix="sistemaconnect-"):
        name = f.get("name") or ""
        m = DUMP_NAME_RE.match(name)
        if not m:
            continue
        try:
            d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        if d < cutoff:
            drive_api.delete_file(creds, f["id"])
            deleted += 1
    return deleted


def run_backup(*, trigger: str = "SCHEDULER") -> BackupRun:
    run = BackupRun(
        started_at=datetime.utcnow(),
        status="RUNNING",
        trigger=trigger,
        db_bytes=0,
        files_uploaded=0,
        files_skipped=0,
    )
    db.session.add(run)
    db.session.commit()

    try:
        retention = int(_get_setting("backup.retention_days", "14") or "14")
        retention = max(1, min(365, retention))
        creds = _creds()
        root_id = ensure_root_folder(creds)
        db_folder = drive_api.ensure_folder(creds, "db", parent_id=root_id)
        uploads_folder = drive_api.ensure_folder(creds, "uploads", parent_id=root_id)

        # 1) Dump MySQL
        dump = dump_database_gz()
        day = today_local().isoformat()
        dump_name = f"sistemaconnect-{day}.sql.gz"
        drive_api.upload_bytes(
            creds,
            parent_id=db_folder,
            name=dump_name,
            data=dump,
            mime_type="application/gzip",
        )
        run.db_bytes = len(dump)

        # 2) Uploads incrementales
        uploads_dir = current_app.config.get("UPLOADS_DIR") or "/app/data/uploads"
        uploaded = 0
        skipped = 0
        for rel, abs_path, size, mtime_ns in _iter_upload_files(uploads_dir) or []:
            row = BackupSyncedFile.query.get(rel)
            if row and int(row.size) == int(size) and int(row.mtime_ns) == int(mtime_ns):
                skipped += 1
                continue
            parts = rel.split("/")
            parent = uploads_folder
            if len(parts) > 1:
                parent = drive_api.ensure_path(creds, uploads_folder, parts[:-1])
            with open(abs_path, "rb") as fh:
                data = fh.read()
            file_id = drive_api.upload_bytes(
                creds,
                parent_id=parent,
                name=parts[-1],
                data=data,
                existing_file_id=(row.drive_file_id if row else None),
            )
            if row:
                row.size = size
                row.mtime_ns = mtime_ns
                row.drive_file_id = file_id
                row.synced_at = datetime.utcnow()
            else:
                db.session.add(
                    BackupSyncedFile(
                        rel_path=rel,
                        size=size,
                        mtime_ns=mtime_ns,
                        drive_file_id=file_id,
                        synced_at=datetime.utcnow(),
                    )
                )
            uploaded += 1
            if uploaded % 20 == 0:
                db.session.commit()

        run.files_uploaded = uploaded
        run.files_skipped = skipped

        # 3) Retención de dumps
        _apply_retention(creds, db_folder, retention)

        run.status = "COMPLETED"
        run.finished_at = datetime.utcnow()
        db.session.commit()
        return run
    except Exception as e:
        logger.exception("Backup falló: %s", e)
        try:
            run.status = "FAILED"
            run.error = str(e)[:2000]
            run.finished_at = datetime.utcnow()
            db.session.commit()
        except Exception:
            db.session.rollback()
        raise
