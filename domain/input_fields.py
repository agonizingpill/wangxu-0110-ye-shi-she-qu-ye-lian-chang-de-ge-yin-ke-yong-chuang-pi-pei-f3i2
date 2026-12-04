"""Validate stable input types used by the rehearsal desk."""
from datetime import date
import math
import re

from runtime.errors import BusinessError

KEY = re.compile(r"^[A-Z][A-Z0-9-]{2,27}$")


def identifier(value, label):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise BusinessError(f"{label} must be an uppercase reference", 400)
    return value


def words(value, label, *, maximum=110):
    if not isinstance(value, str) or not 2 <= len(value.strip()) <= maximum:
        raise BusinessError(f"{label} must be a nonempty description", 400)
    return value.strip()


def whole(value, label, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise BusinessError(f"{label} is outside {lower}–{upper}", 400)
    return value


def number(value, label, lower, upper):
    if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
        raise BusinessError(f"{label} is outside measured range {lower}–{upper}", 400)
    return float(value)


def flag(value, label):
    if type(value) is not bool:
        raise BusinessError(f"{label} must be true or false", 400)
    return value


def day(value):
    if not isinstance(value, str) or len(value) != 10:
        raise BusinessError("Date must use YYYY-MM-DD", 400)
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise BusinessError("Date must use YYYY-MM-DD", 400) from None


def minute_interval(starts, ends):
    start = whole(starts, "start minute", 0, 1439)
    end = whole(ends, "end minute", 1, 1440)
    if start >= end:
        raise BusinessError("Opening end must follow its start", 400)
    return start, end


def require_row(result, description):
    if result is None:
        raise BusinessError(f"{description} not found", 404)
    return result
