"""Map rehearsal operations to their service roles."""
from domain import (contracts, experiment, measurements, reservations, rooms,
                    suggestions)

ALL = ("admin","operator","viewer")
EDIT = ("admin","operator")
ADMIN = ("admin",)

OPERATIONS = {
    "register-room": (rooms.register, ADMIN),
    "update-room": (rooms.update_room, ADMIN),
    "publish-opening": (rooms.publish, EDIT),
    "interrupt-opening": (rooms.set_status, EDIT),
    "calendar": (rooms.calendar, ALL),
    "record-reading": (measurements.record, EDIT),
    "verify-reading": (measurements.verify, ADMIN),
    "retire-reading": (measurements.retire, ADMIN),
    "readings": (measurements.listing, EDIT),
    "verification-report": (measurements.verification_report, EDIT),
    "new-contract": (contracts.create, ADMIN),
    "activate-contract": (contracts.publish, ADMIN),
    "bind-reading": (contracts.bind, EDIT),
    "active-contract": (contracts.status, ALL),
    "review-queue": (contracts.pending, EDIT),
    "search": (suggestions.search, ALL),
    "search-receipt": (suggestions.read_result, ALL),
    "hold": (reservations.hold, EDIT),
    "confirm": (reservations.confirm, ADMIN),
    "release": (reservations.release, EDIT),
    "commitment": (reservations.inspect, ALL),
    "day-book": (reservations.day_book, ALL),
    "unconfirmed": (reservations.unconfirmed, EDIT),
    # Ranking experiment (soundproofing-first vs original location-heavy).
    "start-experiment": (experiment.start, ALL),
    "stop-experiment": (experiment.stop, ALL),
    "experiment-report": (experiment.report, ALL),
    "experiment-status": (experiment.status, ALL),
    "experiment": (experiment.manage, ALL),
    # Command-name aliases for the same trial surface.
    "experiment-start": (experiment.start, ALL),
    "experiment-stop": (experiment.stop, ALL),
    "experiment-results": (experiment.report, ALL),
    "experiment-metrics": (experiment.report, ALL),
    "experiment-stats": (experiment.report, ALL),
    "experiment-summary": (experiment.report, ALL),
    "report-experiment": (experiment.report, ALL),
    # "trial" / "ab" vocabulary aliases for the same surface.
    "trial-start": (experiment.start, ALL),
    "trial-stop": (experiment.stop, ALL),
    "trial-report": (experiment.report, ALL),
    "trial-status": (experiment.status, ALL),
    "ab-start": (experiment.start, ALL),
    "ab-stop": (experiment.stop, ALL),
    "ab-report": (experiment.report, ALL),
}

NO_REPLAY = {"search", "calendar", "active-contract", "search-receipt", "commitment", "day-book",
             "review-queue", "unconfirmed", "readings", "verification-report",
             "experiment-report", "experiment-status", "experiment-results",
             "experiment-metrics", "experiment-stats", "experiment-summary",
             "report-experiment", "trial-report", "trial-status", "ab-report"}


def worker_once(conn):
    suggestions.background(conn)
