import unittest
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token

from app.acl import init_acl
from app.extensions import db, jwt
from app.models import Client, Connection, Role, User
from app.models.client_portal import ClientNotification, ClientPortalAccount
from app.models.complaint import Complaint
from app.models.invoice import Invoice
from app.routes import clients, portal


URL = "/api/clients/1/portal/preview"


class PortalPreviewTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", JWT_SECRET_KEY="test" * 12)
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(clients.bp)
        app.register_blueprint(portal.bp)
        init_acl(app)
        self.enterContext(app.app_context())
        self.enterContext(patch("app.acl.log_activity"))
        self.audit = self.enterContext(patch("app.routes.clients.log_activity"))
        self.http = app.test_client()
        for model in (Role, User, Client, ClientPortalAccount, Connection, Invoice, Complaint, ClientNotification):
            model.__table__.create(db.engine)
        db.session.add_all([
            Role(id=1, name="admin", is_admin=True),
            Role(id=2, name="staff", permissions='{"clients":["view","edit"]}'),
            User(id=1, username="admin", role_id=1, password_hash="test"),
            User(id=2, username="staff", role_id=2, password_hash="test"),
        ])
        for cid in (1, 2):
            db.session.add_all([
                Client(id=cid, full_name=f"Cliente {cid}"),
                ClientPortalAccount(client_id=cid, password_hash="private-hash"),
                Connection(id=cid, client_id=cid, plan_profile="25M", mikrotik_profile="25M",
                           pppoe_password_value="private-pppoe"),
                Complaint(id=cid, client_id=cid, connection_id=cid, detail=f"Reclamo {cid}"),
                ClientNotification(id=cid, client_id=cid, title=f"Aviso {cid}"),
            ])
            self.invoice(cid, cid)
        self.invoice(3, 1, status="DRAFT")
        self.invoice(4, 1, deleted=True)
        db.session.commit()

    def invoice(self, invoice_id, cid, status="ISSUED", deleted=False):
        db.session.add(Invoice(
            id=invoice_id, client_id=cid, invoice_type="X", issuer_cuit="test", point_of_sale=1,
            status=status, total=100, paid_total=25, notes="private-note", is_deleted=deleted,
        ))

    def headers(self, user=1, typ="staff", version=1):
        claims = {"typ": typ, "auth_version": version}
        if typ == "portal":
            claims["cid"] = user
        token = create_access_token(identity=str(user), additional_claims=claims)
        return {"Authorization": f"Bearer {token}"}

    def test_admin_gets_only_selected_account_and_no_session(self):
        response = self.http.get(URL, headers=self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.cache_control.no_store)
        data = response.get_json()
        self.assertEqual(data["profile"]["id"], 1)
        summary = data["summary"]
        self.assertEqual(summary["debt"], "75.00")
        self.assertEqual(summary["unread_notifications"], 1)
        self.assertEqual(summary["recent_invoices"], data["invoices"])
        for rows in (data["invoices"], data["complaints"], data["notifications"], summary["connections"]):
            self.assertEqual([row["id"] for row in rows], [1])
        for field in ("private-", "password", "token", "pppoe"):
            self.assertNotIn(field, response.get_data(as_text=True))
        self.audit.assert_called_once()
        event = self.audit.call_args.kwargs
        self.assertEqual((event["action"], event["user"].id, event["ref_id"]), ("PORTAL_PREVIEW", 1, 1))
        db.session.remove()
        account = db.session.get(ClientPortalAccount, 1)
        self.assertIsNone(account.last_login_at)
        self.assertEqual(account.auth_version, 1)
        self.assertIsNone(db.session.get(ClientNotification, 1).read_at)

    def test_requires_active_admin_session(self):
        self.assertEqual(self.http.get(URL).status_code, 401)
        self.assertEqual(self.http.get(URL, headers=self.headers(user=2)).status_code, 403)
        self.assertEqual(self.http.get(URL, headers=self.headers(typ="portal")).status_code, 401)
        self.assertEqual(self.http.get(URL, headers=self.headers(version=2)).status_code, 401)
        db.session.get(User, 1).is_active = False
        db.session.commit()
        self.assertEqual(self.http.get(URL, headers=self.headers()).status_code, 401)
        self.audit.assert_not_called()

    def test_rejects_unavailable_accounts(self):
        client = db.session.get(Client, 1)
        account = db.session.get(ClientPortalAccount, 1)
        client.is_active = False
        db.session.commit()
        self.assertEqual(self.http.get(URL, headers=self.headers()).status_code, 404)
        client.is_active = True
        client.status = "RETIRED"
        db.session.commit()
        self.assertEqual(self.http.get(URL, headers=self.headers()).status_code, 404)
        client.status = "ACTIVE"
        account.is_enabled = False
        db.session.commit()
        self.assertEqual(self.http.get(URL, headers=self.headers()).status_code, 403)
        db.session.delete(account)
        db.session.commit()
        self.assertEqual(self.http.get(URL, headers=self.headers()).status_code, 403)
        self.audit.assert_not_called()

    def test_staff_cannot_act_as_customer(self):
        self.assertEqual(self.http.post(URL, headers=self.headers()).status_code, 405)
        self.assertEqual(self.http.post("/api/portal/notifications/read-all", headers=self.headers()).status_code, 403)
        self.assertIsNone(db.session.get(ClientNotification, 1).read_at)
        headers = self.headers(typ="portal")
        for path in ("notifications", "complaints", "connections"):
            response = self.http.get(f"/api/portal/{path}", headers=headers)
            self.assertEqual([row["id"] for row in response.get_json()], [1])
