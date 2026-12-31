import io
import unittest
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import create_access_token

from app.acl import init_acl
from app.extensions import db, jwt
from app.migration.onu_serials import MAX_BYTES, parse_csv
from app.models import Client, Connection, Role, User
from app.routes.settings import bp


HEADER = "nombre,ponsn,userpppoe\n"
URL = "/api/settings/migration/onu-serials/"


class OnuSerialImportTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://", JWT_SECRET_KEY="test" * 12)
        db.init_app(app)
        jwt.init_app(app)
        app.register_blueprint(bp)
        init_acl(app)
        self.enterContext(patch("app.acl.log_activity"))
        self.enterContext(app.app_context())
        for model in (Role, User, Client, Connection):
            model.__table__.create(db.engine)
        self.http = app.test_client()
        db.session.add_all([
            Role(id=1, name="admin", is_admin=True),
            User(id=1, role_id=1, username="admin", password_hash="test"),
            User(id=2, username="staff", password_hash="test"),
            Client(id=1, full_name="Cliente de prueba"),
        ])
        self.connection(1, "00240")
        self.connection(2, "240", "GPON00000001")
        db.session.commit()

    def connection(self, cid, username, sn=None, status="ACTIVE"):
        db.session.add(Connection(
            id=cid, client_id=1, pppoe_username=username, pon_sn=sn, status=status,
            plan_profile="25M", mikrotik_profile="25M",
        ))

    def post(self, rows, action="preview", preview_id=None, user=1):
        data = {"file": (io.BytesIO((HEADER + rows).encode()), "onus.csv")}
        if preview_id is not None:
            data["preview_id"] = preview_id
        token = create_access_token(identity=str(user), additional_claims={"typ": "staff", "auth_version": 1})
        db.session.remove()
        return self.http.post(URL + action, data=data, headers={"Authorization": f"Bearer {token}"})

    def test_exact_match_and_repeat(self):
        csv = "Nombre,gpon001461d8,00240\nNombre,GPON00000001,240"
        preview = self.post(csv).get_json()
        self.assertEqual([r["status"] for r in preview["rows"]], ["ready", "same"])
        self.assertIsNone(db.session.get(Connection, 1).pon_sn)
        self.assertEqual(self.post(csv, "apply", preview["preview_id"]).get_json(), {"updated": 1})
        self.assertEqual(db.session.get(Connection, 1).pon_sn, "GPON001461D8")
        self.assertEqual(db.session.get(Connection, 2).pon_sn, "GPON00000001")
        second = self.post(csv).get_json()
        self.assertEqual(self.post(csv, "apply", second["preview_id"]).get_json(), {"updated": 0})

    def test_never_overwrites_or_reuses_sn(self):
        csv = "A,GPON00000001,00240\nB,GPON00000002,240"
        preview = self.post(csv).get_json()
        self.assertTrue(all(r["status"] == "review" for r in preview["rows"]))
        self.assertEqual(self.post(csv, "apply", preview["preview_id"]).get_json(), {"updated": 0})
        self.assertIsNone(db.session.get(Connection, 1).pon_sn)
        self.assertEqual(db.session.get(Connection, 2).pon_sn, "GPON00000001")

    def test_ambiguous_or_incomplete(self):
        self.connection(3, "shared")
        self.connection(4, "shared")
        self.connection(5, "disabled", status="DISABLED")
        self.connection(6, None)
        db.session.commit()
        for csv in (
            "A,GPON00000002,00240\nB,GPON00000003,00240",
            "A,4857544300112233,00240\nB,HWTC00112233,unknown",
            "A,GPON00000002,shared",
            "A,GPON00000002,disabled",
            "A,GPON00000002,6",
            "Cliente de prueba,GPON00000002,",
            "Cliente de prueba,GPON00000002,unknown",
            "A,,00240",
            "A,NO-ES-SN,00240",
        ):
            with self.subTest(csv=csv):
                rows = self.post(csv).get_json()["rows"]
                self.assertTrue(all(r["status"] == "review" for r in rows))

    def test_stale_preview_rejects_the_whole_import(self):
        self.connection(3, "other")
        db.session.commit()
        csv = "A,GPON00000002,00240\nB,GPON00000003,other"
        preview = self.post(csv).get_json()
        db.session.get(Connection, 3).pon_sn = "GPON00000004"
        db.session.commit()
        self.assertEqual(self.post(csv, "apply", preview["preview_id"]).status_code, 409)
        self.assertIsNone(db.session.get(Connection, 1).pon_sn)
        self.assertEqual(db.session.get(Connection, 3).pon_sn, "GPON00000004")

    def test_requires_admin_and_matching_preview(self):
        csv = "A,GPON00000002,00240"
        self.assertEqual(self.post(csv, user=2).status_code, 403)
        self.assertEqual(self.post(csv, "apply", user=2).status_code, 403)
        self.assertEqual(self.post(csv, "apply").status_code, 400)
        preview = self.post(csv).get_json()
        self.assertEqual(self.post("A,GPON00000003,00240", "apply", preview["preview_id"]).status_code, 409)
        self.assertIsNone(db.session.get(Connection, 1).pon_sn)

    def test_csv_format(self):
        rows = parse_csv('\ufeffuserpppoe;nombre;ponsn\r\n00240;"Pérez; Ana";GPON00000002'.encode())
        self.assertEqual(rows[0]["name"], "Pérez; Ana")
        self.assertEqual(rows[0]["username"], "00240")
        for raw in (b"", b"\xff", HEADER.encode(), b"nombre,ponsn\nA,B", b"x" * (MAX_BYTES + 1)):
            with self.assertRaises(ValueError):
                parse_csv(raw)
        self.assertEqual(self.post("A,GPON00000002,00240,extra").status_code, 400)
