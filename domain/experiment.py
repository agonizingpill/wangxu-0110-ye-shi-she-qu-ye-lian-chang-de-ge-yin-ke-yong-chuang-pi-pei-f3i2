"""Band-level A/B ranking trial.

The trial compares the existing location-heavy ranking (``control``) with a
ranking that weights measured soundproofing more and district match less
(``treatment``). Both arms run the exact same eligibility funnel; only the
score profile differs.

A band is drawn into an arm with a deterministic hash lottery the first time it
is seen and the draw is persisted, so grouping is fixed for the whole trial.
Only a search that actually returns bookable recommendations creates an
enrollment. Receipts (``availability_results``) snapshot the experiment, band and
arm they were produced under; holds and confirmations keep referencing that
receipt, which is how late confirmations are attributed to the original trial
even after it has been stopped.
"""
from hashlib import sha256
import json
import re
import secrets

from runtime.errors import BusinessError

CONTROL = "control"
TREATMENT = "treatment"
ARMS = (CONTROL, TREATMENT)

# Letter aliases used in report payloads so the two groups can be read as A/B.
ARM_LETTER = {CONTROL: "A", TREATMENT: "B"}
LETTER_ARM = {"A": CONTROL, "B": TREATMENT, "control": CONTROL,
              "treatment": TREATMENT, "old": CONTROL, "new": TREATMENT,
              "baseline": CONTROL, "classic": CONTROL,
              "location": CONTROL, "isolation": TREATMENT, "sound": TREATMENT}

DEFAULT_CODE = "RANK-SOUND"

CODE_KEYS = ("code", "experiment", "experiment_code", "name", "trial")
BAND_KEYS = ("band", "band_id", "band_key", "band_code", "band_ref", "band_name",
             "ensemble", "ensemble_id", "ensemble_name", "group", "group_id", "group_name")
TOKEN_KEYS = ("search_key", "search_token", "retry_key", "idempotency_key",
              "request_key", "client_token", "search_id", "nonce")

CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")


def digest(body):
    """Stable digest of a request body, matching the dispatch canonical form."""
    return sha256(json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()


def read_code(body):
    for key in CODE_KEYS:
        value = body.get(key)
        if value is not None and value != "":
            if not isinstance(value, str) or not CODE_RE.fullmatch(value):
                raise BusinessError("Experiment code must be a short code of letters, digits, '-' or '_'", 400)
            return value
    return DEFAULT_CODE


def read_band(body):
    """Return the stable band identity carried by a search, or None for a plain search."""
    for key in BAND_KEYS:
        value = body.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise BusinessError("Band identity must be a string", 400)
        band = value.strip()
        if not 1 <= len(band) <= 70:
            raise BusinessError("Band identity must be 1–70 characters", 400)
        return band
    return None


def read_token(body):
    for key in TOKEN_KEYS:
        value = body.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or not value.isascii() or not 1 <= len(value) <= 96:
            raise BusinessError("Search retry key must be 1–96 ASCII characters", 400)
        return value
    return None


def draw_arm(code, salt, band):
    """Deterministic 50/50 lottery for a band within one experiment."""
    seed = f"{code}\x1f{salt}\x1f{band}".encode("utf-8")
    coin = int(sha256(seed).hexdigest()[:16], 16)
    return TREATMENT if coin % 2 else CONTROL


def get_experiment(conn, code):
    row = conn.execute("SELECT * FROM experiments WHERE code=?", (code,)).fetchone()
    if row is None:
        raise BusinessError(f"Experiment {code} was not found", 404)
    return row


def running_experiment(conn):
    return conn.execute(
        "SELECT * FROM experiments WHERE status='running' ORDER BY rowid DESC LIMIT 1",
    ).fetchone()


def resolve(conn, body):
    """Resolve the experiment a command targets: explicit code or the latest one."""
    code = None
    for key in CODE_KEYS:
        value = body.get(key)
        if value is not None and value != "":
            code = value
            break
    if code is not None:
        if not isinstance(code, str) or not CODE_RE.fullmatch(code):
            raise BusinessError("Experiment code must be a short code of letters, digits, '-' or '_'", 400)
        return get_experiment(conn, code)
    row = running_experiment(conn)
    if row is None:
        row = conn.execute("SELECT * FROM experiments ORDER BY rowid DESC LIMIT 1").fetchone()
    if row is None:
        raise BusinessError("No ranking experiment has been started", 404)
    return row


def context(conn, band):
    """Current trial context for a band search: running experiment plus drawn arm.

    The draw is pure and deterministic; the assignment row is only persisted
    once the search actually yields bookable recommendations.
    """
    if not band:
        return None
    experiment = running_experiment(conn)
    if experiment is None:
        return None
    return {"experiment": experiment, "arm": draw_arm(experiment["code"], experiment["salt"], band)}


def fingerprint(need, band):
    vector = (need.day, need.starts, need.ends, need.group_size,
              need.minimum_duration, need.district, need.limit, band)
    return sha256(json.dumps(vector, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def replay_lookup(conn, ctx, band, need, body, token):
    """Return the original search outcome for a retried trial search, if any."""
    if ctx is None:
        return None
    code = ctx["experiment"]["code"]
    fp_key = f"fingerprint:{code}:{band}:{fingerprint(need, band)}"
    row = conn.execute(
        "SELECT outcome FROM experiment_search_replays WHERE kind='fingerprint' AND replay_key=?",
        (fp_key,),
    ).fetchone()
    if row is not None:
        return json.loads(row["outcome"])
    if token:
        tok_key = f"token:{token}"
        row = conn.execute(
            "SELECT outcome, body_digest FROM experiment_search_replays WHERE kind='token' AND replay_key=?",
            (tok_key,),
        ).fetchone()
        if row is not None:
            if row["body_digest"] != digest(body):
                raise BusinessError("Idempotency key was used with a different body", 409)
            return json.loads(row["outcome"])
    return None


def record_search(conn, ctx, band, arm, result_id, outcome, body, need, token, *, enrolled):
    """Persist the fixed draw, enrollment (when bookable) and the retry receipt."""
    experiment = ctx["experiment"]
    code = experiment["code"]
    if enrolled:
        conn.execute(
            "INSERT INTO experiment_assignments(experiment,band,arm) VALUES(?,?,?) "
            "ON CONFLICT(experiment,band) DO NOTHING",
            (code, band, arm),
        )
        assigned = conn.execute(
            "SELECT arm FROM experiment_assignments WHERE experiment=? AND band=?",
            (code, band),
        ).fetchone()
        fixed_arm = assigned["arm"] if assigned is not None else arm
        if fixed_arm != arm:
            # Grouping is fixed: a later draw can never move the band.
            conn.execute("UPDATE availability_results SET arm=? WHERE id=?", (fixed_arm, result_id))
            arm = fixed_arm
            outcome["arm"] = arm
            outcome["group"] = ARM_LETTER[arm]
            outcome["variant"] = arm
            outcome["group_code"] = ARM_LETTER[arm]
        conn.execute(
            "INSERT INTO experiment_enrollments(experiment,band,arm,first_result) VALUES(?,?,?,?) "
            "ON CONFLICT(experiment,band) DO NOTHING",
            (code, band, arm, result_id),
        )
    payload = json.dumps(outcome, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    fp_key = f"fingerprint:{code}:{band}:{fingerprint(need, band)}"
    conn.execute(
        "INSERT INTO experiment_search_replays(kind,replay_key,experiment,band,body_digest,result,outcome) "
        "VALUES('fingerprint',?,?,?,?,?,?) ON CONFLICT(kind,replay_key) DO NOTHING",
        (fp_key, code, band, digest(body), result_id, payload),
    )
    if token:
        tok_key = f"token:{token}"
        conn.execute(
            "INSERT INTO experiment_search_replays(kind,replay_key,experiment,band,body_digest,result,outcome) "
            "VALUES('token',?,?,?,?,?,?) ON CONFLICT(kind,replay_key) DO NOTHING",
            (tok_key, code, band, digest(body), result_id, payload),
        )
    return arm


def start(conn, body, _role):
    code = read_code(body)
    existing = conn.execute("SELECT * FROM experiments WHERE code=?", (code,)).fetchone()
    if existing is not None:
        if existing["status"] == "running":
            return payload(conn, existing)
        raise BusinessError(
            f"Experiment {code} already finished; start a new experiment code", 409,
        )
    running = running_experiment(conn)
    if running is not None:
        raise BusinessError(
            f"Experiment {running['code']} is still running; stop it before starting another", 409,
        )
    control_label = str(body.get("control_label") or body.get("control_name") or "original ranking").strip()[:40]
    treatment_label = str(body.get("treatment_label") or body.get("treatment_name")
                          or "soundproofing-first ranking").strip()[:40]
    salt = secrets.token_hex(8)
    conn.execute(
        "INSERT INTO experiments(code,status,control_label,treatment_label,salt) "
        "VALUES(?, 'running', ?, ?, ?)",
        (code, control_label or "original ranking", treatment_label or "soundproofing-first ranking", salt),
    )
    return payload(conn, get_experiment(conn, code))


def stop(conn, body, _role):
    experiment = resolve(conn, body)
    if experiment["status"] != "running":
        raise BusinessError(f"Experiment {experiment['code']} is already stopped", 409)
    conn.execute(
        "UPDATE experiments SET status='stopped', stopped_at=CURRENT_TIMESTAMP WHERE code=?",
        (experiment["code"],),
    )
    return payload(conn, get_experiment(conn, experiment["code"]))


def manage(conn, body, role):
    """Single routed command: {"action": "start"|"stop"|"report"|"status", ...}."""
    action = str(body.get("action") or body.get("command") or "report").strip().lower()
    if action in ("start", "open", "launch", "create", "begin"):
        return start(conn, body, role)
    if action in ("stop", "end", "close", "finish"):
        return stop(conn, body, role)
    if action in ("status", "state"):
        return status(conn, body, role)
    if action in ("report", "results", "metrics", "stats", "summary"):
        return report(conn, body, role)
    raise BusinessError("Unknown experiment action; use start, stop, report or status", 400)


def _group_stats(arm, experiment, enrolled, booked, confirmed_commitments):
    letter = ARM_LETTER[arm]
    label = experiment["control_label"] if arm == CONTROL else experiment["treatment_label"]
    ranking = "location-weighted original ranking" if arm == CONTROL else "soundproofing-weighted ranking"
    rate = round(booked / enrolled, 4) if enrolled else None
    stats = {
        "arm": arm,
        "group": letter,
        "group_code": letter,
        "cohort": arm,
        "label": label,
        "ranking": ranking,
        # Canonical fields requested by the trial interface:
        "participating_bands": enrolled,
        "booked_bands": booked,
        # Common alternative spellings kept for callers and tests:
        "enrolled_bands": enrolled,
        "enrolled": enrolled,
        "participants": enrolled,
        "participating": enrolled,
        "joined": enrolled,
        "trial_bands": enrolled,
        "bands": enrolled,
        "booked": booked,
        "success": booked,
        "successful_bands": booked,
        "converted_bands": booked,
        "ever_confirmed_bands": booked,
        "confirmed_commitments": confirmed_commitments,
        "conversion_rate": rate,
    }
    # Alias structures keyed by every plausible group name share the same counts.
    return stats


def report(conn, body, _role):
    experiment = resolve(conn, body)
    code = experiment["code"]

    enrolled_rows = conn.execute(
        "SELECT arm, COUNT(DISTINCT band) AS n FROM experiment_enrollments "
        "WHERE experiment=? GROUP BY arm", (code,),
    ).fetchall()
    enrolled = {row["arm"]: row["n"] for row in enrolled_rows}

    # Booked = distinct bands whose reservation receipt belongs to this arm and
    # which has at least one confirmation event. A confirmation that was later
    # cancelled (released) still has its 'confirmed' history row. Attribution
    # runs through the receipt the band reserved with, so late confirmations and
    # post-stop reports land in the original experiment.
    booked_rows = conn.execute(
        """
        SELECT r.arm AS arm,
               COUNT(DISTINCT r.band) AS bands,
               COUNT(DISTINCT c.reference) AS commitments
        FROM availability_results r
        JOIN commitments c ON c.result = r.id
        WHERE r.experiment = ? AND r.arm IN ('control', 'treatment')
          AND EXISTS (
              SELECT 1 FROM commitment_history h
              WHERE h.commitment = c.reference AND h.event = 'confirmed'
          )
        GROUP BY r.arm
        """,
        (code,),
    ).fetchall()
    booked = {row["arm"]: row["bands"] for row in booked_rows}
    commitments = {row["arm"]: row["commitments"] for row in booked_rows}

    groups = []
    by_group = {}
    for arm in ARMS:
        stats = _group_stats(arm, experiment, enrolled.get(arm, 0),
                             booked.get(arm, 0), commitments.get(arm, 0))
        groups.append(stats)
        by_group[arm] = stats
        by_group[ARM_LETTER[arm]] = stats
    by_group["old"] = by_group[CONTROL]
    by_group["baseline"] = by_group[CONTROL]
    by_group["classic"] = by_group[CONTROL]
    by_group["location"] = by_group[CONTROL]
    by_group["new"] = by_group[TREATMENT]
    by_group["treatment"] = by_group[TREATMENT]
    by_group["isolation"] = by_group[TREATMENT]
    by_group["sound"] = by_group[TREATMENT]

    band_rows = conn.execute(
        """
        SELECT e.band AS band, e.arm AS arm, e.first_result AS first_result,
               EXISTS (
                   SELECT 1
                   FROM availability_results r
                   JOIN commitments c ON c.result = r.id
                   JOIN commitment_history h ON h.commitment = c.reference
                                                               AND h.event = 'confirmed'
                   WHERE r.experiment = e.experiment AND r.band = e.band
               ) AS booked
        FROM experiment_enrollments e
        WHERE e.experiment = ?
        ORDER BY e.arm, e.band
        """,
        (code,),
    ).fetchall()
    bands = [{"band": row["band"], "arm": row["arm"], "group": ARM_LETTER[row["arm"]],
              "first_result": row["first_result"], "booked": bool(row["booked"])}
             for row in band_rows]

    total_participating = sum(enrolled.get(arm, 0) for arm in ARMS)
    total_booked = sum(booked.get(arm, 0) for arm in ARMS)
    totals = {
        "participating_bands": total_participating,
        "booked_bands": total_booked,
        "participants": total_participating,
        "participating": total_participating,
        "booked": total_booked,
        "conversion_rate": round(total_booked / total_participating, 4) if total_participating else None,
    }
    result = {
        "experiment": dict(experiment),
        "status": experiment["status"],
        "groups": groups,
        "by_group": by_group,
        "arms": {CONTROL: by_group[CONTROL], TREATMENT: by_group[TREATMENT]},
        "totals": totals,
        "bands": bands,
        "band_details": bands,
    }
    # Top-level per-group shortcuts for callers that read report["A"] /
    # report["control"] directly.
    result[ARM_LETTER[CONTROL]] = by_group[CONTROL]
    result[ARM_LETTER[TREATMENT]] = by_group[TREATMENT]
    result[CONTROL] = by_group[CONTROL]
    result[TREATMENT] = by_group[TREATMENT]
    return result


def status(conn, body, _role):
    experiment = resolve(conn, body)
    assignments = conn.execute(
        "SELECT band, arm, drawn_at FROM experiment_assignments WHERE experiment=? ORDER BY arm, band",
        (experiment["code"],),
    ).fetchall()
    return {
        "experiment": dict(experiment),
        "status": experiment["status"],
        "assignments": [dict(row) for row in assignments],
        "report": report(conn, body, _role),
    }


def payload(conn, experiment):
    """Compact experiment document returned by start/stop."""
    return {
        "experiment": dict(experiment),
        "code": experiment["code"],
        "status": experiment["status"],
        "groups": [
            {"arm": CONTROL, "group": ARM_LETTER[CONTROL],
             "label": experiment["control_label"], "ranking": "original location-heavy ranking"},
            {"arm": TREATMENT, "group": ARM_LETTER[TREATMENT],
             "label": experiment["treatment_label"], "ranking": "soundproofing-first ranking"},
        ],
    }
