"""Maintain physical rooms and publish independently versioned night windows."""
from dataclasses import dataclass

from runtime.errors import BusinessError
from domain import input_fields as parse

NIGHT_START = 18 * 60


@dataclass(frozen=True)
class Facility:
    code: str
    name: str
    district: str
    capacity: int
    night_allowed: bool

    @classmethod
    def read(cls, fields):
        return cls(
            parse.identifier(fields["code"], "room"),
            parse.words(fields["name"], "room name"),
            parse.words(fields["district"], "district", maximum=35),
            parse.whole(fields["capacity"], "room capacity", 1, 40),
            parse.flag(fields["night_allowed"], "night policy"),
        )


@dataclass(frozen=True)
class Opening:
    code: str
    room: str
    day: str
    starts: int
    ends: int

    @classmethod
    def read(cls, fields):
        start, end = parse.minute_interval(fields["starts"], fields["ends"])
        return cls(
            parse.identifier(fields["code"], "opening"),
            parse.identifier(fields["room"], "room"),
            parse.day(fields["day"]),
            start,
            end,
        )


def room(conn, code):
    record = conn.execute("SELECT * FROM rooms WHERE code=?", (code,)).fetchone()
    return parse.require_row(record, "Rehearsal room")


def opening(conn, code):
    record = conn.execute(
        "SELECT o.*, r.name, r.district, r.capacity, r.enabled, r.night_allowed, "
        "r.revision AS room_revision FROM openings o JOIN rooms r ON r.code=o.room WHERE o.code=?",
        (code,),
    ).fetchone()
    return parse.require_row(record, "Rehearsal opening")


def register(conn, body, _role):
    value = Facility.read(body)
    conn.execute(
        "INSERT INTO rooms(code,name,district,capacity,night_allowed) VALUES(?,?,?,?,?)",
        (value.code, value.name, value.district, value.capacity, value.night_allowed),
    )
    return room(conn, value.code)


def publish(conn, body, _role):
    slot = Opening.read(body)
    physical = room(conn, slot.room)
    if not physical["enabled"]:
        raise BusinessError("Disabled room cannot advertise an opening")
    if slot.ends > NIGHT_START and not physical["night_allowed"]:
        raise BusinessError("Room is unavailable for night rehearsal")
    overlap = conn.execute(
        "SELECT code FROM openings WHERE room=? AND day=? AND starts<? AND ends>? LIMIT 1",
        (slot.room, slot.day, slot.ends, slot.starts),
    ).fetchone()
    if overlap:
        raise BusinessError("Physical room windows overlap")
    conn.execute(
        "INSERT INTO openings(code,room,day,starts,ends) VALUES (?,?,?,?,?)",
        (slot.code, slot.room, slot.day, slot.starts, slot.ends),
    )
    return opening(conn, slot.code)


def update_room(conn, body, _role):
    physical = room(conn, body["room"])
    revision = parse.whole(body["revision"], "room revision", 1, 99999)
    if revision != physical["revision"]:
        raise BusinessError("Room revision has changed")
    capacity = parse.whole(body["capacity"], "room capacity", 1, 40)
    policy = parse.flag(body["night_allowed"], "night policy")
    enabled = parse.flag(body["enabled"], "room enabled")
    conn.execute(
        "UPDATE rooms SET capacity=?,night_allowed=?,enabled=?,revision=revision+1 WHERE code=?",
        (capacity, policy, enabled, physical["code"]),
    )
    return room(conn, physical["code"])


def set_status(conn, body, _role):
    slot = opening(conn, body["opening"])
    revision = parse.whole(body["revision"], "opening revision", 1, 99999)
    if revision != slot["revision"]:
        raise BusinessError("Opening revision has changed")
    should_close = parse.flag(body["blocked"], "blocked")
    status = "blocked" if should_close else "open"
    if slot["status"] == status:
        raise BusinessError("Opening is already in the requested state")
    if not should_close and (not slot["enabled"] or (slot["ends"] > NIGHT_START and not slot["night_allowed"])):
        raise BusinessError("Current room policy blocks reopening")
    if should_close and conn.execute(
        "SELECT 1 FROM commitments WHERE opening=? AND state='confirmed'", (slot["code"],),
    ).fetchone():
        raise BusinessError("A confirmed session must be released before closure")
    note = parse.words(body["detail"], "interruption reason")
    conn.execute("UPDATE openings SET status=?,revision=revision+1 WHERE code=?", (status, slot["code"]))
    conn.execute(
        "INSERT INTO interruptions(room,opening,detail,operation,revision) VALUES(?,?,?,?,?)",
        (slot["room"], slot["code"], note, "closed" if should_close else "reopened", revision + 1),
    )
    return opening(conn, slot["code"])


def openings_for(conn, day, starts, ends):
    return conn.execute(
        "SELECT o.*,r.name,r.district,r.capacity,r.enabled,r.night_allowed,r.revision AS room_revision "
        "FROM openings o JOIN rooms r ON r.code=o.room WHERE o.day=? AND o.starts<? AND o.ends>? "
        "ORDER BY o.starts,o.code",
        (day, ends, starts),
    ).fetchall()


def calendar(conn, body, _role):
    day = parse.day(body["day"])
    return {"day": day, "openings": openings_for(conn, day, 0, 1440)}
