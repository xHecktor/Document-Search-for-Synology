"""Wann ein Abschnitt der Trefferliste ohne Zeilen einen Kopf zeigt (Auftrag 44 K4)."""
from ..photos.search import NO_MATCHING_PHOTOS

# Auftrag 44 K4 (Befund zu #272): Ohne Zeilen entfällt ein Abschnitt nur bei abgeschlossenem Zustand.
# Fehler- und Zwischenzustände („fehlgeschlagen“, „Universal Search meldet Fehler 1600“, „nicht verfügbar“,
# „abgebrochen“, „begrenzt“, „laufend“/„läuft“, „noch nicht bestätigt“, „unvollständig …“,
# „Abruf fehlgeschlagen“) behalten den Kopf. Quellen: drive_controller.outcome,
# search_presentation.universal_state, search_progress.photos_status.
FINISHED_SECTION_STATES = frozenset({'', 'vollständig', 'noch nicht angefragt', NO_MATCHING_PHOTOS})


def section_visible(rows, status):
    """Kopf eines Abschnitts zeigen: mit Zeilen immer, ohne Zeilen nur bei offenem oder fehlerhaftem Zustand."""
    return bool(rows) or (status or '') not in FINISHED_SECTION_STATES
