"""Testlauf-Schritte für Auftrag 44, Teil K (Plan 0620, synthetisch).

Wie Nachtrag N ersetzen die Schritte für die Dauer der Messung den Suchdienst
des Fensters durch erzeugte Antworten (keine NAS-Aufrufe, keine echten Namen)
und stellen Dienst, Einstellungen, Sortierung und Liste danach wieder her.
Bedient wird wie von Hand: Suchknopf, Klick auf den Spaltenkopf.
"""
from contextlib import contextmanager
from time import monotonic

from .testlauf_nachtrag_n import _FakeService, _synthetic_search, _wait


class _RowsService(_FakeService):
    """Universal Search mit festen Treffern; ``hold`` hält die erste Seite bis zum Abbruch fest."""

    def __init__(self, original, *, hits=(), hold=False, **options):
        super().__init__(original, **options)
        self.hits = tuple(hits)
        self.hold = hold
        self.started = False

    def search(self, keyword, mode, offset, event, **_options):
        from .search.models import SearchPage
        from .search.service import SearchResults

        self.searches += 1
        self.started = True
        deadline = monotonic() + 10
        while self.hold and not event.is_set() and monotonic() < deadline:
            event.wait(0.01)
        rows = self.hits if offset == 0 else ()
        return SearchResults(SearchPage(rows, len(self.hits), offset, 20), tuple(None for _ in rows), keyword, mode)


def _hit(name, *, source='universal', spelling=''):
    from .search.models import SearchHit

    return SearchHit(name, f'/Synthetisch/{name}', f'/Synthetisch/{name}', False, 'pdf', 1, '1',
                     doc_id=f'k44:{name}', source=source, spelling=spelling,
                     spelling_source='name' if spelling else '')


def _heads(window):
    from .ui.results_model import SECTION_ROLE

    proxy = window.proxy
    return [proxy.index(row, 0).data(SECTION_ROLE) for row in proxy.header_positions]


@contextmanager
def _sections(window, enabled=True):
    saved = window.drive.sections_override
    try:
        window.drive.set_sections_preference(enabled, save=False)
        yield
    finally:
        window.drive.sections_override = saved
        window.drive.update_sections()


def aborted_empty_step(runner):
    """K1: Suche vor der ersten Seite über den Suchknopf abbrechen; der leere Bereich sagt „Suche abgebrochen“."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = runner.window
    service = _RowsService(window.service, hits=(_hit('k44_abbruch.pdf'),), hold=True)
    with _synthetic_search(window, service, drive=False) as (flow, _events):
        window.model.clear()
        started = monotonic()
        QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
        _wait(lambda: service.started, 5, lambda: 'Die erste Seite wurde nicht angefragt.')
        if window.search_bar.search_button_mode() != 'cancel':
            raise AssertionError(f'Suchknopf während der Suche: {window.search_button.text()!r}')
        QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
        _wait(lambda: not flow.search_running() and not window.jobs, 10,
              lambda: f'Suche nicht beendet: läuft={flow.search_running()}, Aufträge={len(window.jobs)}')
        elapsed = round((monotonic() - started) * 1000, 2)
        notice = window.connection_notice
        title, text = notice.empty.title.text(), notice.empty.text.text()
        page = notice.body_stack.currentWidget() is notice.empty_scroll
        values = {'titel': title, 'text': text, 'leerer_bereich': page, 'treffer': len(window.model.rows),
                  'knopf': window.search_button.text(), 'dauer_ms': elapsed}
        if not page or not notice.aborted or not text or window.model.rows:
            raise AssertionError(f'Leerer Bereich nach Abbruch: {values}')
        return {'abbruch_leer': values}


def third_click_step(runner):
    """K2: drei Klicks auf den Kopf „Dateiname“: aufsteigend, absteigend, Relevanz mit Abschnitten."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from .ui.results_model import SPELLING_SECTION

    window = runner.window
    table, header = window.table, window.table.horizontalHeader()
    saved_sort = (header.sortIndicatorSection(), header.sortIndicatorOrder())
    saved_rows = list(window.model.rows)
    states = []
    try:
        window.model.clear()
        window.model.append_rows([(_hit(name, spelling=spelling), None) for name, spelling in
                                  (('k44_b.pdf', ''), ('k44_a.pdf', ''), ('k44_c_variante.pdf', 'c variante'))])
        window.proxy.set_spellings(True)
        table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        if table.isColumnHidden(0):
            raise AssertionError('Die Spalte „Dateiname“ ist ausgeblendet.')
        menu = window.sort_menu
        for _ in range(3):
            x = header.sectionViewportPosition(0) + header.sectionSize(0) // 2
            QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))
            column = header.sortIndicatorSection()
            states.append({
                'spalte': column, 'absteigend': header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder and column >= 0,
                'abschnitt_schreibweisen': SPELLING_SECTION in _heads(window),
                'menue': next((action.text() for action in menu.columns.values() if action.isChecked()), ''),
                'menue_spalte': next((key for key, action in menu.columns.items() if action.isChecked()), None),
            })
        expected = [(0, False, False, 0), (0, True, False, 0), (-1, False, True, 5)]
        seen = [(s['spalte'], s['absteigend'], s['abschnitt_schreibweisen'], s['menue_spalte']) for s in states]
        if seen != expected:
            raise AssertionError(f'Sortierung nach drei Klicks: {states}')
        return {'dritter_klick': states}
    finally:
        window.model.clear()
        window.proxy.set_spellings(False)
        if saved_rows:
            window.model.append_rows(saved_rows)
        table.sortByColumn(*saved_sort)


def mapping_hint_step(runner):
    """K3: Hinweis ohne lokale Zuordnung für die Freigabe „photo“ (Pfadprüfung, synthetischer Pfad)."""
    from .drive.paths import PathResolver, PathsTexts
    from .errors import ConfigurationError
    from .i18n import in_german

    try:
        PathResolver([], exists=lambda _path: False).validated('/photo/Synthetisch/k44_bild.jpg')
    except ConfigurationError as error:
        # The plan compares the German text, whatever the interface language is.
        text = in_german(lambda: str(error), PathsTexts)
    else:
        raise AssertionError('Ohne Zuordnung muss die Pfadprüfung einen Hinweis melden.')
    if 'Freigabe „photo“' not in text or 'Speicherorte' not in text or 'Synology-Drive' in text:
        raise AssertionError(f'Hinweis ohne Zuordnung: {text!r}')
    return {'hinweis_zuordnung': text}


def empty_section_step(runner):
    """K4: Suche mit Drive 0 Treffern; „Für mich freigegeben“ erscheint nicht als leerer Abschnitt."""
    from .drive.api import DriveResult

    window = runner.window
    service = _RowsService(window.service, hits=(_hit('k44_eigen.pdf'),), drive_result=DriveResult())
    with _synthetic_search(window, service, drive=True) as (flow, _events), _sections(window):
        window.model.clear()
        started = monotonic()
        flow.start_search()
        _wait(lambda: not flow.search_running() and not window.drive.running and not window.jobs, 10,
              lambda: f'Suche nicht fertig: läuft={flow.search_running()}, Drive={window.drive.running}')
        elapsed = round((monotonic() - started) * 1000, 2)
        heads = _heads(window)
        status = dict(window.proxy.section_status)
        drive_rows = sum(hit.source == 'drive' for hit, _ in window.model.rows)
        values = {'abschnitte': heads, 'drive_zustand': status.get('drive', ''), 'drive_treffer': drive_rows,
                  'dauer_ms': elapsed}
        if heads != ['universal'] or drive_rows:
            raise AssertionError(f'Abschnitte nach Suche mit Drive 0: {values}')
        window.model.clear()
        return {'leerer_abschnitt': values}


STEPS = {
    'k_abbruch_leer': aborted_empty_step,
    'k_dritter_klick': third_click_step,
    'k_hinweis_zuordnung': mapping_hint_step,
    'k_leerer_abschnitt': empty_section_step,
}


def run_step(runner, action):
    return STEPS[action](runner)
