"""Abnahme L, Punkt 1 und 6: Ladeschritt und Speichergrenze für Treffer, ohne Qt.

Speicher: Die App schätzt je Treffer die Länge von Name, Pfaden, Ausschnitten und Metadaten in Zeichen
mal 2 plus ``FIXED_BYTES`` (Messung 03.12.2026 mit ``SearchHit.from_payload``: 2,4 KB ohne, 3,4 KB mit 3,
5,7 KB mit 10 Ausschnitten, nur das Trefferobjekt; mit allem, was die App je Treffer hält, siehe
``FIXED_BYTES``). ``ResultMemory`` zählt je Suchstart alle Quellen
(Universal Search, Drive, S-d, S-e) zusammen; Drive rechnet im eigenen Faden, deshalb mit Sperre.

Ladeschritt: ``load_step`` 0 lädt alles; bei N lädt die App N Treffer (Hauptsuche, ähnliche Begriffe und
alle Konten zusammen) und hält an. Erste Seite ``page_size`` (fest 20), danach Seiten zu ``PAGE``, die
letzte so groß, dass N genau erreicht wird.
"""
from __future__ import annotations

import threading

# Abnahme L, Punkt 10 (Messung 05.12. im frischen Prozess, ``main.py --speicher-messung 20000 3``): die App hält je
# Treffer außer dem Trefferobjekt Zeilenspeicher, Kennungen und Pfade; Zuwachs 7,6 KB je Treffer mit 3
# Ausschnitten, mit 2.000 Bytes geschätzt nur 3,6 KB (Faktor 2,1). Fester Anteil deshalb 6.000 statt 2.000.
FIXED_BYTES = 6000
HIT_KB_FOR_DISPLAY = 10  # „reicht für etwa N Treffer“ (10 KB je Treffer)
MINIMUM_DEFAULT_MB = 512
PAGE = 100
MAX_MEMORY_MB = 1024 * 1024
MAX_LOAD_STEP = 1_000_000
NAS_END_MINIMUM = 1000  # Punkt 7: ab so vielen Treffern einer Quelle beendet die NAS das Laden

_TEXT_FIELDS = ('name', 'share_path', 'nas_path', 'extension', 'modified', 'doc_id', 'highlight_keyword',
                'variant_text', 'spelling', 'spelling_found', 'spelling_detail', 'account_username',
                'account_id', 'merged_identity', 'drive_owner', 'drive_path', 'photo_taken', 'owner_username')


def _chars(value):
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (tuple, list)):
        return sum(_chars(item) for item in value)
    return 0


def estimate_hit(hit) -> int:
    """Geschätzte Bytes eines Treffers: Zeichen mal 2 plus fester Anteil."""
    chars = sum(_chars(getattr(hit, name, '')) for name in _TEXT_FIELDS)
    chars += _chars(getattr(hit, 'snippets', ())) + _chars(getattr(hit, 'metadata', ()))
    chars += _chars(getattr(hit, 'labels', ())) + _chars(getattr(hit, 'visible_accounts', ()))
    return chars * 2 + FIXED_BYTES


def estimate_rows(rows) -> int:
    return sum(estimate_hit(row[0] if isinstance(row, tuple) else row) for row in rows)


def default_memory_mb(total_memory_mb) -> int:
    """Standard: 25 % des Arbeitsspeichers, mindestens 512 MB."""
    return max(MINIMUM_DEFAULT_MB, int(total_memory_mb or 0) // 4)


def effective_memory_mb(config, total_memory_mb=None) -> int:
    chosen = getattr(config, 'result_memory_mb', None)
    if chosen:
        return int(chosen)
    if total_memory_mb is None:
        from ..ocr.capacity import specs

        total_memory_mb = specs()[1]
    return default_memory_mb(total_memory_mb)


def hits_for_memory(memory_mb) -> int:
    """Trefferzahl für die Anzeige „reicht für etwa N Treffer“ (zwei Stellen, abgerundet)."""
    hits = int(memory_mb) * 1000 // HIT_KB_FOR_DISPLAY
    if hits < 100:
        return hits
    scale = 10 ** (len(str(hits)) - 2)
    return hits // scale * scale


def number(value) -> str:
    return f'{int(value):,}'.replace(',', '.')


class ResultMemory:
    """Geschätzter Speicher der geladenen Treffer eines Suchstarts, je Quelle."""

    def __init__(self, limit_mb):
        self.limit_bytes = max(1, int(limit_mb)) * 1024 * 1024
        self.lock = threading.Lock()
        self.by_source = {}

    def add_rows(self, rows):
        added = {}
        for row in rows:
            hit = row[0] if isinstance(row, tuple) else row
            source = getattr(hit, 'source', 'universal')
            added[source] = added.get(source, 0) + estimate_hit(hit)
        with self.lock:
            for source, value in added.items():
                self.by_source[source] = self.by_source.get(source, 0) + value
        return sum(added.values())

    @property
    def used(self):
        with self.lock:
            return sum(self.by_source.values())

    def used_except(self, source):
        with self.lock:
            return sum(value for key, value in self.by_source.items() if key != source)

    @property
    def reached(self):
        return self.used >= self.limit_bytes

    def drive_stop(self):
        """Prüfung für Drive im eigenen Faden: eigene, noch nicht übernommene Treffer zählen mit."""
        own = [0]

        def stop(hits):
            own[0] += estimate_rows(hits)
            return self.used_except('drive') + own[0] >= self.limit_bytes

        return stop


def page_size(offset, *, first_page, loaded_in_step, load_step, remaining=None):
    """Größe der nächsten Seite; ``None``, wenn der Ladeschritt erreicht ist."""
    size = first_page if offset == 0 else PAGE
    if load_step:
        left = load_step - loaded_in_step
        if left <= 0:
            return None
        size = min(size, left)
    if remaining is not None:
        if remaining <= 0:
            return None
        size = min(size, remaining)
    return size
