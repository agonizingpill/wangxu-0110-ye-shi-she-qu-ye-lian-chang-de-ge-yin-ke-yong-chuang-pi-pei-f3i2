"""Capture immutable actual isolation readings and independent verification."""
from dataclasses import dataclass
from hashlib import sha256
import json

from runtime.errors import BusinessError
from domain import input_fields as parse, rooms


@dataclass(frozen=True)
class Capture:
    code: str
    room: str
    layout: str
    day: str
    inspector: str
    source_level: float
    indoor_level: float | None
    adjoining_level: float

    @classmethod
    def read(cls, body):
        layout = body["layout"]
        if layout not in {"basic", "spectral"}:
            raise BusinessError("Unknown calibrated reading layout", 400)
        reference = parse.number(body["source_level"], "source level", 25, 120)
        adjacent = parse.number(body["adjoining_level"], "adjoining level", 10, 110)
        room_level = body.get("indoor_level")
        if layout == "spectral":
            room_level = parse.number(room_level, "indoor level", 15, 120)
        elif room_level is not None:
            raise BusinessError("Basic readings cannot contain the spectral room channel", 400)
        if adjacent > reference or (room_level is not None and adjacent > room_level):
            raise BusinessError("Adjoining reading cannot exceed its calibrated source")
        return cls(
            parse.identifier(body["code"], "sound reading"),
            parse.identifier(body["room"], "room"),
            layout,
            parse.day(body["day"]),
            parse.words(body["inspector"], "inspector", maximum=50),
            reference,
            room_level,
            adjacent,
        )

    def fingerprint(self):
        vector = (self.room, self.layout, self.day, self.inspector, self.source_level,
                  self.indoor_level, self.adjoining_level)
        return sha256(json.dumps(vector).encode()).hexdigest()


def get(conn, name):
    row = conn.execute("SELECT * FROM sound_readings WHERE code=?", (name,)).fetchone()
    return parse.require_row(row, "Isolation reading")


def record(conn, body, _role):
    item = Capture.read(body)
    physical = rooms.room(conn, item.room)
    if not physical["enabled"]:
        raise BusinessError("Disabled room cannot receive a new measurement")
    if conn.execute("SELECT 1 FROM sound_readings WHERE checksum=?", (item.fingerprint(),)).fetchone():
        raise BusinessError("Exact physical reading has already been registered")
    conn.execute(
        "INSERT INTO sound_readings (code,room,layout,day,inspector,source_level,indoor_level,adjoining_level,status,checksum) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (item.code, item.room, item.layout, item.day, item.inspector, item.source_level,
         item.indoor_level, item.adjoining_level, "pending", item.fingerprint()),
    )
    return get(conn, item.code)


def verify(conn, body, _role):
    row = get(conn, body["reading"])
    if row["status"] != "pending":
        raise BusinessError("Only pending readings can be verified")
    witness = parse.words(body["witness"], "verifier", maximum=50)
    if witness.casefold() == row["inspector"].casefold():
        raise BusinessError("Recorded and verifying inspectors must differ")
    if body["checksum"] != row["checksum"]:
        raise BusinessError("Physical reading checksum changed")
    conn.execute("UPDATE sound_readings SET status='verified',verified_by=? WHERE code=?", (witness,row["code"]))
    return get(conn, row["code"])


def retire(conn, body, _role):
    row = get(conn, body["reading"])
    if row["status"] == "retired":
        raise BusinessError("Reading is already retired")
    conn.execute("UPDATE sound_readings SET status='retired' WHERE code=?", (row["code"],))
    return {"reading": row["code"], "status": "retired"}


def listing(conn, body, _role):
    code = parse.identifier(body["room"], "room")
    rooms.room(conn, code)
    include_retired = parse.flag(body.get("include_retired", False), "include retired")
    return {"room": code, "measurements": conn.execute(
        "SELECT * FROM sound_readings WHERE room=? AND (? OR status!='retired') ORDER BY day DESC,code",
        (code, include_retired),
    ).fetchall()}


def attenuation(row, contract_layout, permits_basic):
    if row["layout"] == contract_layout:
        if contract_layout == "spectral":
            return min(row["source_level"], row["indoor_level"]) - row["adjoining_level"], "native"
        return row["source_level"] - row["adjoining_level"], "native"
    if contract_layout == "spectral" and row["layout"] == "basic" and permits_basic:
        # The conservative conversion subtracts the known upper calibration tolerance.
        return row["source_level"] - row["adjoining_level"] - 3.0, "converted"
    raise BusinessError("Measurement layout cannot satisfy this contract")


def verification_report(conn, body, _role):
    reading = get(conn, parse.identifier(body["reading"], "reading"))
    if reading["verified_by"] is None:
        raise BusinessError("This capture has no independent verification")
    loss, source = attenuation(reading, reading["layout"], False)
    return {
        "reading": reading["code"],
        "room": reading["room"],
        "inspector": reading["inspector"],
        "verified_by": reading["verified_by"],
        "checksum": reading["checksum"],
        "reading_date": reading["day"],
        "actual_loss": round(loss, 4),
        "layout_source": source,
        "usable": reading["status"] == "verified",
    }
