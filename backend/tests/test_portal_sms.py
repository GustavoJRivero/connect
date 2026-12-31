import json
import unittest
from datetime import timedelta
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.exc import IntegrityError

from app.acl import init_acl
from app.extensions import db, jwt
from app.models import (
    Client, ClientNotification, ClientPortalAccount, Complaint, Connection, Invoice, Job,
    MpCheckout, Payment, Role, Setting, SmsMessage, User, UserActivity,
)
from app.portal.mp_credit import credit_mp_payment
from app.routes import portal, sms
from app.smartolt.client import SmartOltError
from app.sms import service
from app.sms.smsgate import SmsGateError
from app.sms.text import sms_parts
from app.tasks.queue import JOB_PORTAL_SMS
from app.tasks.worker import _execute_job
from app.timezone import today_local


class PortalSmsTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://",
                               JWT_SECRET_KEY="test" * 12, SMS_SENDING_DISABLED=True)
        db.init_app(self.app)
        jwt.init_app(self.app)
        self.app.register_blueprint(portal.bp)
        self.app.register_blueprint(sms.bp)
        init_acl(self.app)
        self.enterContext(self.app.app_context())
        self.enterContext(patch("app.acl.log_activity"))
        self.enterContext(patch("app.routes.portal_onu.log_activity"))
        self.enterContext(patch("app.routes.portal_onu.smartolt_writes_disabled", return_value=False))
        self.enterContext(patch("app.routes.portal_onu.service.resolve_onu", return_value={"external_id": "demo"}))
        self.wifi = self.enterContext(patch("app.routes.portal_onu.service.set_wifi"))
        self.reboot = self.enterContext(patch("app.routes.portal_onu.service.reboot"))
        self.send = self.enterContext(patch("app.sms.smsgate.send_sms", return_value="test-id"))
        # SQLite requiere el tipo INTEGER para autoincrementar las PK.
        with patch.object(SQLiteTypeCompiler, "visit_BIGINT", return_value="INTEGER"):
            for model in (Role, User, Client, ClientPortalAccount, Connection, Setting, Job, Invoice, Payment,
                          MpCheckout, Complaint, ClientNotification, SmsMessage, UserActivity):
                model.__table__.create(db.engine)
        db.session.add_all([
            Role(id=1, name="admin", is_admin=True),
            User(id=1, username="admin", role_id=1, password_hash="test"),
            User(id=2, username="staff", password_hash="test"),
            Client(id=1, full_name="Prueba", phone="3644-123456"),
            Client(id=2, full_name="Otro cliente"),
            ClientPortalAccount(client_id=1, password_hash="test"),
            Connection(id=3, client_id=1, plan_profile="25M", mikrotik_profile="25M"),
            Connection(id=4, client_id=2, plan_profile="25M", mikrotik_profile="25M"),
        ])
        db.session.commit()
        self.http = self.app.test_client()
        token = create_access_token(identity="portal:1", additional_claims={"typ": "portal", "cid": 1, "auth_version": 1})
        self.headers = {"Authorization": f"Bearer {token}"}

    def config(self, enabled, user=1, **options):
        token = create_access_token(identity=str(user), additional_claims={"typ": "staff", "auth_version": 1})
        return self.http.put("/api/sms/config", json={"portal_alerts": enabled, **options},
                             headers={"Authorization": f"Bearer {token}"})

    def change_wifi(self, band="5", connection=3):
        return self.http.post(f"/api/portal/connections/{connection}/onu/wifi", headers=self.headers,
                              json={"band": band, "ssid": "private-network", "password": "private-key",
                                    "phone": "1122334455"})

    def test_opt_in_and_settings_permissions(self):
        self.assertFalse(service.public_config()["portal_alerts"])
        self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(self.config(True, user=2).status_code, 403)
        self.app.config["SMS_SENDING_DISABLED"] = False
        self.assertEqual(self.config(True).status_code, 400)
        self.assertFalse(service.portal_alerts_enabled())
        self.assertEqual(SmsMessage.query.count(), 0)
        self.send.assert_not_called()

    def test_multiple_changes_and_daily_reminder_are_independent(self):
        cfg = self.config(True).get_json()
        self.assertTrue(cfg["portal_alerts"])
        self.assertFalse(cfg["enabled"])
        for band in ("2.4", "5"):
            self.assertEqual(self.change_wifi(band).status_code, 200)
        self.assertEqual(self.http.post("/api/portal/connections/3/onu/reboot", headers=self.headers).status_code, 200)
        self.reboot.assert_called_once()
        self.assertEqual(self.http.post("/api/portal/complaints", headers=self.headers,
                                       json={"connection_id": 3, "detail": "private-complaint"}).status_code, 201)
        with patch.object(ClientPortalAccount, "check_password", return_value=True):
            res = self.http.put("/api/portal/me/password", headers=self.headers,
                                json={"current_password": "private-old", "new_password": "private-new"})
        self.assertEqual(res.status_code, 200)
        rows = SmsMessage.query.order_by(SmsMessage.id).all()
        self.assertEqual(len(rows), 5)
        for msg, event in zip(rows, ("2.4 GHz", "5 GHz", "reinicio", "reclamo", "clave de acceso")):
            self.assertEqual((msg.kind, msg.status, msg.client_id, msg.phone), ("PORTAL", "SIMULATED", 1, "5493644123456"))
            self.assertIn(event, msg.body)
            self.assertNotIn("private-", msg.body)
            self.assertEqual(sms_parts(msg.body), 1)
        self.assertEqual(service._recently_notified(cfg, today_local()), set())
        reminder = dict(kind="REMINDER", client_id=1, send_date=today_local(), phone="test", body="test")
        db.session.add(SmsMessage(**reminder))
        db.session.commit()
        db.session.add(SmsMessage(**reminder))
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        self.send.assert_not_called()

    def test_no_alert_for_reads_failures_or_wrong_account(self):
        self.config(True)
        self.assertEqual(self.http.get("/api/portal/connections", headers=self.headers).status_code, 200)
        self.assertEqual(self.http.post("/api/portal/notifications/read-all", headers=self.headers).status_code, 200)
        self.assertEqual(self.change_wifi(connection=4).status_code, 404)
        self.assertEqual(self.change_wifi("invalid").status_code, 400)
        self.wifi.side_effect = SmartOltError("unavailable")
        self.assertEqual(self.change_wifi().status_code, 502)
        self.assertEqual(SmsMessage.query.count(), 0)

    def test_approved_portal_payment_notified_once(self):
        self.config(True)
        payment = {"external_reference": "cli:1", "status": "approved", "transaction_amount": 100}
        with patch("app.portal.mp_credit.get_payment", return_value=payment), patch("app.portal.mp_credit.allocate_payment"):
            self.assertEqual(credit_mp_payment("123")["status"], "credited")
            self.assertEqual(credit_mp_payment("123", expected_client_id=1)["status"], "duplicate")
        self.assertIn("pago", SmsMessage.query.one().body)

    def queue_change(self):
        self.app.config["SMS_SENDING_DISABLED"] = False
        res = self.config(True, server_url="https://example.invalid", username="demo", password="test")
        self.assertEqual(res.status_code, 200, res.get_json())
        self.assertEqual(self.change_wifi().status_code, 200)
        self.send.assert_not_called()
        job = Job.query.filter_by(job_type=JOB_PORTAL_SMS).one()
        self.assertEqual(json.loads(job.payload_json), {"message_id": SmsMessage.query.one().id})
        return job

    def test_worker_sends_once(self):
        job = self.queue_change()
        self.assertEqual(_execute_job(self.app, job)["status"], "SENT")
        self.assertEqual(_execute_job(self.app, job)["status"], "skipped")
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[3], "5493644123456")
        self.assertNotIn("private-", self.send.call_args.args[4])

    def test_same_text_once_per_client_and_local_day(self):
        job = self.queue_change()
        self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(Job.query.count(), 1)
        self.assertEqual(_execute_job(self.app, job)["status"], "SENT")
        self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(self.change_wifi("2.4").status_code, 200)
        self.assertEqual(Job.query.count(), 2)
        with patch("app.sms.portal_alerts.today_local", return_value=today_local() + timedelta(days=1)):
            self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(Job.query.count(), 3)
        self.assertEqual(SmsMessage.query.count(), 3)

    def test_same_day_reminders_match_preview_by_text(self):
        today = today_local()
        db.session.add(Invoice(client_id=1, invoice_type="X", issuer_cuit="demo", point_of_sale=1,
                               status="ISSUED", total=100, due_date=today - timedelta(days=3)))
        db.session.commit()
        service.save_config({"enabled": True, "template": "Saldo: {importe}", "repeat_days": 7})
        self.assertEqual(service.run_reminders(today)["sent"], 1)
        self.assertEqual(service.preview(service.config(), today)["pending_count"], 0)
        self.assertEqual(service.run_reminders(today)["sent"], 0)
        service.save_config({"template": "Nuevo aviso: {importe}"})
        self.assertEqual(service.preview(service.config(), today)["pending_count"], 1)
        self.assertEqual(service.run_reminders(today)["sent"], 1)
        self.assertEqual(service.run_reminders(today + timedelta(days=1))["sent"], 0)
        self.assertEqual(service.run_reminders(today + timedelta(days=7))["sent"], 1)

    def test_confirmed_failure_does_not_block_another_attempt(self):
        job = self.queue_change()
        self.send.side_effect = SmsGateError("No enviado")
        self.assertEqual(_execute_job(self.app, job)["status"], "FAILED")
        self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(Job.query.count(), 2)

    def test_uncertain_delivery_not_repeated(self):
        job = self.queue_change()
        self.send.side_effect = SmsGateError("timeout", uncertain=True)
        self.assertEqual(_execute_job(self.app, job)["status"], "UNKNOWN")
        self.assertEqual(_execute_job(self.app, job)["status"], "skipped")
        self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(Job.query.count(), 1)
        self.send.assert_called_once()

    def test_disabled_before_worker_runs(self):
        job = self.queue_change()
        self.assertEqual(self.config(False).status_code, 200)
        self.assertEqual(_execute_job(self.app, job)["status"], "FAILED")
        self.send.assert_not_called()

    def test_phone_changed_before_delivery(self):
        job = self.queue_change()
        db.session.get(Client, 1).phone = "3644654321"
        db.session.commit()
        self.assertEqual(_execute_job(self.app, job)["status"], "FAILED")
        self.send.assert_not_called()

    def test_queue_failure_does_not_undo_committed_complaint(self):
        self.app.config["SMS_SENDING_DISABLED"] = False
        self.config(True, server_url="https://example.invalid", username="demo", password="test")
        with patch("app.sms.portal_alerts.enqueue_job", side_effect=RuntimeError("queue unavailable")), \
                self.assertLogs("app.sms.portal_alerts", level="ERROR"):
            res = self.http.post("/api/portal/complaints", headers=self.headers,
                                 json={"connection_id": 3, "detail": "Reclamo de prueba"})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Complaint.query.count(), 1)
        self.assertEqual(SmsMessage.query.count(), 0)
        self.send.assert_not_called()

    def test_missing_phone_does_not_block_change(self):
        self.config(True)
        db.session.get(Client, 1).phone = None
        db.session.commit()
        self.assertEqual(self.change_wifi().status_code, 200)
        self.assertEqual(SmsMessage.query.one().status, "FAILED")
        self.send.assert_not_called()
