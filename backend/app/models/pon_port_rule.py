from sqlalchemy import UniqueConstraint

from ..extensions import db


class PonPortRule(db.Model):
    """CVLAN de una tarjeta y puerto PON, y el servidor PPPoE al que corresponde.

    La usa el instalador al consultar y al autorizar una ONU. El par
    tarjeta/puerto es único en toda la red.
    """

    __tablename__ = "pon_port_rules"
    __table_args__ = (UniqueConstraint("board", "port", name="uq_pon_board_port"),)

    id = db.Column(db.Integer, primary_key=True)
    server_id = db.Column(db.BigInteger, db.ForeignKey("mikrotik_servers.id"), nullable=False, index=True)
    board = db.Column(db.Integer, nullable=False)
    port = db.Column(db.Integer, nullable=False)
    cvlan = db.Column(db.Integer, nullable=False)

    server = db.relationship("MikrotikServer")
