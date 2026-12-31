from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required
from cryptography import x509
from cryptography.hazmat.primitives import serialization
import json
import re
from datetime import datetime, timezone

from ..acl import current_staff_user, log_activity
from ..extensions import db
from ..models.setting import Setting
from ..migration.onu_serials import MAX_BYTES as MAX_ONU_CSV_BYTES, PreviewChanged, import_serials
from ..migration.legacy import (
    MigrationError,
    apply_client_emails,
    apply_migration,
    get_migration_status,
    import_legacy_dump,
    preview_migration,
    save_uploaded_dump,
    MAX_DUMP_BYTES,
)
from ..validation import ValidationError, normalize_cuit

_HIDDEN_KV = (
    "afip.cert_pem",
    "afip.key_pem",
    "mp.access_token",
    "mp.webhook_secret",
    "maps.api_key",
    "maps.webhook_secret",
    "smartolt.api_key",
    "security.recaptcha_secret_key",
    "backup.google.client_secret",
    "backup.google.refresh_token",
    "backup.google.oauth_state",
    "sms.token",
)
_MAX_CERT_BYTES = 80_000
_RECAPTCHA_KEY_RE = re.compile(r"6L[A-Za-z0-9_-]{38}")
_SMARTOLt_TEXT = re.compile(r"^[A-Za-z0-9_ .+\-]{1,64}$")
_SMARTOLt_TEXT_KEYS = {
    "smartolt.upload_profile",
    "smartolt.download_profile",
    "smartolt.authorize_onu_type",
    "smartolt.change_onu_type",
    "smartolt.zone",
    "smartolt.onu_mode",
    "smartolt.pon_type",
    "smartolt.gpon_channel",
    "smartolt.default_olt_id",
}

bp = Blueprint("settings", __name__, url_prefix="/api/settings")


def _get(key: str, default=None):
    s = Setting.query.get(key)
    return (s.value if s else default)


def _effective(setting_key: str, env_key: str) -> tuple[str, str]:
    raw = (_get(setting_key, "") or "").strip()
    if raw:
        return raw, "settings"
    from flask import current_app
    env = (current_app.config.get(env_key) or "").strip()
    return env, ("env" if env else "")


def _set(key: str, value: str):
    s = Setting.query.get(key)
    if not s:
        s = Setting(key=key, value=value)
        db.session.add(s)
    else:
        s.value = value


@bp.get("/kv")
@jwt_required(optional=True)
def get_kv():
    """
    Devuelve settings key/value.
    Query params:
    - prefix: filtra por prefijo (opcional)
    """
    prefix = (request.args.get("prefix") or "").strip()
    q = Setting.query
    if prefix:
        q = q.filter(Setting.key.like(f"{prefix}%"))
    items = q.order_by(Setting.key.asc()).all()
    out = {s.key: s.value for s in items if s.key not in _HIDDEN_KV}
    cert_pem = _get("afip.cert_pem", "") or ""
    key_pem = _get("afip.key_pem", "") or ""
    if (not prefix) or prefix.startswith("afip"):
        out["afip.cert_ready"] = "true" if cert_pem.strip() else "false"
        out["afip.key_ready"] = "true" if key_pem.strip() else "false"
        out.setdefault("afip.cert_filename", _get("afip.cert_filename", "") or "")
        out.setdefault("afip.key_filename", _get("afip.key_filename", "") or "")
    if (not prefix) or prefix.startswith("mp"):
        from ..portal.mp import mp_credentials, mp_fee_percent

        creds = mp_credentials()
        out["mp.fee_percent"] = str(mp_fee_percent())
        webhook_secret, webhook_secret_src = _effective("mp.webhook_secret", "MP_WEBHOOK_SECRET")
        out.pop("mp.access_token", None)
        out.pop("mp.webhook_secret", None)
        out["mp.webhook_secret_ready"] = "true" if webhook_secret else "false"
        out["mp.webhook_secret_source"] = webhook_secret_src
        out["mp.access_token_ready"] = "true" if creds["access_token"] else "false"
        out["mp.public_key_ready"] = "true" if creds["public_key"] else "false"
        out["mp.configured"] = "true" if (creds["access_token"] and creds["public_key"]) else "false"
        out["mp.public_key"] = creds["public_key"]
        out["mp.source"] = creds["source"]
        out.setdefault("mp.webhook_url", creds["webhook_url"])
        out["mp.portal_url"] = creds["portal_url"]
    if (not prefix) or prefix.startswith("maps"):
        api_key, api_key_src = _effective("maps.api_key", "MAPS_API_KEY")
        webhook_secret, wh_src = _effective("maps.webhook_secret", "MAPS_WEBHOOK_SECRET")
        base_url, _bu_src = _effective("maps.api_base_url", "MAPS_API_BASE_URL")
        out.pop("maps.api_key", None)
        out.pop("maps.webhook_secret", None)
        out["maps.api_key_ready"] = "true" if api_key else "false"
        out["maps.api_key_source"] = api_key_src
        out["maps.webhook_secret_ready"] = "true" if webhook_secret else "false"
        out["maps.webhook_secret_source"] = wh_src
        out.setdefault("maps.api_base_url", base_url or "https://maps.connectsrl.ar")
    if (not prefix) or prefix.startswith("smartolt"):
        so_key, so_key_src = _effective("smartolt.api_key", "SMARTOLT_API_KEY")
        so_url, _so_url_src = _effective("smartolt.base_url", "SMARTOLT_BASE_URL")
        out.pop("smartolt.api_key", None)
        out["smartolt.api_key_ready"] = "true" if so_key else "false"
        out["smartolt.api_key_source"] = so_key_src
        out.setdefault("smartolt.base_url", so_url or "https://connect-ar.smartolt.com")
        from ..smartolt.field import DEFAULTS

        for key, default in DEFAULTS.items():
            out.setdefault(f"smartolt.{key}", default)
    if (not prefix) or prefix.startswith("security"):
        site_key, site_src = _effective("security.recaptcha_site_key", "RECAPTCHA_SITE_KEY")
        secret_key, secret_src = _effective("security.recaptcha_secret_key", "RECAPTCHA_SECRET_KEY")
        out.pop("security.recaptcha_secret_key", None)
        out["security.recaptcha_site_key"] = site_key
        out["security.recaptcha_secret_ready"] = "true" if secret_key else "false"
        out["security.recaptcha_source"] = site_src or secret_src
        out["security.recaptcha_enabled"] = "true" if (site_key and secret_key) else "false"
        factor = (_get("security.login_second_factor", "") or "").strip().lower()
        out["security.login_second_factor"] = "false" if factor in ("0", "false", "no", "off") else "true"
    return jsonify(out)


@bp.put("/kv")
@jwt_required(optional=True)
def put_kv():
    """
    Guarda settings key/value en lote.
    Body:
    {
      "values": {
        "plan.price.50M": "18150",
        "billing.due_days": "10"
      }
    }

    Nota: claves `plan.price.*` (fallback legacy) = monto total con IVA (precio final).
    """
    data = request.get_json(force=True) or {}
    values = data.get("values") or {}
    if not isinstance(values, dict) or not values:
        return jsonify({"error": "values_required"}), 400

    second_factor_value = None
    for k, v in values.items():
        key = str(k).strip()
        if not key:
            continue
        raw = "" if v is None else str(v)
        if key.lower().startswith("sms."):
            db.session.rollback()
            return jsonify({
                "error": "invalid_setting",
                "message": "Los recordatorios SMS se configuran desde su propia sección.",
            }), 400
        if key in ("issuer.cuit", "afip.cuit") and raw.strip():
            try:
                raw = normalize_cuit(raw) or raw
            except ValidationError as e:
                return e.to_response()
        if key == "security.login_second_factor":
            actor = current_staff_user()
            if actor is None or not actor.is_admin:
                db.session.rollback()
                return jsonify({
                    "error": "forbidden",
                    "message": "Solo un administrador puede cambiar la verificación de ingreso.",
                }), 403
            enabled = raw.strip().lower() in ("1", "true", "yes", "on")
            raw = "true" if enabled else "false"
            previous = (_get(key, "") or "").strip().lower()
            previous_on = previous not in ("0", "false", "no", "off")
            if previous_on != enabled:
                second_factor_value = raw
        if key in ("security.recaptcha_site_key", "security.recaptcha_secret_key") and raw.strip():
            raw = raw.strip()
            # Una clave mal copiada deja a todo el mundo afuera del panel: no se puede entrar
            # a arreglarla porque el propio login exige el captcha.
            if not _RECAPTCHA_KEY_RE.fullmatch(raw):
                return jsonify({
                    "error": "invalid_recaptcha_key",
                    "message": "La clave de reCAPTCHA no tiene el formato correcto (40 caracteres, empieza con 6L). Copiala de nuevo desde Google.",
                }), 400
        if key == "mp.fee_percent":
            from ..portal.mp import MP_FEE_MAX_PERCENT, parse_fee_percent

            fee_percent = parse_fee_percent(raw)
            if fee_percent is None:
                db.session.rollback()
                return jsonify({
                    "error": "invalid_setting",
                    "message": f"La comisión de Mercado Pago tiene que ser un porcentaje entre 0 y {MP_FEE_MAX_PERCENT}.",
                }), 400
            raw = str(fee_percent)
        if key == "smartolt.vlan" and raw.strip():
            try:
                vlan = int(raw.strip())
            except ValueError:
                vlan = 0
            if vlan < 1 or vlan > 4094:
                return jsonify({"error": "invalid_setting", "message": "La VLAN tiene que ser un número entre 1 y 4094."}), 400
            raw = str(vlan)
        if key in _SMARTOLt_TEXT_KEYS:
            raw = raw.strip()
            if raw and not _SMARTOLt_TEXT.fullmatch(raw):
                return jsonify({
                    "error": "invalid_setting",
                    "message": "Hay un valor de SmartOLT con caracteres que no se pueden guardar.",
                }), 400
        _set(key, raw)

    db.session.commit()
    if second_factor_value is not None:
        log_activity(
            action="UPDATE",
            module="settings",
            summary=(
                "Activó la verificación al ingresar"
                if second_factor_value == "true"
                else "Desactivó la verificación al ingresar (solo contraseña)"
            ),
            user=current_staff_user(),
            status_code=200,
            details={"security.login_second_factor": second_factor_value},
        )
    return jsonify({"status": "ok"})


def _pem_cert(raw: bytes) -> str:
    for loader in (x509.load_pem_x509_certificate, x509.load_der_x509_certificate):
        try:
            cert = loader(raw)
            return cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")
        except Exception:
            continue
    raise ValidationError("afip_invalid_cert_file", "El certificado no es un .crt/.pem válido.")


def _pem_key(raw: bytes) -> str:
    for loader in (serialization.load_pem_private_key, serialization.load_der_private_key):
        try:
            key = loader(raw, password=None)
            return key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            ).decode("utf-8")
        except Exception:
            continue
    raise ValidationError(
        "afip_invalid_key_file",
        "La clave privada no es válida o está protegida con contraseña.",
    )


@bp.post("/arca-certs")
@jwt_required(optional=True)
def upload_arca_certs():
    """Sube certificado y/o clave privada de ARCA y los guarda en settings."""
    cert_file = request.files.get("cert")
    key_file = request.files.get("key")
    if not cert_file and not key_file:
        return jsonify({"error": "files_required", "message": "Seleccioná el certificado y/o la clave."}), 400

    try:
        if cert_file and cert_file.filename:
            raw = cert_file.read()
            if len(raw) > _MAX_CERT_BYTES:
                return jsonify({"error": "file_too_large"}), 400
            _set("afip.cert_pem", _pem_cert(raw))
            _set("afip.cert_filename", (cert_file.filename or "certificado.crt")[:200])
        if key_file and key_file.filename:
            raw = key_file.read()
            if len(raw) > _MAX_CERT_BYTES:
                return jsonify({"error": "file_too_large"}), 400
            _set("afip.key_pem", _pem_key(raw))
            _set("afip.key_filename", (key_file.filename or "privada.key")[:200])
    except ValidationError as e:
        return e.to_response()

    db.session.commit()
    return jsonify({
        "status": "ok",
        "cert_filename": _get("afip.cert_filename", ""),
        "key_filename": _get("afip.key_filename", ""),
        "cert_ready": bool((_get("afip.cert_pem") or "").strip()),
        "key_ready": bool((_get("afip.key_pem") or "").strip()),
    })


@bp.get("/issuer")
@jwt_required(optional=True)
def get_issuer():
    return jsonify(
        {
            "cuit": _get("issuer.cuit", "30716906333"),
            "point_of_sale": int(_get("issuer.point_of_sale", "2")),
        }
    )


@bp.put("/issuer")
@jwt_required(optional=True)
def put_issuer():
    data = request.get_json(force=True) or {}
    point_of_sale = data.get("point_of_sale")

    try:
        cuit = normalize_cuit(data.get("cuit"))
    except ValidationError as e:
        return e.to_response()
    if not cuit:
        return jsonify({"error": "cuit_required", "message": "Ingresá el CUIT del emisor."}), 400
    if point_of_sale is None:
        return jsonify({"error": "point_of_sale_required"}), 400

    _set("issuer.cuit", cuit)
    _set("issuer.point_of_sale", str(int(point_of_sale)))
    db.session.commit()
    return jsonify({"status": "ok"})


@bp.get("/safety")
@jwt_required(optional=True)
def get_safety():
    from ..mikrotik.guard import safety_status

    return jsonify(safety_status())


def _public_key_is_test(public_key: str) -> bool | None:
    """Indica si la public key es de prueba, o None si Mercado Pago no lo dice."""
    import requests

    try:
        r = requests.get(
            "https://api.mercadopago.com/plugins-credentials-wrapper/credentials",
            params={"public_key": public_key},
            timeout=10,
        )
        if r.status_code >= 400:
            return None
        value = (r.json() or {}).get("is_test")
        return bool(value) if isinstance(value, bool) else None
    except (requests.RequestException, ValueError):
        return None


@bp.get("/mp-check")
@jwt_required(optional=True)
def mp_check():
    """Comprueba access token y public key contra la API de Mercado Pago."""
    import requests

    from ..portal.mp import mp_credentials

    creds = mp_credentials()
    token = creds["access_token"]
    public_key = creds["public_key"]
    if not token or not public_key:
        return jsonify({
            "ok": False,
            "error": "missing_credentials",
            "message": "Faltan access token o public key.",
        }), 400
    if token.startswith("TEST-") != public_key.startswith("TEST-"):
        return jsonify({
            "ok": False,
            "error": "credentials_mismatch",
            "message": "El access token y la public key son de entornos distintos. Copiá las dos del mismo bloque de credenciales.",
        }), 400
    try:
        r = requests.get(
            "https://api.mercadopago.com/users/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        body = r.json() if r.content else {}
        if r.status_code >= 400:
            return jsonify({
                "ok": False,
                "error": "invalid_token",
                "message": body.get("message") or body.get("error") or "Access token rechazado por Mercado Pago.",
            }), 502

        pk = requests.get(
            "https://api.mercadopago.com/v1/payment_methods",
            params={"public_key": public_key},
            timeout=15,
        )
        if pk.status_code >= 400:
            return jsonify({
                "ok": False,
                "error": "invalid_public_key",
                "message": "La public key fue rechazada por Mercado Pago.",
            }), 502

        nickname = str(body.get("nickname") or "")
        email = str(body.get("email") or "")
        token_is_test = (
            token.startswith("TEST-")
            or nickname.upper().startswith("TESTUSER")
            or email.endswith("@testuser.com")
        )
        key_is_test = _public_key_is_test(public_key)
        if key_is_test is not None and key_is_test != token_is_test:
            de_prueba = "de prueba" if token_is_test else "de producción"
            la_otra = "de producción" if token_is_test else "de prueba"
            return jsonify({
                "ok": False,
                "error": "credentials_mismatch",
                "message": (
                    f"El access token es {de_prueba} (cuenta {nickname}) y la public key es {la_otra}: "
                    "Mercado Pago rechaza el pago con «una de las partes es de prueba». "
                    "Copiá el access token y la public key del mismo bloque de credenciales."
                ),
            }), 400

        return jsonify({
            "ok": True,
            "message": f"Credenciales válidas (cuenta {nickname}).",
            "collector_id": body.get("id"),
            "nickname": nickname,
            "email": email,
            "source": creds["source"],
        })
    except requests.RequestException as e:
        return jsonify({"ok": False, "error": "mp_unreachable", "message": str(e)}), 502


@bp.post("/migration/onu-serials/<action>")
@jwt_required()
def migration_onu_serials(action):
    if action not in ("preview", "apply"):
        return jsonify({"error": "not_found"}), 404
    request.max_content_length = MAX_ONU_CSV_BYTES + 65536  # margen para multipart
    upload = request.files.get("file")
    if not upload or not (upload.filename or "").lower().endswith(".csv"):
        return jsonify({"error": "invalid_csv", "message": "Seleccioná un archivo .csv."}), 400
    preview_id = request.form.get("preview_id") if action == "apply" else None
    if action == "apply" and not preview_id:
        return jsonify({"error": "preview_required", "message": "Primero analizá el CSV."}), 400
    try:
        result = import_serials(upload.read(MAX_ONU_CSV_BYTES + 1), preview_id=preview_id)
    except ValueError as error:
        return jsonify({"error": "invalid_csv", "message": str(error)}), 400
    except PreviewChanged:
        return jsonify({
            "error": "preview_changed",
            "message": "El archivo o las conexiones cambiaron. No se guardó nada. Volvé a analizar el CSV.",
        }), 409
    return jsonify(result)


@bp.get("/migration/status")
@jwt_required()
def migration_status():
    from flask import current_app

    status = get_migration_status(current_app.config["SQLALCHEMY_DATABASE_URI"])
    status["last_filename"] = _get("migration.last_filename", "") or ""
    status["last_at"] = _get("migration.last_at", "") or ""
    raw_summary = _get("migration.last_summary", "") or ""
    try:
        status["last_summary"] = json.loads(raw_summary) if raw_summary else None
    except (ValueError, TypeError):
        status["last_summary"] = None
    from ..mikrotik.guard import safety_status

    status["safety"] = safety_status()
    return jsonify(status)


@bp.post("/migration/upload")
@jwt_required()
def migration_upload():
    """Sube un dump SQL del sistema anterior, lo importa en legacy y devuelve un preview."""
    from flask import current_app

    # El límite global (MAX_CONTENT_LENGTH) es menor que un backup de MikroWisp.
    request.max_content_length = MAX_DUMP_BYTES
    dump = request.files.get("file")
    if not dump or not dump.filename:
        return jsonify({"error": "file_required", "message": "Seleccioná el archivo .sql del backup."}), 400
    if not dump.filename.lower().endswith(".sql"):
        return jsonify({"error": "invalid_file", "message": "El backup debe ser un archivo .sql."}), 400

    raw = dump.read()
    if len(raw) > MAX_DUMP_BYTES:
        return jsonify({
            "error": "file_too_large",
            "message": f"El archivo supera {MAX_DUMP_BYTES // (1024 * 1024)} MB.",
        }), 400

    try:
        path = save_uploaded_dump(dump.filename, raw)
        db_url = current_app.config["SQLALCHEMY_DATABASE_URI"]
        import_legacy_dump(db_url, path)
        summary = preview_migration(db_url)
        _set("migration.last_filename", (dump.filename or "backup.sql")[:200])
        _set("migration.last_at", datetime.now(timezone.utc).replace(microsecond=0).isoformat())
        _set("migration.last_summary", json.dumps(summary, ensure_ascii=False))
        db.session.commit()
        return jsonify({
            "status": "ok",
            "filename": dump.filename,
            "summary": summary,
        })
    except MigrationError as e:
        db.session.rollback()
        return jsonify({"error": e.code, "message": e.message}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "migration_failed", "message": str(e)}), 500


@bp.post("/migration/preview")
@jwt_required()
def migration_preview():
    """Analiza el backup ya importado en la base legacy (sin volver a subir el archivo)."""
    from flask import current_app

    try:
        summary = preview_migration(current_app.config["SQLALCHEMY_DATABASE_URI"])
        _set("migration.last_at", datetime.now(timezone.utc).replace(microsecond=0).isoformat())
        _set("migration.last_summary", json.dumps(summary, ensure_ascii=False))
        db.session.commit()
        return jsonify({"status": "ok", "summary": summary})
    except MigrationError as e:
        db.session.rollback()
        return jsonify({"error": e.code, "message": e.message}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "migration_failed", "message": str(e)}), 500


@bp.post("/migration/apply")
@jwt_required()
def migration_apply():
    """Aplica la migración desde legacy hacia Connect (reemplaza clientes/conexiones actuales)."""
    from flask import current_app

    try:
        summary = apply_migration(current_app.config["SQLALCHEMY_DATABASE_URI"])
        _set("migration.last_applied_at", summary.get("applied_at", ""))
        _set("migration.last_applied_summary", json.dumps(summary, ensure_ascii=False))
        db.session.commit()
        return jsonify({"status": "ok", "summary": summary})
    except MigrationError as e:
        db.session.rollback()
        return jsonify({"error": e.code, "message": e.message}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "migration_failed", "message": str(e)}), 500


@bp.post("/migration/apply-emails")
@jwt_required()
def migration_apply_emails():
    """Carga en los clientes los emails del backup (paso separado de la migración)."""
    from flask import current_app

    try:
        data = request.get_json(silent=True) or {}
        result = apply_client_emails(
            current_app.config["SQLALCHEMY_DATABASE_URI"],
            overwrite=bool(data.get("overwrite")),
        )
        return jsonify({"status": "ok", **result})
    except MigrationError as e:
        return jsonify({"error": e.code, "message": e.message}), 400
    except Exception as e:
        return jsonify({"error": "migration_failed", "message": str(e)}), 500


def _pon_rule_dict(rule) -> dict:
    return {
        "id": rule.id,
        "server_id": rule.server_id,
        "server_name": rule.server.name if rule.server else None,
        "board": rule.board,
        "port": rule.port,
        "cvlan": rule.cvlan,
    }


def _pon_rule_payload(data: dict):
    from ..models.mikrotik_server import MikrotikServer

    try:
        server_id = int(data.get("server_id"))
        board = int(data.get("board"))
        port = int(data.get("port"))
        cvlan = int(data.get("cvlan"))
    except (TypeError, ValueError):
        return None, (jsonify({"error": "invalid_rule", "message": "Completá servidor, tarjeta, puerto y CVLAN."}), 400)
    if board < 0 or board > 64 or port < 0 or port > 64:
        return None, (jsonify({"error": "invalid_rule", "message": "La tarjeta y el puerto tienen que estar entre 0 y 64."}), 400)
    if cvlan < 1 or cvlan > 4094:
        return None, (jsonify({"error": "invalid_rule", "message": "La CVLAN tiene que estar entre 1 y 4094."}), 400)
    if MikrotikServer.query.get(server_id) is None:
        return None, (jsonify({"error": "invalid_server", "message": "Elegí un servidor PPPoE."}), 400)
    return (server_id, board, port, cvlan), None


@bp.get("/pon-port-rules")
@jwt_required(optional=True)
def list_pon_port_rules():
    from ..models.pon_port_rule import PonPortRule

    rules = PonPortRule.query.order_by(PonPortRule.board.asc(), PonPortRule.port.asc()).all()
    return jsonify([_pon_rule_dict(rule) for rule in rules])


@bp.post("/pon-port-rules")
@jwt_required(optional=True)
def create_pon_port_rule():
    from ..models.pon_port_rule import PonPortRule

    data = request.get_json(silent=True) or {}
    parsed, err = _pon_rule_payload(data)
    if err:
        return err
    server_id, board, port, cvlan = parsed
    if PonPortRule.query.filter_by(board=board, port=port).first():
        return jsonify({
            "error": "rule_exists",
            "message": "Ya hay una CVLAN para esa tarjeta y ese puerto.",
        }), 409
    rule = PonPortRule(server_id=server_id, board=board, port=port, cvlan=cvlan)
    db.session.add(rule)
    db.session.commit()
    return jsonify(_pon_rule_dict(rule)), 201


@bp.put("/pon-port-rules/<int:rule_id>")
@jwt_required(optional=True)
def update_pon_port_rule(rule_id: int):
    from ..models.pon_port_rule import PonPortRule

    rule = PonPortRule.query.get_or_404(rule_id)
    data = request.get_json(silent=True) or {}
    parsed, err = _pon_rule_payload(data)
    if err:
        return err
    server_id, board, port, cvlan = parsed
    taken = PonPortRule.query.filter_by(board=board, port=port).first()
    if taken is not None and taken.id != rule.id:
        return jsonify({
            "error": "rule_exists",
            "message": "Ya hay una CVLAN para esa tarjeta y ese puerto.",
        }), 409
    rule.server_id = server_id
    rule.board = board
    rule.port = port
    rule.cvlan = cvlan
    db.session.commit()
    return jsonify(_pon_rule_dict(rule))


@bp.delete("/pon-port-rules/<int:rule_id>")
@jwt_required(optional=True)
def delete_pon_port_rule(rule_id: int):
    from ..models.pon_port_rule import PonPortRule

    rule = PonPortRule.query.get_or_404(rule_id)
    db.session.delete(rule)
    db.session.commit()
    return jsonify({"status": "ok"})

