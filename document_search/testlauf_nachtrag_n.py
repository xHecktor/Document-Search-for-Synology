"""Testlauf-Schritte für Auftrag 42, Nachtrag N (Testlauf 0440k).

Die Schritte ersetzen für die Dauer der Messung den Suchdienst des Fensters
durch erzeugte Antworten (keine NAS-Aufrufe, keine echten Namen) und stellen
danach Dienst, Einstellungen und Eingaben wieder her.
"""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from contextlib import contextmanager
from dataclasses import replace
from time import monotonic, sleep


class _FakeService:
    """Erzeugte Antworten für Universal Search, Drive und Photos."""

    drive_available = True

    # Nur lokale Teile des echten Dienstes (Ablage, Einstellungen); alles mit
    # NAS-Zugriff (Zählung, Photos-Index, Sitzungen) fehlt bewusst.
    LOCAL = frozenset({'storage', 'config', 'resolver'})

    def __init__(self, original=None, *, search_error=None, drive_result=None, photos_delay=0.0, photos_hits=()):
        self.original = original
        self.search_error = search_error
        self.drive_result = drive_result
        self.photos_delay = photos_delay
        self.photos_hits = photos_hits
        self.searches = 0
        self.photos_calls = 0

    def __getattr__(self, name):
        if name in self.LOCAL and self.original is not None:
            return getattr(self.original, name)
        raise AttributeError(name)

    def search(self, keyword, mode, offset, event, **_options):
        from .search.models import SearchPage
        from .search.service import SearchResults

        self.searches += 1
        if self.search_error is not None:
            raise self.search_error
        return SearchResults(SearchPage((), 0, offset, 20), (), keyword, mode)

    def photos_search(self, query, cancelled):
        self.photos_calls += 1
        deadline = monotonic() + self.photos_delay
        while monotonic() < deadline and not cancelled.is_set():
            sleep(0.01)
        return tuple((hit, None) for hit in self.photos_hits), True, ()

    def drive_search(self, query, cancelled, *, directory=None, progress=None, stop=None):
        from .drive.api import DriveResult

        return True, self.drive_result or DriveResult(), ()

    def drive_rows(self, hits):
        return ()


@contextmanager
def _synthetic_search(window, service, *, drive):
    """Dienst und Einstellungen tauschen; Fenster danach unverändert zurück."""
    flow = window.search_flow_part
    runtime = flow.runtime
    saved = (runtime.service, runtime.config, runtime.search_all_accounts,
             window.search_input.text(), window.mode.currentIndex(), window.search_bar.expand_check.isChecked())
    events = []

    def listen(record):
        if record.get('event') in {'photos_result', 'search_retry'}:
            events.append(record)

    from . import diagnostics

    diagnostics.add_listener(listen)
    try:
        runtime.service = service
        runtime.config = replace(runtime.config, include_drive_shared=drive, spelling_enabled=False)
        runtime.search_all_accounts = False
        window.search_bar.expand_check.setChecked(True)
        window.mode.setCurrentIndex(window.mode.findData('all'))
        window.search_input.setText('urlaub')
        yield flow, events
    finally:
        diagnostics.remove_listener(listen)
        if flow.search_running():
            flow.cancel_search()
        runtime.service, runtime.config, runtime.search_all_accounts = saved[:3]
        window.search_input.setText(saved[3])
        window.mode.setCurrentIndex(saved[4])
        window.search_bar.expand_check.setChecked(saved[5])


def _wait(predicate, seconds, message):
    from PySide6.QtTest import QTest

    deadline = monotonic() + seconds
    while not predicate():
        if monotonic() >= deadline:
            raise AssertionError(message())
        wait_ms(10)


def photos_two_searches_step(runner):
    """N1: zwei Suchen kurz nacheinander; das Photos-Ergebnis der zweiten wird übernommen, die Suche wird fertig."""
    from .search.models import SearchHit

    window = runner.window
    hit = replace(SearchHit('urlaub_synthetisch.jpg', '/photo/Synthetisch/urlaub_synthetisch.jpg',
                            '/photo/Synthetisch/urlaub_synthetisch.jpg', False, 'jpg', source='photos'),
                  from_photos=True)
    service = _FakeService(window.service, photos_delay=0.3, photos_hits=(hit,))
    with _synthetic_search(window, service, drive=False) as (flow, events):
        progress = flow.search_progress
        started = monotonic()
        flow.start_search()
        first = progress.photos_id
        _wait(lambda: service.photos_calls >= 1, 5, lambda: 'Die erste Photos-Suche ist nicht gestartet.')
        flow.start_search()
        second = progress.photos_id
        if first is None or second is None or first == second:
            raise AssertionError(f'Zwei Photos-Aufträge erwartet: {first}, {second}')

        def report():
            return (f'Suche nicht fertig: läuft={flow.search_running()}, Fotos={progress.photos_status!r}, '
                    f'Auftrag={progress.photos_id}, Ereignisse={events}')

        _wait(lambda: not flow.search_running() and progress.photos_outcome != 'running', 10, report)
        elapsed = round((monotonic() - started) * 1000, 2)
        applied = [record for record in events if record.get('event') == 'photos_result' and record.get('outcome') == 'applied']
        photos = sum(row_hit.source == 'photos' for row_hit, _ in window.model.rows)
        if progress.photos_outcome != 'complete' or photos != 1 or not applied:
            raise AssertionError(f'Das Photos-Ergebnis der zweiten Suche muss übernommen werden: {report()}, Fotos={photos}')
        if applied[-1].get('count') != 1 or applied[-1].get('complete') is not True or applied[-1].get('errors') != 0:
            raise AssertionError(f'photos_result ohne vollständige Felder: {applied[-1]}')
        window.model.clear()
        return {'photos_status': progress.photos_status, 'photos_treffer': photos, 'suche_fertig': True,
                'photos_result': [record.get('outcome') for record in events if record.get('event') == 'photos_result'],
                'dauer_ms': elapsed}


def universal_failure_step(runner):
    """N2/N4: Universal Search scheitert (1600), Drive meldet Zeitüberschreitung; die Suche wird fertig mit Hinweis."""
    from .drive.api import DriveResult
    from .errors import ApiError

    window = runner.window
    drive = DriveResult((), False, 'Zeitüberschreitung bei der DSM-Abfrage (Timeout: 20 Sekunden).', None, 'timeout')
    service = _FakeService(window.service, search_error=ApiError(1600), drive_result=drive)
    with _synthetic_search(window, service, drive=True) as (flow, _events):
        progress = flow.search_progress
        started = monotonic()
        flow.start_search()

        def report():
            return (f'Suche nicht fertig: läuft={flow.search_running()}, Drive={window.drive.running}/{window.drive.outcome}, '
                    f'Fehler={progress.universal_error!r}, Status={window.status.text()!r}')

        _wait(lambda: service.searches and not flow.search_running(), 10, report)
        elapsed = round((monotonic() - started) * 1000, 2)
        section = window.proxy.section_status.get('universal', '')
        button = window.more_button
        if not section or '1600' not in progress.universal_error:
            raise AssertionError(f'Abschnittszeile ohne Hinweis auf Fehler 1600: {section!r}')
        if button.property('loadCommand') != 'retry' or not button.isEnabled():
            raise AssertionError(f'„Erneut versuchen“ fehlt: {button.text()!r}, aktiv={button.isEnabled()}')
        if window.drive.outcome != 'begrenzt' or 'Zeitüberschreitung' not in window.drive.status:
            raise AssertionError(f'Drive muss als begrenzt mit Zeitüberschreitung enden: {window.drive.outcome}, {window.drive.status}')
        if '1600' not in progress.universal_error:
            raise AssertionError(f'Statuszeile ohne Hinweis: {window.status.text()!r}')
        values = {'suche_fertig': True, 'abschnitt_universal': section, 'knopf': button.text(),
                  'drive': window.drive.outcome, 'hinweis': window.status.text(), 'dauer_ms': elapsed}
        window.model.clear()
        return values


def smb_deviations_step():
    """N5: Kontozuordnung mit Abweichungen zwischen Windows und File Station (#recycle, @eaDir, ein fehlender Ordner)."""
    from threading import Event

    from . import diagnostics
    from .drive.smb_owner import resolve_owners

    homes = {'konto-a': ['dokumente', 'fotos', 'musik', 'rechnungen', 'vorlagen'],
             'konto-b': ['projekte'], 'konto-c': ['archiv', 'dokumente', 'fotos', 'musik', 'rechnungen', 'filme']}

    class Service:
        def __init__(self, account):
            self.account = account

        def folders(self, path, cancelled, offset=0):
            return {'folders': [{'path': '/home/' + name} for name in homes[self.account]], 'next_offset': None}

    windows = {
        # Systemordner und eine Freigabe ohne Leserecht weichen ab; „vorlagen“ fehlt.
        'nas.example.invalid': frozenset({'#recycle', '@eadir', 'dokumente', 'fotos', 'musik', 'rechnungen'}),
        '192.0.2.10': frozenset({'#recycle', 'projekte'}),
        'nas-alias.example.invalid': frozenset({'andere'}),
    }
    events = []

    def listen(record):
        if record.get('event') == 'smb_owner':
            events.append(record)

    diagnostics.add_listener(listen)
    try:
        two = {key: Service(key) for key in ('konto-a', 'konto-b')}
        owners = resolve_owners(windows, two, Event(), list_windows=lambda server, cancelled: windows.get(server))
        close = resolve_owners({'nas.example.invalid': windows['nas.example.invalid']},
                               {key: Service(key) for key in ('konto-a', 'konto-c')}, Event(),
                               list_windows=lambda server, cancelled: windows.get(server))
    finally:
        diagnostics.remove_listener(listen)
    expected = {'nas.example.invalid': 'konto-a', '192.0.2.10': 'konto-b', 'nas-alias.example.invalid': None}
    if owners != expected:
        raise AssertionError(f'Besitzer mit Abweichungen falsch erkannt: {owners}')
    if close != {'nas.example.invalid': None}:
        raise AssertionError(f'Zwei ähnliche Konten (Abstand unter 0,2) dürfen keinen Besitzer ergeben: {close}')
    fields = {'match', 'accounts', 'overlap', 'windows_count', 'nas_count', 'outcome'}
    missing = [sorted(fields - record.keys()) for record in events if fields - record.keys()]
    if len(events) != 4 or missing:
        raise AssertionError(f'smb_owner ohne Diagnosefelder: {missing or events}')
    first = next(record for record in events if record['match'] == 'account' and record['windows_count'] == 4)
    if first['overlap'] != 0.8 or first['nas_count'] != 5:
        raise AssertionError(f'Übereinstimmung falsch gemessen: {first}')
    return {'besitzer': {'abweichend': 'konto-a', 'zweites_konto': 'konto-b', 'unbekannt': 1, 'knapp': None},
            'uebereinstimmung': first['overlap'], 'ereignisse': len(events)}
