from datetime import datetime

from ..extensions import db

EXPENSE_APPROVED = "APPROVED"
EXPENSE_PENDING = "PENDING"
EXPENSE_REJECTED = "REJECTED"
EXPENSE_STATUSES = (EXPENSE_APPROVED, EXPENSE_PENDING, EXPENSE_REJECTED)

RECEIPT_INVOICE = "INVOICE"
RECEIPT_OTHER = "OTHER"

COST_FIXED = "CF"
COST_VARIABLE = "CV"
COST_TYPES = (COST_FIXED, COST_VARIABLE)

CAT_EXPENSE = "EXPENSE"
CAT_INCOME = "INCOME"
CAT_KINDS = (CAT_EXPENSE, CAT_INCOME)


class CashCategory(db.Model):
    """Categoría configurable de ingreso/egreso (CF = fijo, CV = variable)."""

    __tablename__ = "cash_categories"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    name = db.Column(db.String(80), nullable=False)
    # Solo gastos: CF / CV. Los ingresos son solo nombre (cost_type queda null).
    cost_type = db.Column(db.String(2), nullable=True)
    kind = db.Column(db.String(16), nullable=False, default=CAT_EXPENSE)  # EXPENSE / INCOME
    active = db.Column(db.Boolean, nullable=False, default=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)


class CashRecurringExpense(db.Model):
    """Plantilla de gasto fijo (CF) que se materializa cada mes como pendiente de monto."""

    __tablename__ = "cash_recurring_expenses"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    category_id = db.Column(db.BigInteger, db.ForeignKey("cash_categories.id"), nullable=False, index=True)
    detail = db.Column(db.String(500), nullable=False)
    default_amount = db.Column(db.Numeric(12, 2), nullable=True)
    payment_method = db.Column(db.String(16), nullable=False, default="CASH")
    day_of_month = db.Column(db.Integer, nullable=False, default=1)  # 1–28
    active = db.Column(db.Boolean, nullable=False, default=True)

    category = db.relationship("CashCategory")


class Expense(db.Model):
    """Gasto (egreso) de caja.

    El comprobante es una factura (se guardan número y CUIT del emisor para consultarla en
    ARCA, sin imagen) o cualquier otro comprobante (se guarda la foto comprimida).
    Si el operador supera el tope diario, queda en PENDING hasta que un admin lo resuelva.
    """

    __tablename__ = "cash_expenses"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # Día (hora local) en que se cargó. El tope diario se mide sobre este día, no sobre `spent_at`,
    # para que no se pueda esquivar cargando gastos con fecha atrasada.
    loaded_on = db.Column(db.Date, nullable=False, index=True)
    # Fecha real del gasto: es la que usa la rendición.
    spent_at = db.Column(db.Date, nullable=False, index=True)

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    detail = db.Column(db.String(500), nullable=False)
    payment_method = db.Column(db.String(16), nullable=False, default="CASH")  # CASH / TRANSFER / CARD

    category_id = db.Column(db.BigInteger, db.ForeignKey("cash_categories.id"), nullable=True, index=True)
    cost_type = db.Column(db.String(2), nullable=True)  # CF / CV (snapshot)
    # Stub mensual de un gasto fijo: aparece en el mes hasta que se carga el monto.
    recurring_id = db.Column(db.BigInteger, db.ForeignKey("cash_recurring_expenses.id"), nullable=True, index=True)
    amount_pending = db.Column(db.Boolean, nullable=False, default=False)

    receipt_kind = db.Column(db.String(16), nullable=False)  # INVOICE / OTHER
    invoice_number = db.Column(db.String(32), nullable=True)  # 00001-00001234
    issuer_cuit = db.Column(db.String(11), nullable=True, index=True)
    # Detalle fiscal de la factura (libro de IVA compras). Solo las facturas A dan crédito fiscal:
    # para B/C no se guardan neto ni IVA. Las facturas viejas no tienen `invoice_type`.
    invoice_type = db.Column(db.String(1), nullable=True)  # A / B / C
    net_amount = db.Column(db.Numeric(12, 2), nullable=True)  # neto gravado
    iva_rate = db.Column(db.Numeric(5, 2), nullable=True)  # alícuota (21, 10.5, 27, ...)
    iva_amount = db.Column(db.Numeric(12, 2), nullable=True)  # crédito fiscal
    # Retención/percepción de IVA sufrida (pago a cuenta): resta del IVA a pagar. Solo facturas A.
    iva_withholding = db.Column(db.Numeric(12, 2), nullable=True)
    # Percepción de IIBB sufrida (pago a cuenta del IIBB). Cualquier tipo de factura.
    iibb_perception = db.Column(db.Numeric(12, 2), nullable=True)
    receipt_path = db.Column(db.String(255), nullable=True)  # relativo a UPLOADS_DIR

    status = db.Column(db.String(16), nullable=False, default=EXPENSE_APPROVED, index=True)
    over_limit = db.Column(db.Boolean, nullable=False, default=False)

    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    decided_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    decision_note = db.Column(db.String(255), nullable=True)


class ManualIncome(db.Model):
    """Ingreso de caja cargado a mano (ej. venta de un equipo).

    Los cobros a clientes no se duplican acá: salen de `payments`.
    """

    __tablename__ = "cash_incomes"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    received_at = db.Column(db.Date, nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    method = db.Column(db.String(16), nullable=False, default="CASH")
    detail = db.Column(db.String(500), nullable=False)
    category_id = db.Column(db.BigInteger, db.ForeignKey("cash_categories.id"), nullable=True, index=True)
    cost_type = db.Column(db.String(2), nullable=True)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)


CLOSE_PENDING = "PENDING"
CLOSE_APPROVED = "APPROVED"
CLOSE_REJECTED = "REJECTED"
CLOSE_STATUSES = (CLOSE_PENDING, CLOSE_APPROVED, CLOSE_REJECTED)


class CashClose(db.Model):
    """Rendición de caja (efectivo) de un período: un día, una semana, etc.

    La presenta un operador (PENDING) y un administrador la aprueba o la rechaza. Mientras está
    PENDING o APPROVED el período queda bloqueado: no se pueden cargar ni borrar gastos/ingresos
    con fecha dentro del rango. Los importes son una foto del momento de aprobar.
    """

    __tablename__ = "cash_closes"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    from_date = db.Column(db.Date, nullable=False, index=True)
    to_date = db.Column(db.Date, nullable=False, index=True)

    cash_payments = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    cash_manual_incomes = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    cash_expenses = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    to_render = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    # Efectivo realmente contado y entregado, y su diferencia con lo esperado.
    counted_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    difference = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    note = db.Column(db.String(500), nullable=True)

    status = db.Column(db.String(16), nullable=False, default=CLOSE_PENDING, index=True)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    decided_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    decision_note = db.Column(db.String(255), nullable=True)
