"""Stored values of the API diagnosis that earlier releases wrote in German.

Saved reports, NAS checks and settings hold these words as data. They are compared, never shown:
the developer report shows English texts (``reports.explain_result``). Replacing them with keys
needs a migration of stored reports and settings, so they stay as they are (task 43 B7).
"""

UNKNOWN_VERSION = "unbekannt"
CONFIRMED = "Bestätigt"
CONTRADICTORY = "Widersprüchlich"
NOT_VERIFIABLE = "Nicht überprüfbar"
NOT_CONFIRMED = "Nicht bestätigt"
