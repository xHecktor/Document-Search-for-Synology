"""Outside an inclusive interval, using the already verified range clauses."""
from decimal import Decimal

from ..errors import ConfigurationError


def encode_outside(field, value, end):
    from .criteria import FIELDS, encode
    from .synology import encode_native

    if not value.strip() or not end.strip():
        raise ConfigurationError("Für „nicht zwischen“ beide Grenzen angeben.")
    kind = FIELDS[field][1]
    timed = kind == "date" and any("T" in text or " " in text for text in (value, end))
    interval = (encode_native(field, "synology_range", value, end) if timed else
                encode(dict(field=field, operator="range", value=value, end=end)))
    low, high = (Decimal(v) for v in interval["value"][1:-1].split(" TO "))
    if any(v != v.to_integral_value() for v in (low, high)):
        raise ConfigurationError("Für „nicht zwischen“ ganze Bytes, Sekunden oder Zahlen verwenden. Bruchteile sind für diesen Vergleich nicht belegt.")
    # Date-only range encoding already includes the entire final local day.
    # Subtracting/adding one API second also respects local DST transitions.
    clauses = []
    if low > 0:
        clauses.append(dict(field=field, value=f"[* TO {low - 1:f}]"))
    clauses.append(dict(field=field, value=f"[{high + 1:f} TO *]"))
    return {"compound": clauses}
