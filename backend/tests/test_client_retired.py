import unittest
from datetime import date, timedelta
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler

from app.acl import init_acl
from app.extensions import db, jwt
from app.models import Client, ClientPortalAccount, Complaint, Connection, Invoice, Role, User
from app.models.installation_order import InstallationOrder
from app.routes import clients, connections
from app.sms import service
from app.timezone import today_local


class ClientRetiredTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", JWT_SECRET_KEY="test" * 12)
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(clients.bp)
        app.register_blueprint(connections.bp)
        init_acl(app)
        self.enterContext(app.app_context())
        self.enterContext(patch("app.acl.log_activity"))
        self.enterContext(patch("app.routes.clients.log_activity"))
        self.enqueue = self.enterContext(patch("app.routes.clients.enqueue_job"))
        self.enqueue.return_value.id = 1
        self.enqueue.return_value.job_type = "MT_DELETE_PPP_SECRET"
        with patch.object(SQLiteTypeCompiler, "visit_BIGINT", return_value="INTEGER"):
            for model in (
                Role, User, Client, ClientPortalAccount, Connection, Invoice,
                Complaint, InstallationOrder,
            ):
                model.__table__.create(db.engine)
        db.session.add_all([
            Role(id=1, name="admin", is_admin=True),
            User(id=1, username="admin", role_id=1, password_hash="test"),
            Client(id=1, full_name="Activo deudor", phone="3644111111", status="ACTIVE", is_active=True),
            Client(id=2, full_name="Retirado deudor", phone="3644222222", status="RETIRED", is_active=False),
            ClientPortalAccount(client_id=1, password_hash="test", is_enabled=True),
            Connection(id=1, client_id=1, plan_profile="25M", mikrotik_profile="25M", status="ACTIVE"),
            Connection(id=2, client_id=2, plan_profile="25M", mikrotik_profile="25M", status="CUT"),
        ])
        due = today_local() - timedelta(days=5)
        for invoice_id, client_id, connection_id in ((10, 1, 1), (20, 2, 2)):
            db.session.add(Invoice(
                id=invoice_id,
                client_id=client_id,
                connection_id=connection_id,
                invoice_type="X",
                issuer_cuit="30716906333",
                point_of_sale=1,
                issue_date=due,
                due_date=due,
                total=1000,
                paid_total=0,
                status="ISSUED",
            ))
        db.session.commit()
        self.http = app.test_client()

    def headers(self):
        token = create_access_token(identity="1", additional_claims={"typ": "staff", "auth_version": 1})
        return {"Authorization": f"Bearer {token}"}

    def test_debtors_filter_excludes_retired_with_pending_debt(self):
        res = self.http.get("/api/clients?debt=debtors&limit=50", headers=self.headers())
        self.assertEqual(res.status_code, 200)
        ids = [item["id"] for item in res.get_json()["items"]]
        self.assertEqual(ids, [1])

        all_res = self.http.get("/api/clients?limit=50", headers=self.headers())
        retired = next(item for item in all_res.get_json()["items"] if item["id"] == 2)
        self.assertEqual(retired["status"], "RETIRED")
        self.assertGreater(float(retired["debt_total"]), 0)

    def test_connection_debtors_filter_excludes_retired(self):
        res = self.http.get("/api/connections?debt=debtors&limit=50", headers=self.headers())
        self.assertEqual(res.status_code, 200)
        ids = [item["id"] for item in res.get_json()["items"]]
        self.assertEqual(ids, [1])

    def test_sms_reminders_skip_retired_with_overdue_debt(self):
        debts = service._debts(today_local())
        self.assertEqual([d.client.id for d in debts], [1])

    def test_retire_marks_client_and_keeps_debt(self):
        res = self.http.post("/api/clients/1/retire", json={}, headers=self.headers())
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["status"], "RETIRED")
        self.assertFalse(body["is_active"])

        client = db.session.get(Client, 1)
        self.assertEqual(client.status, "RETIRED")
        self.assertFalse(client.is_active)
        self.assertEqual(db.session.get(Connection, 1).status, "DISABLED")
        self.assertFalse(db.session.get(ClientPortalAccount, 1).is_enabled)
        invoice = db.session.get(Invoice, 10)
        self.assertEqual(invoice.status, "ISSUED")
        self.assertEqual(float(invoice.total - invoice.paid_total), 1000)

        debtors = self.http.get("/api/clients?debt=debtors&limit=50", headers=self.headers()).get_json()["items"]
        self.assertEqual(debtors, [])
        self.assertEqual(service._debts(date.today()), [])
        self.assertEqual(service._debts(today_local()), [])
