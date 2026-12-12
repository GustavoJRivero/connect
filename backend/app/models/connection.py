from datetime import datetime

from sqlalchemy import event

from ..extensions import db


class Connection(db.Model):
    __tablename__ = "connections"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    client_id = db.Column(db.BigInteger, db.ForeignKey("clients.id"), nullable=False, index=True)

    # PPPoE server / Mikrotik donde está el usuario
    server_id = db.Column(db.BigInteger, db.ForeignKey("mikrotik_servers.id"), nullable=True, index=True)

    # Domicilio del servicio (puede diferir del domicilio del titular)
    service_address = db.Column(db.String(255), nullable=True)

    # Ubicación (texto libre: barrio, referencia, GPS, etc.)
    location = db.Column(db.String(255), nullable=True)

    # Plan contratado: se mapea 1:1 con el profile de Mikrotik
    plan_profile = db.Column(db.String(64), nullable=False)  # ej: 25M / 50M / 100M / 300M

    # Facturación: día del mes (1-28) para cerrar período; prorratear primer mes
    # NULL = usa el día global de Cobranza; 1–28 = override para esta conexión.
    billing_day = db.Column(db.Integer, nullable=True, default=None)
    prorate_first_month = db.Column(db.Boolean, nullable=False, default=True)

    # Estado lógico
    status = db.Column(db.String(32), nullable=False, default="ACTIVE")  # ACTIVE / CUT / DISABLED

    # Mikrotik
    mikrotik_profile = db.Column(db.String(64), nullable=False)  # current profile aplicado en MT

    # Último estado conocido (snapshot)
    ip = db.Column(db.String(64), nullable=True)
    ip_is_fixed = db.Column(db.Boolean, nullable=False, default=False)
    last_uptime = db.Column(db.String(64), nullable=True)
    last_connected_at = db.Column(db.DateTime, nullable=True)
    last_disconnected_at = db.Column(db.DateTime, nullable=True)
    last_seen_at = db.Column(db.DateTime, nullable=True)

    # PPPoE credentials (por defecto = id, pero editable)
    pppoe_username = db.Column(db.String(128), nullable=True, index=True)
    pppoe_password_value = db.Column("pppoe_password", db.String(128), nullable=True)

    # Serial number de la ONU/módulo PON asignado a este servicio (opcional, sólo informativo).
    pon_sn = db.Column(db.String(64), nullable=True)

    # ONU en SmartOLT resuelta a partir de pon_sn (se limpia si cambia el SN).
    onu_external_id = db.Column(db.String(64), nullable=True)
    onu_type_name = db.Column(db.String(120), nullable=True)
    # Tipo que usa autorizar. Huawei confirmada queda en GENERIC-XGPON.
    onu_authorize_type = db.Column(db.String(120), nullable=True)

    def pppoe_name(self) -> str:
        return str(self.pppoe_username or self.id)

    def pppoe_password(self) -> str:
        return str(self.pppoe_password_value or self.id)


@event.listens_for(Connection.pon_sn, "set")
def _reset_onu_on_sn_change(target, value, oldvalue, initiator):
    if (value or "") != (oldvalue or ""):
        target.onu_external_id = None
        target.onu_type_name = None
        target.onu_authorize_type = None
