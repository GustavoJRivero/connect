import unittest
from datetime import date
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token

from app.acl import init_acl
from app.afip.wsfe import AfipIntegrationError, AfipIssuedInvoice
from app.billing.convert_x_to_b import _convert_one_invoice
from app.billing.pdf import client_visible_invoice_notes
from app.extensions import db, jwt
from app.models import Client, Role, User
from app.models.client_credit import ClientCreditMovement
from app.models.invoice import Invoice
from app.models.payment import Payment, PaymentAllocation
from app.models.setting import Setting
from app.models.system_log import SystemLog
from app.routes import invoices


AFIP_CFG = {
    "enabled": True,
    "env": "HOMOLOGACION",
    "cuit": "30716906333",
    "cert_path": "",
    "key_path": "",
    "cert_pem": "",
    "key_pem": "",
    "iva_percent_default": "21",
}


class FiscalIssueRetryTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", JWT_SECRET_KEY="test" * 12)
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(invoices.bp)
        init_acl(app)
        self.enterContext(app.app_context())
        self.enterContext(patch("app.acl.log_activity"))
        self.enterContext(patch("app.routes.invoices._afip_config", return_value=AFIP_CFG))
        def commit_like_prod_log(**_kwargs):
            db.session.commit()

        self.enterContext(patch("app.routes.invoices.slog", side_effect=commit_like_prod_log))
        self.enterContext(patch("app.billing.convert_x_to_b.slog", side_effect=commit_like_prod_log))
        self.enterContext(patch("app.portal.notify.notify_invoice_issued"))
        self.http = app.test_client()
        for model in (
            Role,
            User,
            Client,
            Invoice,
            Setting,
            SystemLog,
            Payment,
            PaymentAllocation,
            ClientCreditMovement,
        ):
            model.__table__.create(db.engine)
        db.session.add_all(
            [
                Role(id=1, name="admin", is_admin=True),
                User(id=1, username="admin", role_id=1, password_hash="test"),
                Client(id=1, full_name="Cliente Final", iva_condition=5, dni="30111222"),
            ]
        )
        db.session.commit()

    def headers(self):
        token = create_access_token(identity="1", additional_claims={"typ": "staff", "auth_version": 1})
        return {"Authorization": f"Bearer {token}"}

    def add_invoice(self, **kwargs):
        data = dict(
            id=10,
            client_id=1,
            invoice_type="X",
            issuer_cuit="30716906333",
            point_of_sale=2,
            cbte_number=15,
            issue_date=date(2026, 12, 1),
            due_date=date(2026, 12, 11),
            total=1210,
            paid_total=0,
            status="ISSUED",
            notes="Servicio diciembre",
        )
        data.update(kwargs)
        inv = Invoice(**data)
        db.session.add(inv)
        db.session.commit()
        return inv

    def test_failed_conversion_keeps_receipt_x_and_allows_retry(self):
        self.add_invoice()

        with patch("app.routes.invoices.AfipWsfeClient") as client_cls:
            client_cls.return_value.issue_invoice.side_effect = AfipIntegrationError(
                "wsfe_http_error: DH_KEY_TOO_SMALL"
            )
            with self.assertRaises(RuntimeError):
                _convert_one_invoice(inv=db.session.get(Invoice, 10), issue=True)

        inv = db.session.get(Invoice, 10)
        self.assertEqual(inv.invoice_type, "X")
        self.assertEqual(inv.cbte_number, 15)
        self.assertIsNone(inv.cae)
        self.assertEqual(inv.status, "ISSUED")
        self.assertEqual(inv.notes, "Servicio diciembre")

        issued = AfipIssuedInvoice(
            cbte_number=88,
            cae="71234567890123",
            cae_due_date=date(2026, 12, 21),
            result="A",
            obs=[],
        )
        with patch("app.routes.invoices.AfipWsfeClient") as client_cls:
            client_cls.return_value.issue_invoice.return_value = issued
            response = self.http.post("/api/invoices/10/issue", headers=self.headers())

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_json()
        self.assertEqual(body["invoice_type"], "B")
        self.assertEqual(body["cae"], "71234567890123")
        self.assertEqual(body["cbte_number"], 88)
        self.assertNotIn("Convertido de recibo X", body.get("notes") or "")

    def test_stuck_b_without_cae_can_be_retried(self):
        self.add_invoice(
            invoice_type="B",
            cbte_number=None,
            notes="Servicio diciembre\nConvertido de recibo X a Factura B (mismo comprobante).",
        )

        issued = AfipIssuedInvoice(
            cbte_number=89,
            cae="71234567890124",
            cae_due_date=date(2026, 12, 21),
            result="A",
            obs=[],
        )
        with patch("app.routes.invoices.AfipWsfeClient") as client_cls:
            client_cls.return_value.issue_invoice.return_value = issued
            response = self.http.post("/api/invoices/10/issue", headers=self.headers())

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        body = response.get_json()
        self.assertEqual(body["invoice_type"], "B")
        self.assertEqual(body["cae"], "71234567890124")
        self.assertEqual(body["status"], "ISSUED")

    def test_internal_conversion_note_is_hidden_from_pdf_observations(self):
        notes = "Pago en efectivo\nConvertido de recibo X a Factura B (mismo comprobante)."
        self.assertEqual(client_visible_invoice_notes(notes), "Pago en efectivo")
        self.assertIsNone(
            client_visible_invoice_notes("Convertido de recibo X a Factura A (mismo comprobante).")
        )
        self.assertEqual(client_visible_invoice_notes("Observación del cliente"), "Observación del cliente")
