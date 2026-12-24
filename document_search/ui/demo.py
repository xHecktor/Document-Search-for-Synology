"""Explicit offline demo of simulated API results, without an index or file reads."""

from ..errors import ConfigurationError
from ..search.models import SearchHit, SearchPage
from ..search.service import SearchResults
from PySide6.QtCore import QObject


class DemoTexts(QObject):
    pass



class DemoService:
    def __init__(self, config):
        self.config = config

    def search(self, keyword, mode, offset, cancelled, *, size=None, filters=None, query_id=None, query_serial=None,
               probe_only=False):
        count = 32
        size = self.config.page_size if size is None else size
        hits = tuple(SearchHit(
            f"Büro Müller – Rechnung {number + 1}.pdf", f"/home/Drive/Dokumente/Rechnung {number + 1}.pdf",
            "", False, "pdf", (number + 1) * 1024, "2026-10-01", None,
        ) for number in range(offset, min(offset + size, count)))
        return SearchResults(SearchPage(hits, count, offset, size), (None,) * len(hits), keyword, mode)

    def route(self, hit):
        return self.resolver.resolve(hit.share_path) if hasattr(self, 'resolver') else None

    def open(self, hit, *, containing_folder=False):
        raise ConfigurationError(lambda: DemoTexts.tr("Demo results are synthetic and cannot be opened."))

    def preview(self, hit, cancelled):
        from ..preview.reader import Preview
        return Preview("text", f"SIMULIERTE DOKUMENTVORSCHAU\n\n{hit.name}\n\n"
                       "Rechnung für Büro Müller\n\nDiese Vorschau gehört zur Offline-Demo. "
                       "Es wurden keine echten Dateien gelesen.\n\n"
                       "Filter links eingrenzen, Ergebnisse sortieren und die Bereiche über die Trennlinien skalieren. "
                       "F8 blendet die Vorschau aus; F6 wechselt zwischen den Bereichen.")
