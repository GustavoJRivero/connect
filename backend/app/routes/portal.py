import re
from datetime import datetime, timedelta
from decimal import Decimal

from flask import Blueprint, jsonify, make_response, request
from flask_jwt_extended import create_access_token, get_jwt, jwt_required
from sqlalchemy import func, or_

from ..acl import log_activity
from ..extensions import db
from ..models.auth_security import UserActivity
from ..models.client import Client
from ..models.client_portal import ClientNotification, ClientPortalAccount, MpCheckout
from ..models.complaint import Complaint
from ..models.connection import Connection
from ..models.invoice import Invoice
from ..portal.mp import (
    create_preference,
    mp_configured,
    mp_credentials_are_test,
    mp_fee_amount,
    mp_fee_percent,
    mp_public_key,
    preference_checkout_url,
)
from ..portal.mp_credit import credit_mp_payment
from ..recaptcha import verify_recaptcha
from ..routes.auth import MIN_PASSWORD_LENGTH
from ..routes.complaints import _complaint_to_dict
from ..routes.invoices import _invoice_to_dict, _payment_status
from ..sms.portal_alerts import PortalEvent, notify_portal_change
from ..timezone import iso_utc

bp = Blueprint("portal", __name__, url_prefix="/api/portal")
FAILED_WINDOW = timedelta(minutes=15)
MAX_FAILED_PER_IDENTIFIER = 5
MAX_FAILED_PER_IP = 20


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _find_client(ident: str) -> Client | None:
    ident = (ident or "").strip()
    if not ident:
        return None
    if "@" in ident:
        return Client.query.filter(func.lower(Client.email) == ident.lower()).first()
    digits = _digits(ident)
    q = Client.query
    if digits:
        return q.filter(or_(Client.dni == digits, Client.cuit == digits, Client.dni == ident, Client.cuit == ident)).first()
    return None


def _client_ip() -> str:
    return (request.remote_addr or "")[:64]


def _too_many_login_failures(identifier: str, client: Client | None) -> bool:
    since = datetime.utcnow() - FAILED_WINDOW
    base = UserActivity.query.filter(
        UserActivity.action == "PORTAL_LOGIN_FAILED",
        UserActivity.created_at >= since,
    )
    who = func.lower(UserActivity.username) == identifier.lower()
    if client is not None:
        who = who | (UserActivity.ref_id == client.id)
    return (
        base.filter(who).count() >= MAX_FAILED_PER_IDENTIFIER
        or base.filter(UserActivity.ip == _client_ip()).count() >= MAX_FAILED_PER_IP
    )


def _portal_token(client: Client, account: ClientPortalAccount) -> str:
    return create_access_token(
        identity=f"portal:{client.id}",
        additional_claims={
            "typ": "portal",
            "cid": int(client.id),
            "auth_version": account.auth_version,
        },
        expires_delta=timedelta(hours=12),
    )


def _portal_client_id() -> int | None:
    claims = get_jwt() or {}
    if claims.get("typ") != "portal":
        return None
    try:
        return int(claims.get("cid"))
    except (TypeError, ValueError):
        return None


def _require_client() -> tuple[Client | None, tuple | None]:
    cid = _portal_client_id()
    if not cid:
        return None, (jsonify({"error": "forbidden", "message": "Sesión de portal inválida."}), 403)
    client = Client.query.get(cid)
    if not client or not client.is_active or getattr(client, "status", "ACTIVE") == "RETIRED":
        return None, (jsonify({"error": "not_found", "message": "Cliente no disponible."}), 404)
    acc = ClientPortalAccount.query.get(cid)
    if not acc or not acc.is_enabled:
        return None, (jsonify({"error": "portal_disabled", "message": "El portal está deshabilitado."}), 403)
    try:
        token_auth_version = int((get_jwt() or {}).get("auth_version"))
    except (TypeError, ValueError):
        return None, (jsonify({"error": "forbidden", "message": "Sesión de portal inválida."}), 403)
    if token_auth_version != int(acc.auth_version or 0):
        return None, (jsonify({"error": "forbidden", "message": "Sesión de portal inválida."}), 403)
    return client, None


def _conn_to_portal(x: Connection) -> dict:
    return {
        "id": x.id,
        "plan_profile": x.plan_profile,
        "status": x.status,
        "service_address": x.service_address,
        "billing_day": x.billing_day,
    }


@bp.post("/login")
def login():
    data = request.get_json(force=True) or {}
    if not verify_recaptcha(str(data.get("recaptcha_token") or ""), "portal_login"):
        return jsonify({"error": "recaptcha_failed", "message": "No pudimos validar que seas una persona."}), 400
    ident = (data.get("identifier") or data.get("email") or data.get("username") or "").strip()
    password = data.get("password") or ""
    if not ident or not password:
        return jsonify({"error": "identifier_and_password_required", "message": "Ingresá DNI/CUIT/email y contraseña."}), 400

    client = _find_client(ident)
    if _too_many_login_failures(ident, client):
        return jsonify({"error": "too_many_attempts", "message": "Demasiados intentos. Esperá 15 minutos."}), 429
    acc = ClientPortalAccount.query.get(client.id) if client else None
    valid = bool(
        client
        and acc
        and acc.is_enabled
        and acc.check_password(password)
        and client.is_active
        and getattr(client, "status", "ACTIVE") != "RETIRED"
    )
    if not valid:
        log_activity(
            action="PORTAL_LOGIN_FAILED",
            module="portal",
            summary="Intento fallido de ingreso al portal",
            username=ident.lower(),
            status_code=401,
            ref_id=client.id if client else None,
            details={"identifier": ident},
        )
        return jsonify({"error": "invalid_credentials", "message": "Datos incorrectos."}), 401

    acc.last_login_at = datetime.utcnow()
    db.session.commit()
    token = _portal_token(client, acc)
    return jsonify({"access_token": token, "client": {"id": client.id, "full_name": client.full_name}})


@bp.get("/me")
@jwt_required()
def me():
    client, err = _require_client()
    if err:
        return err
    unread = ClientNotification.query.filter_by(client_id=client.id).filter(ClientNotification.read_at.is_(None)).count()
    return jsonify({
        **_profile(client),
        "unread_notifications": unread,
        "mp_enabled": mp_configured(),
        "mp_public_key": mp_public_key() if mp_configured() else None,
    })


def _profile(client: Client) -> dict:
    return {
        "id": client.id,
        "full_name": client.full_name,
        "kind": client.kind,
        "dni": client.dni,
        "cuit": client.cuit,
        "phone": client.phone,
        "email": client.email,
        "address": client.address,
    }


@bp.put("/me/password")
@jwt_required()
def change_password():
    client, err = _require_client()
    if err:
        return err
    data = request.get_json(force=True) or {}
    current = data.get("current_password") or ""
    new = data.get("new_password") or ""
    if len(new) < MIN_PASSWORD_LENGTH:
        return jsonify({
            "error": "weak_password",
            "message": f"La contraseña nueva debe tener al menos {MIN_PASSWORD_LENGTH} caracteres.",
        }), 400
    acc = ClientPortalAccount.query.get(client.id)
    if not acc or not acc.check_password(current):
        return jsonify({"error": "invalid_password", "message": "La contraseña actual no es correcta."}), 400
    acc.set_password(new)
    db.session.commit()
    notify_portal_change(client.id, PortalEvent.PASSWORD)
    return jsonify({"ok": True, "access_token": _portal_token(client, acc)})


@bp.get("/summary")
@jwt_required()
def summary():
    client, err = _require_client()
    if err:
        return err
    return jsonify({
        **_account_summary(client),
        "mp_enabled": mp_configured(),
        "recent_invoices": [_invoice_to_dict(x) for x in _visible_invoices(client.id, 5)],
    })


def _account_summary(client: Client) -> dict:
    invoices = (
        Invoice.query.filter_by(client_id=client.id)
        .filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.status == "ISSUED")
        .all()
    )
    debt = Decimal("0")
    unpaid = 0
    overdue = 0
    for inv in invoices:
        st = _payment_status(inv)
        rem = Decimal(str(inv.total or 0)) - Decimal(str(inv.paid_total or 0))
        if rem > 0:
            debt += rem
            unpaid += 1
        if st == "OVERDUE":
            overdue += 1
    connections = Connection.query.filter_by(client_id=client.id).order_by(Connection.id.asc()).all()
    unread = ClientNotification.query.filter_by(client_id=client.id).filter(ClientNotification.read_at.is_(None)).count()
    return {
        "debt": str(debt),
        "unpaid_count": unpaid,
        "overdue_count": overdue,
        "connections_count": len(connections),
        "unread_notifications": unread,
        "connections": [_conn_to_portal(x) for x in connections],
    }


@bp.get("/invoices")
@jwt_required()
def invoices():
    client, err = _require_client()
    if err:
        return err
    return jsonify([_invoice_to_dict(x) for x in _visible_invoices(client.id, 200)])


def _visible_invoices(client_id: int, limit: int):
    return (
        Invoice.query.filter_by(client_id=client_id)
        .filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.status.in_(["ISSUED", "PAID"]))
        .order_by(Invoice.id.desc())
        .limit(limit)
        .all()
    )


@bp.get("/invoices/<int:invoice_id>/pdf")
@jwt_required()
def invoice_pdf(invoice_id: int):
    client, err = _require_client()
    if err:
        return err
    x = Invoice.query.get_or_404(invoice_id)
    if int(x.client_id) != int(client.id) or getattr(x, "is_deleted", False):
        return jsonify({"error": "not_found"}), 404
    from ..billing.pdf import generate_invoice_pdf
    from ..routes.invoices import _pdf_filename

    pdf_bytes = generate_invoice_pdf(x)
    resp = make_response(pdf_bytes)
    resp.headers["Content-Type"] = "application/pdf"
    resp.headers["Content-Disposition"] = f'inline; filename="{_pdf_filename(x)}"'
    return resp


@bp.post("/invoices/<int:invoice_id>/checkout")
@jwt_required()
def invoice_checkout(invoice_id: int):
    client, err = _require_client()
    if err:
        return err
    if not mp_configured():
        return jsonify({"error": "mp_not_configured", "message": "El pago online no está disponible todavía."}), 503
    x = Invoice.query.get_or_404(invoice_id)
    if int(x.client_id) != int(client.id) or getattr(x, "is_deleted", False):
        return jsonify({"error": "not_found"}), 404
    if x.status != "ISSUED":
        return jsonify({"error": "invoice_not_payable", "message": "Esta factura no se puede pagar."}), 409
    remaining = Decimal(str(x.total or 0)) - Decimal(str(x.paid_total or 0))
    if remaining <= 0:
        return jsonify({"error": "already_paid", "message": "Esta factura ya está paga."}), 409

    title = (x.description or f"Factura {x.invoice_type} #{x.id}").strip()
    fee_percent = mp_fee_percent()
    fee = mp_fee_amount(remaining, fee_percent)
    try:
        pref = create_preference(
            invoice_id=int(x.id),
            title=title,
            amount=remaining,
            email=client.email,
            client_id=int(client.id),
            fee_percent=fee_percent,
        )
    except Exception as e:
        return jsonify({"error": "mp_preference_failed", "message": str(e)}), 400

    checkout = MpCheckout(
        client_id=int(client.id),
        invoice_id=int(x.id),
        preference_id=str(pref.get("id")),
        init_point=preference_checkout_url(pref),
        status="PENDING",
        amount=remaining,
    )
    db.session.add(checkout)
    db.session.commit()
    return jsonify({
        "preference_id": checkout.preference_id,
        "init_point": checkout.init_point,
        "public_key": mp_public_key(),
        "test_mode": mp_credentials_are_test(),
        "amount": str(remaining),
        "fee_amount": str(fee),
        "total": str(remaining + fee),
    })


@bp.post("/mp/confirm")
@jwt_required()
def mp_confirm():
    """Acredita el pago al volver del checkout, sin esperar el webhook.

    Es el mismo camino idempotente que usa la notificación de Mercado Pago: si
    el webhook ya lo imputó, acá se responde `duplicate` y no se duplica nada.
    """
    client, err = _require_client()
    if err:
        return err
    body = request.get_json(silent=True) or {}
    payment_id = str(body.get("payment_id") or request.args.get("payment_id") or "").strip()
    if not payment_id:
        return jsonify({"error": "missing_payment_id", "message": "Falta el pago a confirmar."}), 400

    result = credit_mp_payment(payment_id, expected_client_id=int(client.id))
    if result.get("status") == "forbidden":
        return jsonify({"error": "not_found"}), 404
    return jsonify(result)


@bp.get("/connections")
@jwt_required()
def connections():
    client, err = _require_client()
    if err:
        return err
    items = Connection.query.filter_by(client_id=client.id).order_by(Connection.id.asc()).all()
    return jsonify([_conn_to_portal(x) for x in items])


@bp.get("/complaints")
@jwt_required()
def list_complaints():
    client, err = _require_client()
    if err:
        return err
    return jsonify(_complaints(client.id))


def _complaints(client_id: int) -> list[dict]:
    items = Complaint.query.filter_by(client_id=client_id).order_by(Complaint.id.desc()).limit(200).all()
    return [_complaint_to_dict(x) for x in items]


@bp.post("/complaints")
@jwt_required()
def create_complaint():
    client, err = _require_client()
    if err:
        return err
    data = request.get_json(force=True) or {}
    connection_id = data.get("connection_id")
    if not connection_id:
        return jsonify({"error": "connection_id_required", "message": "Elegí una conexión."}), 400
    conn = Connection.query.get(int(connection_id))
    if not conn or int(conn.client_id) != int(client.id):
        return jsonify({"error": "connection_not_found", "message": "La conexión no es tuya."}), 404
    kind = (data.get("kind") or "TECH").upper().strip()
    if kind not in ("BILLING", "TECH"):
        return jsonify({"error": "invalid_kind"}), 400
    detail = (data.get("detail") or "").strip()
    if len(detail) < 8:
        return jsonify({"error": "detail_required", "message": "Contanos qué pasó (mínimo 8 caracteres)."}), 400
    x = Complaint(
        client_id=int(client.id),
        connection_id=int(conn.id),
        kind=kind,
        detail=detail[:2000],
        status="TODO",
    )
    db.session.add(x)
    from ..portal.notify import notify_client
    notify_client(
        client_id=int(client.id),
        kind="COMPLAINT",
        title="Reclamo registrado",
        body="Recibimos tu reclamo. Te vamos a contactar.",
    )
    db.session.commit()
    notify_portal_change(client.id, PortalEvent.COMPLAINT)
    return jsonify(_complaint_to_dict(x)), 201


@bp.get("/plans")
def public_plans():
    """Planes activos marcados como "Mostrar en website" para la landing pública (sin auth)."""
    from ..models.plan import Plan

    items = (
        Plan.query.filter_by(is_active=True, show_on_website=True)
        .order_by(Plan.download_mbps.asc(), Plan.price.asc(), Plan.id.asc())
        .all()
    )
    return jsonify([
        {
            "id": p.id,
            "name": p.name,
            "download_mbps": int(p.download_mbps or 0),
            "upload_mbps": int(p.upload_mbps or 0),
            "price": str(p.price_gross),
        }
        for p in items
    ])


@bp.get("/notifications")
@jwt_required()
def notifications():
    client, err = _require_client()
    if err:
        return err
    return jsonify(_notifications(client.id))


def _notifications(client_id: int) -> list[dict]:
    items = (
        ClientNotification.query.filter_by(client_id=client_id)
        .order_by(ClientNotification.id.desc())
        .limit(80)
        .all()
    )
    return [
        {
            "id": n.id,
            "kind": n.kind,
            "title": n.title,
            "body": n.body,
            "invoice_id": n.invoice_id,
            "read_at": iso_utc(n.read_at),
            "created_at": iso_utc(n.created_at),
        }
        for n in items
    ]


def portal_preview(client: Client) -> dict:
    """Solo los datos de las vistas del portal. No inicia una sesión del cliente."""
    invoices = [
        {
            "id": inv.id,
            "invoice_type": inv.invoice_type,
            "issue_date": inv.issue_date.isoformat(),
            "due_date": inv.due_date.isoformat() if inv.due_date else None,
            "total": str(inv.total),
            "paid_total": str(inv.paid_total),
            "status": inv.status,
            "payment_status": _payment_status(inv),
        }
        for inv in _visible_invoices(client.id, 200)
    ]
    return {
        "profile": _profile(client),
        "summary": {**_account_summary(client), "recent_invoices": invoices[:5]},
        "invoices": invoices,
        "complaints": _complaints(client.id),
        "notifications": _notifications(client.id),
    }


@bp.post("/notifications/read-all")
@jwt_required()
def read_all_notifications():
    client, err = _require_client()
    if err:
        return err
    now = datetime.utcnow()
    ClientNotification.query.filter_by(client_id=client.id).filter(ClientNotification.read_at.is_(None)).update({"read_at": now})
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/notifications/<int:notification_id>/read")
@jwt_required()
def read_notification(notification_id: int):
    client, err = _require_client()
    if err:
        return err
    n = ClientNotification.query.get_or_404(notification_id)
    if int(n.client_id) != int(client.id):
        return jsonify({"error": "not_found"}), 404
    if not n.read_at:
        n.read_at = datetime.utcnow()
        db.session.commit()
    return jsonify({"ok": True})
