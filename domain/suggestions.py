"""Rank valid room windows while keeping degraded offers explicitly unbookable."""
from dataclasses import dataclass

from runtime.errors import BusinessError
from domain import contracts, experiment, input_fields as parse, rooms


# Weight profiles for the ranking experiment. The control profile reproduces the
# original ordering exactly; the treatment raises the weight of measured acoustic
# isolation and shrinks the district (location) bonus. Candidate eligibility is
# unchanged between profiles -- only the score trade-off moves.
CONTROL_PROFILE = {
    "acoustic": 1.0,
    "timing": 1.0,
    "location": 1.75,
    "recent": 1.0,
    "conversion_penalty": 0.35,
}
SOUND_FIRST_PROFILE = {
    "acoustic": 2.0,
    "timing": 1.0,
    "location": 0.25,
    "recent": 1.0,
    "conversion_penalty": 0.35,
}
PROFILES = {
    experiment.CONTROL: CONTROL_PROFILE,
    experiment.TREATMENT: SOUND_FIRST_PROFILE,
}


@dataclass(frozen=True)
class Need:
    day: str
    starts: int
    ends: int
    group_size: int
    minimum_duration: int
    district: str
    limit: int

    @classmethod
    def read(cls, body):
        starts, ends = parse.minute_interval(body["starts"], body["ends"])
        minimum = parse.whole(body["minimum_duration"], "requested duration", 15, 360)
        if minimum > ends - starts:
            raise BusinessError("Requested duration exceeds the requested window")
        return cls(
            parse.day(body["day"]),
            starts,
            ends,
            parse.whole(body["group_size"], "ensemble size", 1, 40),
            minimum,
            parse.words(body["district"], "requested district", maximum=35),
            parse.whole(body.get("limit", 5), "result limit", 1, 15),
        )


def suitable(slot, need):
    if slot["status"] != "open" or not slot["enabled"]:
        return False
    if slot["capacity"] < need.group_size:
        return False
    start = max(slot["starts"], need.starts)
    end = min(slot["ends"], need.ends)
    if end > rooms.NIGHT_START and not slot["night_allowed"]:
        return False
    return end - start >= need.minimum_duration


def occupied(conn, opening):
    return bool(conn.execute(
        "SELECT 1 FROM commitments WHERE opening=? AND state IN ('held','confirmed')",
        (opening,),
    ).fetchone())


def score(slot, assessment, need, profile=None):
    weights = profile or CONTROL_PROFILE
    overlap = min(slot["ends"], need.ends) - max(slot["starts"], need.starts)
    margin = min(assessment["loss"] / 12.0, 4.0) * weights["acoustic"]
    timing = min((overlap - need.minimum_duration) / 45.0, 1.5) * weights["timing"]
    location = (weights["location"]
                if slot["district"].casefold() == need.district.casefold() else 0.0)
    recent = (1.0 / (1 + assessment["age_days"] / 7.0)) * weights["recent"]
    conversion = -weights["conversion_penalty"] if assessment["layout"] == "converted" else 0.0
    return round(margin + timing + location + recent + conversion, 5)


def reserve_review(conn, slot, contract, reason):
    conn.execute(
        "INSERT INTO acoustic_review_queue(opening,epoch,reason) VALUES(?,?,?) ON CONFLICT DO NOTHING",
        (slot["code"], contract["epoch"], reason),
    )


def search(conn, body, _role):
    need = Need.read(body)
    contract = contracts.active(conn)
    band = experiment.read_band(body)
    token = experiment.read_token(body)
    ctx = experiment.context(conn, band)
    # A retried trial search (same request fingerprint or client retry key)
    # returns the original receipt and never enrolls the band again.
    replay = experiment.replay_lookup(conn, ctx, band, need, body, token)
    if replay is not None:
        return replay
    profile = PROFILES[ctx["arm"]] if ctx is not None else CONTROL_PROFILE
    candidates, fallback = [], []
    for slot in rooms.openings_for(conn, need.day, need.starts, need.ends):
        if not suitable(slot, need) or occupied(conn, slot["code"]):
            continue
        assess = contracts.assessment(conn, contract, slot["room"], need.day)
        item = {"opening": slot["code"], "room": slot["room"], "name": slot["name"],
                "district": slot["district"], "starts": slot["starts"], "ends": slot["ends"]}
        if assess["state"] == "review":
            reserve_review(conn, slot, contract, assess["reason"])
            fallback.append({**item, "state": "review_required", "reason": assess["reason"]})
        elif assess["state"] == "eligible":
            candidates.append(({**item, "state": "bookable", "score": score(slot, assess, need, profile),
                                "reading": assess["reading"], "layout": assess["layout"]}, slot))
    candidates.sort(key=lambda pair: (-pair[0]["score"], pair[0]["opening"]))
    chosen = candidates[:need.limit]
    ctx_code = ctx["experiment"]["code"] if ctx is not None else None
    ctx_arm = ctx["arm"] if ctx is not None else None
    result = conn.execute(
        "INSERT INTO availability_results(day,group_size,district,lower_minute,upper_minute,"
        "minimum_duration,contract,epoch,experiment,band,arm)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (need.day, need.group_size, need.district, need.starts, need.ends, need.minimum_duration,
         contract["name"], contract["epoch"], ctx_code, band if ctx is not None else None, ctx_arm),
    ).lastrowid
    conn.executemany(
        "INSERT INTO availability_choices VALUES(?,?,?,?,?,?)",
        [(result, item["opening"], item["score"], slot["revision"], slot["room_revision"], item["reading"])
         for item, slot in chosen],
    )
    outcome = {"result": result, "contract": contract["name"], "epoch": contract["epoch"],
               "choices": [item for item, _ in chosen], "degraded": fallback,
               "band": band}
    if ctx is not None:
        # The trial attribution is mirrored on the response so callers can see
        # which fixed group the band drew. Enrollment only happens when at least
        # one bookable recommendation was returned.
        outcome.update({
            "experiment": ctx_code,
            "experiment_code": ctx_code,
            "group": experiment.ARM_LETTER[ctx_arm],
            "group_code": experiment.ARM_LETTER[ctx_arm],
            "arm": ctx_arm,
            "variant": ctx_arm,
            "cohort": ctx_code,
            "ranking": ctx_arm,
        })
        experiment.record_search(
            conn, ctx, band, ctx_arm, result, outcome, body, need, token,
            enrolled=bool(chosen),
        )
    return outcome


def recorded(conn, result):
    row = conn.execute("SELECT * FROM availability_results WHERE id=?", (result,)).fetchone()
    return parse.require_row(row, "Search result")


def choice(conn, result, opening):
    row = conn.execute(
        "SELECT * FROM availability_choices WHERE result=? AND opening=?",
        (result, opening),
    ).fetchone()
    if row is None:
        raise BusinessError("Opening was not present in the bookable result")
    return row


def read_result(conn, body, _role):
    key = parse.whole(body["result"], "search result", 1, 10**9)
    result = recorded(conn, key)
    contract = contracts.active(conn)
    rows = conn.execute(
        "SELECT opening,score,reading FROM availability_choices WHERE result=? ORDER BY score DESC,opening",
        (key,),
    ).fetchall()
    return {"result": dict(result), "recorded_choices": rows,
            "requires_refresh": contract["epoch"] != result["epoch"]}


def background(conn):
    row = conn.execute(
        "SELECT opening,epoch FROM acoustic_review_queue WHERE processed=0 ORDER BY epoch,opening LIMIT 1"
    ).fetchone()
    if row:
        conn.execute(
            "UPDATE acoustic_review_queue SET processed=1 WHERE opening=? AND epoch=?",
            (row["opening"], row["epoch"]),
        )
