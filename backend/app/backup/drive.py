"""Cliente OAuth + Drive API para backups."""
from __future__ import annotations

import io
import logging
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
ROOT_FOLDER_NAME = "Connect-backups"


class DriveError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _http_error_detail(e: HttpError) -> str:
    reason = ""
    message = ""
    try:
        import json

        payload = json.loads(e.content.decode("utf-8")) if e.content else {}
        err = payload.get("error") or {}
        message = err.get("message") or ""
        errors = err.get("errors") or []
        if errors:
            reason = errors[0].get("reason") or ""
        details = err.get("details") or []
        for d in details:
            if d.get("reason"):
                reason = reason or d["reason"]
    except Exception:
        pass
    if reason in ("accessNotConfigured", "SERVICE_DISABLED") or "has not been used" in message or "is disabled" in message:
        return "La Google Drive API no está habilitada en el proyecto de Google Cloud. Habilitala en APIs y servicios → Biblioteca → Google Drive API y volvé a conectar."
    if reason in ("insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"):
        return "El permiso otorgado no alcanza. Desconectá y volvé a conectar Google Drive aceptando el acceso."
    status = getattr(e.resp, "status", "")
    return f"Error {status} de Google Drive: {message or reason or 'sin detalle'}"


def _flow(client_id: str, client_secret: str, redirect_uri: str) -> Flow:
    return Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        },
        scopes=SCOPES,
        redirect_uri=redirect_uri,
    )


def auth_url(client_id: str, client_secret: str, redirect_uri: str, state: str) -> str:
    flow = _flow(client_id, client_secret, redirect_uri)
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    return url


def exchange_code(client_id: str, client_secret: str, redirect_uri: str, code: str) -> Credentials:
    flow = _flow(client_id, client_secret, redirect_uri)
    flow.fetch_token(code=code)
    creds = flow.credentials
    if not creds or not creds.refresh_token:
        raise DriveError(
            "no_refresh_token",
            "Google no devolvió refresh token. Revocá el acceso de la app en tu cuenta y volvé a conectar.",
        )
    return creds


def credentials_from_refresh(client_id: str, client_secret: str, refresh_token: str) -> Credentials:
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    if not creds.valid:
        creds.refresh(Request())
    return creds


def _service(creds: Credentials):
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def ensure_folder(creds: Credentials, name: str, parent_id: str | None = None) -> str:
    """Devuelve el id de la carpeta (la crea si no existe bajo parent)."""
    svc = _service(creds)
    q = [
        "mimeType = 'application/vnd.google-apps.folder'",
        "trashed = false",
        f"name = '{name.replace(chr(39), chr(92) + chr(39))}'",
    ]
    if parent_id:
        q.append(f"'{parent_id}' in parents")
    else:
        q.append("'root' in parents")
    try:
        res = (
            svc.files()
            .list(q=" and ".join(q), spaces="drive", fields="files(id, name)", pageSize=5)
            .execute()
        )
    except HttpError as e:
        raise DriveError("drive_list_failed", f"No se pudo listar carpetas en Drive: {_http_error_detail(e)}") from e
    files = res.get("files") or []
    if files:
        return files[0]["id"]
    meta: dict[str, Any] = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        meta["parents"] = [parent_id]
    try:
        created = svc.files().create(body=meta, fields="id").execute()
    except HttpError as e:
        raise DriveError("drive_create_folder_failed", f"No se pudo crear la carpeta «{name}»: {_http_error_detail(e)}") from e
    return created["id"]


def ensure_path(creds: Credentials, root_id: str, parts: list[str]) -> str:
    """Asegura subcarpetas bajo root_id; devuelve el id de la última."""
    parent = root_id
    for part in parts:
        if not part or part in (".", ".."):
            continue
        parent = ensure_folder(creds, part, parent_id=parent)
    return parent


def upload_bytes(
    creds: Credentials,
    *,
    parent_id: str,
    name: str,
    data: bytes,
    mime_type: str = "application/octet-stream",
    existing_file_id: str | None = None,
) -> str:
    svc = _service(creds)
    media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=len(data) > 5_000_000)
    try:
        if existing_file_id:
            updated = (
                svc.files()
                .update(fileId=existing_file_id, media_body=media, fields="id")
                .execute()
            )
            return updated["id"]
        # Si ya existe un archivo con ese nombre en el padre, actualizarlo.
        q = (
            f"name = '{name.replace(chr(39), chr(92) + chr(39))}' "
            f"and '{parent_id}' in parents and trashed = false"
        )
        found = svc.files().list(q=q, spaces="drive", fields="files(id)", pageSize=1).execute()
        files = found.get("files") or []
        if files:
            updated = (
                svc.files()
                .update(fileId=files[0]["id"], media_body=media, fields="id")
                .execute()
            )
            return updated["id"]
        created = (
            svc.files()
            .create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id",
            )
            .execute()
        )
        return created["id"]
    except HttpError as e:
        raise DriveError("drive_upload_failed", f"No se pudo subir «{name}»: {_http_error_detail(e)}") from e


def list_files_in_folder(creds: Credentials, folder_id: str, name_prefix: str = "") -> list[dict]:
    svc = _service(creds)
    q = [f"'{folder_id}' in parents", "trashed = false"]
    if name_prefix:
        q.append(f"name contains '{name_prefix.replace(chr(39), chr(92) + chr(39))}'")
    out: list[dict] = []
    page_token = None
    try:
        while True:
            res = (
                svc.files()
                .list(
                    q=" and ".join(q),
                    spaces="drive",
                    fields="nextPageToken, files(id, name, createdTime, size)",
                    pageSize=100,
                    pageToken=page_token,
                )
                .execute()
            )
            out.extend(res.get("files") or [])
            page_token = res.get("nextPageToken")
            if not page_token:
                break
    except HttpError as e:
        raise DriveError("drive_list_failed", f"No se pudo listar archivos: {_http_error_detail(e)}") from e
    return out


def delete_file(creds: Credentials, file_id: str) -> None:
    svc = _service(creds)
    try:
        svc.files().delete(fileId=file_id).execute()
    except HttpError as e:
        logger.warning("No se pudo borrar archivo Drive %s: %s", file_id, e)
