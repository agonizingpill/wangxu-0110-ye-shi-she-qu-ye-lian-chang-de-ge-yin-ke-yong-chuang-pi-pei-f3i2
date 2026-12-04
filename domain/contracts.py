"""Activate feature contracts atomically and classify rooms needing review."""
from dataclasses import dataclass
from datetime import date

from runtime.errors import BusinessError
from domain import input_fields as parse, measurements, rooms


@dataclass(frozen=True)
class Contract:
    name: str
    layout: str
    max_age_days: int
    minimum_loss: float
    permits_basic: bool

    @classmethod
    def read(cls, body):
        layout = body["layout"]
        if layout not in {"basic", "spectral"}:
            raise BusinessError("Unrecognized feature layout", 400)
        convert = parse.flag(body.get("permits_basic", False), "permits basic")
        if layout == "basic" and convert:
            raise BusinessError("Basic contracts have no backwards conversion")
        return cls(
            parse.identifier(body["name"], "contract"),
            layout,
            parse.whole(body["max_age_days"], "maximum reading age", 1, 180),
            parse.number(body["minimum_loss"], "minimum attenuation", 1, 80),
            convert,
        )


def get(conn, name):
    return parse.require_row(
        conn.execute("SELECT * FROM feature_contracts WHERE name=?", (name,)).fetchone(), "Feature contract",
    )


def active(conn):
    row = conn.execute("SELECT * FROM feature_contracts WHERE status='active'").fetchone()
    if row is None:
        raise BusinessError("There is no active rehearsal feature contract", 503)
    return row


def create(conn, body, _role):
    contract = Contract.read(body)
    conn.execute(
        "INSERT INTO feature_contracts(name,layout,max_age_days,minimum_loss,status,permits_basic)"
        " VALUES(?,?,?,?, 'draft', ?)",
        (contract.name, contract.layout, contract.max_age_days, contract.minimum_loss, contract.permits_basic),
    )
    return get(conn, contract.name)


def publish(conn, body, _role):
    value = get(conn, body["contract"])
    if value["status"] != "draft":
        raise BusinessError("Only a draft feature contract can be activated")
    before = conn.execute("SELECT name,epoch FROM feature_contracts WHERE status='active'").fetchone()
    if body.get("previous") != (before["name"] if before else None):
        raise BusinessError("Current feature contract differs from activation expectation")
    epoch = (before["epoch"] + 1) if before else 1
    if before:
        conn.execute("UPDATE feature_contracts SET status='retired' WHERE name=?", (before["name"],))
    conn.execute("UPDATE feature_contracts SET status='active',epoch=? WHERE name=?", (epoch, value["name"]))
    return get(conn, value["name"])


def bind(conn, body, _role):
    contract = active(conn)
    if body["contract"] != contract["name"]:
        raise BusinessError("Feature bindings must reference the current contract")
    physical = rooms.room(conn, body["room"])
    reading = measurements.get(conn, body["reading"])
    if reading["status"] != "verified" or reading["room"] != physical["code"]:
        raise BusinessError("A verified reading must be bound to its physical room")
    measurements.attenuation(reading, contract["layout"], contract["permits_basic"])
    conn.execute(
        "INSERT INTO feature_bindings VALUES(?,?,?,?) ON CONFLICT(contract,room) DO UPDATE SET "
        "reading=excluded.reading,bound_epoch=excluded.bound_epoch",
        (contract["name"], physical["code"], reading["code"], contract["epoch"]),
    )
    return {"contract": contract["name"], "epoch": contract["epoch"], "room": physical["code"],
            "reading": reading["code"]}


def assessment(conn, contract, code, target_day):
    attached = conn.execute(
        "SELECT m.*,b.bound_epoch FROM feature_bindings b JOIN sound_readings m ON m.code=b.reading "
        "WHERE b.contract=? AND b.room=?",
        (contract["name"], code),
    ).fetchone()
    if attached is None or attached["bound_epoch"] != contract["epoch"]:
        return {"state": "review", "reason": "missing compatible binding"}
    if attached["status"] != "verified":
        return {"state": "review", "reason": "reading retired"}
    age = (date.fromisoformat(target_day) - date.fromisoformat(attached["day"])).days
    if not 0 <= age <= contract["max_age_days"]:
        return {"state": "review", "reason": "reading outside permitted effective dates"}
    try:
        loss, layout = measurements.attenuation(attached, contract["layout"], contract["permits_basic"])
    except BusinessError:
        return {"state": "review", "reason": "incompatible feature layout"}
    if loss < contract["minimum_loss"]:
        return {"state": "filtered", "reason": "measured isolation below this rehearsal contract"}
    return {"state": "eligible", "loss": round(loss, 4), "layout": layout,
            "age_days": age, "reading": attached["code"]}


def status(conn, _body, _role):
    data = active(conn)
    bindings = conn.execute(
        "SELECT room,reading,bound_epoch FROM feature_bindings WHERE contract=? ORDER BY room",
        (data["name"],),
    ).fetchall()
    return {"contract": data, "bindings": bindings}


def pending(conn, _body, _role):
    return {"review_queue": conn.execute(
        "SELECT opening,epoch,reason,processed FROM acoustic_review_queue ORDER BY epoch DESC,opening"
    ).fetchall()}
