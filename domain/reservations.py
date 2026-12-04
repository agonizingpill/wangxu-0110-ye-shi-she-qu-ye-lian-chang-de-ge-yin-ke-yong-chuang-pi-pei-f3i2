"""Validate snapshots against current records before holding or confirming windows."""
from runtime.errors import BusinessError
from domain import contracts, input_fields as parse, rooms, suggestions


def get(conn, ref):
    return parse.require_row(
        conn.execute("SELECT * FROM commitments WHERE reference=?", (ref,)).fetchone(),
        "Rehearsal commitment",
    )


def current_choice(conn, result_id, opening_id):
    result = suggestions.recorded(conn, result_id)
    choice = suggestions.choice(conn, result_id, opening_id)
    active = contracts.active(conn)
    if (active["name"], active["epoch"]) != (result["contract"], result["epoch"]):
        raise BusinessError("Feature contract changed; search again")
    slot = rooms.opening(conn, opening_id)
    chronology = (
        result["day"],
        result["lower_minute"],
        result["upper_minute"],
        result["group_size"],
        result["minimum_duration"],
        result["district"],
        1,
    )
    if slot["revision"] != choice["opening_revision"] or slot["room_revision"] != choice["room_revision"]:
        raise BusinessError("Opening or room revision changed; search again")
    if not suggestions.suitable(slot, suggestions.Need(*chronology)):
        raise BusinessError("Opening no longer fits the selected rehearsal")
    feature = contracts.assessment(conn, active, slot["room"], result["day"])
    if feature["state"] != "eligible" or feature.get("reading") != choice["reading"]:
        raise BusinessError("Acoustic evidence changed; search again")
    return slot


def event(conn, ref, operation, witness, actor):
    conn.execute(
        "INSERT INTO commitment_history(commitment,event,witness,role) VALUES(?,?,?,?)",
        (ref, operation, witness, actor),
    )


def hold(conn, body, actor):
    identifier = parse.identifier(body["reference"], "commitment")
    group = parse.words(body["group_name"], "ensemble name", maximum=70)
    result = parse.whole(body["result"], "search result", 1, 10**9)
    opening_id = parse.identifier(body["opening"], "opening")
    current_choice(conn, result, opening_id)
    if suggestions.occupied(conn, opening_id):
        raise BusinessError("This window has already been claimed by a rehearsal")
    conn.execute(
        "INSERT INTO commitments(reference,result,opening,group_name,state) VALUES(?,?,?,?,'held')",
        (identifier, result, opening_id, group),
    )
    event(conn, identifier, "held", None, actor)
    return get(conn, identifier)


def confirm(conn, body, actor):
    value = get(conn, body["reference"])
    if value["state"] != "held":
        raise BusinessError("Only a provisional hold can be confirmed")
    current_choice(conn, value["result"], value["opening"])
    witness = parse.identifier(body["acknowledgement"], "rehearsal acknowledgement")
    if conn.execute("SELECT 1 FROM commitments WHERE acknowledgement=?", (witness,)).fetchone():
        raise BusinessError("This physical acknowledgement has already been used")
    conn.execute(
        "UPDATE commitments SET state='confirmed',acknowledgement=? WHERE reference=?",
        (witness, value["reference"]),
    )
    event(conn, value["reference"], "confirmed", witness, actor)
    return get(conn, value["reference"])


def release(conn, body, actor):
    value = get(conn, body["reference"])
    if value["state"] == "released":
        raise BusinessError("Commitment has already been released")
    if value["state"] == "confirmed" and actor != "admin":
        raise BusinessError("A confirmed rehearsal requires a supervisor to release it", 403)
    note = parse.words(body["notice"], "release note", maximum=140)
    conn.execute(
        "UPDATE commitments SET state='released',release_note=? WHERE reference=?",
        (note, value["reference"]),
    )
    event(conn, value["reference"], "released", note, actor)
    return get(conn, value["reference"])


def inspect(conn, body, _role):
    value = get(conn, body["reference"])
    slot = rooms.opening(conn, value["opening"])
    result = suggestions.recorded(conn, value["result"])
    actions = conn.execute(
        "SELECT event,witness,role FROM commitment_history WHERE commitment=? ORDER BY id",
        (value["reference"],),
    ).fetchall()
    return {
        "commitment": value,
        "slot_status": slot["status"],
        "search_contract": result["contract"],
        "changes": actions,
    }


def day_book(conn, body, _role):
    date = parse.day(body["day"])
    district = body.get("district")
    if district is not None:
        district = parse.words(district, "district", maximum=35)
    return {"day": date, "commitments": conn.execute(
        "SELECT c.reference,c.group_name,c.state,c.acknowledgement,c.opening,r.district "
        "FROM commitments c JOIN openings o ON o.code=c.opening JOIN rooms r ON r.code=o.room "
        "WHERE o.day=? AND (? IS NULL OR r.district=?) ORDER BY o.starts,c.reference",
        (date, district, district),
    ).fetchall()}


def unconfirmed(conn, _body, _role):
    return {"holds": conn.execute(
        "SELECT c.reference,c.opening,c.group_name,r.contract,r.epoch "
        "FROM commitments c JOIN availability_results r ON c.result=r.id "
        "WHERE c.state='held' ORDER BY c.reference",
    ).fetchall()}
