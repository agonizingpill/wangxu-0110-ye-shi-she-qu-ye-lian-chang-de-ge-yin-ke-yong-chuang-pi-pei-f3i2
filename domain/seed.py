"""Reusable example records and an isolated CLI replay."""
import json
from pathlib import Path

from runtime.errors import BusinessError
from domain import contracts, measurements, reservations, rooms, suggestions

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def fixtures(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def seed(conn):
    for draft in fixtures("rooms"):
        if not conn.execute("SELECT 1 FROM rooms WHERE code=?", (draft["code"],)).fetchone():
            rooms.register(conn, draft, "admin")
    for draft in fixtures("openings"):
        if not conn.execute("SELECT 1 FROM openings WHERE code=?", (draft["code"],)).fetchone():
            rooms.publish(conn, draft, "operator")
    for draft in fixtures("readings"):
        if not conn.execute("SELECT 1 FROM sound_readings WHERE code=?", (draft["code"],)).fetchone():
            saved = measurements.record(conn, draft, "operator")
            measurements.verify(conn, {"reading": saved["code"], "witness": "Fleet verifier",
                                       "checksum": saved["checksum"]}, "admin")
    if not conn.execute("SELECT 1 FROM feature_contracts LIMIT 1").fetchone():
        contracts.create(conn, {"name": "FC-BASE", "layout": "spectral", "max_age_days": 30,
                                "minimum_loss": 30, "permits_basic": True}, "admin")
        contracts.publish(conn, {"contract": "FC-BASE"}, "admin")
        for code in ("SOUTH", "EAST", "OLD"):
            contracts.bind(conn, {"contract": "FC-BASE", "room": "ROOM-" + code, "reading": "MIC-" + code}, "operator")
    return {"rooms": len(fixtures("rooms")), "openings": len(fixtures("openings")),
            "readings": len(fixtures("readings"))}


def demo(conn):
    request = {"day": "2026-12-18", "starts": 1140, "ends": 1280,
               "group_size": 6, "minimum_duration": 45, "district": "South"}
    ranked = suggestions.search(conn, request, "viewer")
    draft = {"reference": "HOLD-DEMO", "opening": ranked["choices"][0]["opening"],
             "result": ranked["result"], "group_name": "Park trio"}
    reservations.hold(conn, draft, "operator")
    signed = reservations.confirm(conn, {"reference": draft["reference"], "acknowledgement": "SIGN-DEMO"}, "admin")
    try:
        reservations.hold(conn, dict(draft, reference="DUPLICATE-DEMO"), "operator")
    except BusinessError as error:
        refused = error.payload()
    else:
        raise RuntimeError("Duplicate rehearsal claim was accepted")
    return {"search": ranked, "confirmed": dict(signed), "conflict": refused}
