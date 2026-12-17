from datetime import datetime

from ..extensions import db


class BackupRun(db.Model):
    """Auditoría de cada ejecución de backup hacia Google Drive."""

    __tablename__ = "backup_runs"

    id = db.Column(db.BigInteger, primary_key=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(16), nullable=False, default="RUNNING")  # RUNNING / COMPLETED / FAILED
    trigger = db.Column(db.String(32), nullable=False, default="SCHEDULER")  # SCHEDULER / MANUAL
    db_bytes = db.Column(db.BigInteger, nullable=False, default=0)
    files_uploaded = db.Column(db.Integer, nullable=False, default=0)
    files_skipped = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=True)


class BackupSyncedFile(db.Model):
    """Archivos de UPLOADS_DIR ya subidos (incremental)."""

    __tablename__ = "backup_synced_files"

    rel_path = db.Column(db.String(512), primary_key=True)
    size = db.Column(db.BigInteger, nullable=False, default=0)
    mtime_ns = db.Column(db.BigInteger, nullable=False, default=0)
    drive_file_id = db.Column(db.String(128), nullable=False)
    synced_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
