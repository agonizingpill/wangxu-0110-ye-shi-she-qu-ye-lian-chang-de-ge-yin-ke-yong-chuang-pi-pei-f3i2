"""Map rehearsal operations to their service roles."""
from domain import contracts, measurements, reservations, rooms, suggestions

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
}

NO_REPLAY = {"search", "calendar", "active-contract", "search-receipt", "commitment", "day-book",
             "review-queue", "unconfirmed", "readings", "verification-report"}


def worker_once(conn):
    suggestions.background(conn)
