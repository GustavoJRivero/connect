from datetime import datetime

from ..extensions import db

ARCA_RECEIVED = "RECEIVED"
ARCA_ISSUED = "ISSUED"


class ArcaVoucher(db.Model):
    """Comprobante importado desde "Mis Comprobantes" de ARCA (emitidos o recibidos).

    Sirve para cruzar contra los gastos (recibidos) y las facturas del sistema (emitidos).
    Los que no tienen contraparte en el sistema se suman igual al libro de IVA, salvo que se ignoren.
    """

    __tablename__ = "arca_vouchers"
    __table_args__ = (
        db.UniqueConstraint(
            "direction", "counterparty_doc", "type_code", "point_of_sale", "number", name="uq_arca_voucher_key"
        ),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    direction = db.Column(db.String(16), nullable=False, index=True)  # RECEIVED / ISSUED
    voucher_date = db.Column(db.Date, nullable=False, index=True)
    type_code = db.Column(db.Integer, nullable=False)  # código ARCA (1 = Factura A, 6 = B, 11 = C, 3 = NC A...)
    letter = db.Column(db.String(2), nullable=True)  # A / B / C / M
    is_credit_note = db.Column(db.Boolean, nullable=False, default=False)
    type_label = db.Column(db.String(80), nullable=True)
    point_of_sale = db.Column(db.Integer, nullable=False)
    number = db.Column(db.BigInteger, nullable=False)
    cae = db.Column(db.String(32), nullable=True)

    # Emisor (recibidos) o receptor (emitidos).
    counterparty_doc = db.Column(db.String(20), nullable=False, default="")
    counterparty_name = db.Column(db.String(200), nullable=True)

    net_taxed = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    net_untaxed = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    exempt = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    other_taxes = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    iva_amount = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    total = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    # JSON: [{"rate": "21", "net": "1000.00", "iva": "210.00"}, ...]
    iva_breakdown = db.Column(db.Text, nullable=True)

    ignored = db.Column(db.Boolean, nullable=False, default=False)
    ignore_note = db.Column(db.String(255), nullable=True)
    imported_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
