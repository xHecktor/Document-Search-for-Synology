"""Abnahme L „Laden und Speicher“: Schrittarten ``laden`` und ``echt_laden`` (Plan 0530).

Vorlage Entwurf ``laden-speicher-0530`` A bis E. ``laden`` arbeitet mit einem gestellten
Suchdienst (``LoadingSearch``), der erfundene Treffer seitenweise liefert, an einer Stelle anhalten oder
scheitern kann und für Drive die echte Seitenschleife ``DriveApi.search_pages`` mit der echten
Wiederholung ``DriveRetry`` durchläuft. Keine Anfrage an die NAS, keine Spuren in den Einstellungen des Anwenders:
Ladeschritt und Speichergrenze gelten nur im Speicher und werden nach dem Schritt zurückgesetzt.
``echt_laden`` sucht an der NAS (nur lesend).

Die Fälle (``fall``) stehen in ``CASES``; die Werte jedes Falls gehen in den Bericht.
"""
from __future__ import annotations

import gc
import re
import socket
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

from . import diagnostics
from .testlauf_echter_weg import _picture, _wait
from .testlauf_wait import wait_ms

CASES = ('ladeschritt_einstellung', 'ladeschritt', 'abbrechen', 'kein_scrollen', 'sortieren_teilweise',
         'speicher_einstellung', 'speicher_grenze', 'ende_nas', 'migration', 'abbruch_verbindung',
         'fusszeile_schmal', 'speicher_messung')
SORTINGS = {'relevanz': 5, 'datum': 4, 'name': 0, 'groesse': 3, 'typ': 1}
BUTTONS = ('Nächste', 'Alle laden', 'Erneut versuchen')
SEARCH_TEXT = 'rechnung'
DRIVE_PAGE = 500
SETTLE_MS = 150
# Erfundener Ausschnitt; drei davon machen etwa 3,4 KB je Treffer (Messung 03.12., ``result_memory``).
SNIPPET = ('Seite {page} · Die <em>Rechnung</em> {number} für die erfundene Bestellung wurde im Beispielordner '
           'abgelegt, geprüft und mit dem Vermerk „bezahlt“ versehen; Betrag, Datum und Empfänger sind frei '
           'erfunden und gehören zu keinem echten Vorgang.')


# Gestellter Dienst ---------------------------------------------------------------------------------
class LoadingSearch:
    """Gestellter Suchdienst: ``hits`` erfundene Treffer der Hauptsuche, ``terms`` Treffer je ähnlichem
    Begriff. ``hold_at`` hält die Seite ab diesem Versatz an (bis Abbruch oder ``release``), ``fail_at``
    lässt sie scheitern (``error``: „Code 1600“ oder Zeitüberschreitung). ``drive_hits`` stellt Drive
    über die echte Seitenschleife; ``drive_fail_at`` lässt Drive ab diesem Versatz scheitern."""

    def __init__(self, real, *, hits=0, terms=None, snippets=1, hold_at=None, fail_at=None, error='',
                 repeats=0, drive_hits=0, drive_fail_at=None, name='Konto'):
        self.real = real
        self.hits = hits
        self.terms = {key.casefold(): value for key, value in (terms or {}).items()}
        self.snippets = snippets
        self.hold_at = hold_at
        self.fail_at = fail_at
        self.error = error
        self.repeats = repeats
        self.drive_hits = drive_hits
        self.drive_fail_at = drive_fail_at
        self.name = name
        self.lock = threading.Lock()
        self.requests = []
        self.failures = []
        self.drive_requests = []
        self.drive_retries = 0
        self.release = threading.Event()
        self.waiting = threading.Event()

    def __getattr__(self, name):
        from .testlauf_runde_0460g import NAS_REQUESTS

        if name in NAS_REQUESTS:
            raise AttributeError(name)
        return getattr(self.real, name)

    def indicate(self, query, event):
        from .search.counts import NativeCounts

        return NativeCounts(self.hits, 0, 0, 0, 0)

    def term_of(self, keyword):
        word = keyword.strip().strip('"').casefold()
        return word if word in self.terms else ''

    def hit(self, term, number):
        from .search.models import SearchHit

        label = term or SEARCH_TEXT
        name = f'{label.capitalize()} {number + 1:05d} – erfunden.pdf'
        path = f'/erfunden/{self.name}/{label}/{number % 40:02d}/{name}'
        snippets = tuple(SNIPPET.format(page=page + 1, number=number + 1) for page in range(self.snippets))
        return SearchHit(name, path, '', False, 'pdf', 1024 + number, f'2026-{number % 12 + 1:02d}-{number % 28 + 1:02d}',
                         doc_id=f'{self.name}-{label}-{number}', snippets=snippets, match_source='both')

    def search(self, keyword, mode, offset, event, *, size=None, query_id=None, query_serial=None, **options):
        from .errors import ApiError, TransportError, UserCancelled
        from .search.models import SearchPage
        from .search.service import SearchResults

        if options.get('probe_only'):
            return SearchResults(SearchPage((), 0, offset, 1), (), keyword, mode)
        term = self.term_of(keyword)
        total = self.terms[term] if term else self.hits
        with self.lock:
            self.requests.append(dict(wort=term or SEARCH_TEXT, offset=offset, size=size, query_id=query_id,
                                      serial=query_serial))
        if not term and self.hold_at is not None and offset >= self.hold_at:
            self.waiting.set()
            while not self.release.is_set():
                if event is not None and event.is_set():
                    raise UserCancelled()
                self.release.wait(.02)
        if not term and self.fail_at is not None and offset >= self.fail_at:
            with self.lock:
                self.failures.append(offset)
            if '1600' in self.error:
                raise ApiError(1600)
            raise TransportError('Zeitüberschreitung bei der DSM-Abfrage (Timeout: 8 Sekunden).', kind='timeout')
        count = max(0, min(size or 100, total - offset))
        if not term and self.fail_at is not None:
            count = min(count, self.fail_at - offset)  # bis zur Stelle liefern, danach scheitert jede Seite
        hits = tuple(self.hit(term, number) for number in range(offset, offset + count))
        return SearchResults(SearchPage(hits, total, offset, size or 100), (None,) * len(hits), keyword, mode)

    def drive_search(self, query, cancelled, *, directory=None, progress=None, stop=None):
        from .search.service import DriveRetry

        api = _StagedDrive(self, cancelled)
        retry = DriveRetry(api, cancelled)
        result = retry.run(lambda: api.search_pages(dict(limit=DRIVE_PAGE), method='list', progress=progress,
                                                    stop=stop))
        self.drive_retries = int(retry.used)
        return True, result, ()

    def drive_rows(self, hits):
        return tuple((hit, None) for hit in hits)


def _drive_api_class():
    from .drive.api import DriveApi

    class StagedDrive(DriveApi):
        """Echte Seitenschleife (``search_pages``) mit erfundenen Drive-Seiten statt der NAS."""

        def __init__(self, stage, cancelled):
            super().__init__(SimpleNamespace(transport=SimpleNamespace(timeout=8)), cancelled)
            self.stage = stage

        def request(self, method, values, *, api=None, version=2):
            from .errors import TransportError

            offset, limit = values['offset'], values['limit']
            stage = self.stage
            with stage.lock:
                stage.drive_requests.append(offset)
            if stage.drive_fail_at is not None and offset >= stage.drive_fail_at:
                raise TransportError('Zeitüberschreitung bei der DSM-Abfrage (Timeout: 8 Sekunden).', kind='timeout')
            end = min(offset + limit, stage.drive_hits)
            return dict(items=[dict(file_id=f'drive-{number}', name=f'Geteilt {number + 1:05d}.pdf',
                                    display_path=f'/shared-with-me/Erfunden/Geteilt {number + 1:05d}.pdf',
                                    type='file', size=2048) for number in range(offset, end)])

    return StagedDrive


def _StagedDrive(stage, cancelled):
    return _drive_api_class()(stage, cancelled)


# Sitzung ------------------------------------------------------------------------------------------
def _account(identifier, name):
    return SimpleNamespace(id=identifier, name=name, username='testlauf', color='grau',
                           dsm_url='https://nas.testlauf.invalid', account_disabled=False)


@contextmanager
def staged(runner, step, services):
    """Gestellter Dienst (``services``: ein Dienst oder zwei Konten), Einstellungen nur im Speicher;
    danach alles zurück (Text, Sortierung, Fenstergröße, Dienst, Konfiguration)."""
    from .search.account_search import AccountSearch
    from .testlauf_runde_0460g import _restore_text, _stage_search, _unstage_search

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    field = window.search_input
    bar = window.search_bar
    history = flow.controls.search_history
    _wait(lambda: not flow.search_running(), 60, 'Suche aus dem Schritt davor läuft noch.')
    header = window.table.horizontalHeader()
    saved = dict(config=runtime.config, service=runtime.service, text=field.text(),
                 expand=bar.expand_check.isChecked(), size=window.size(),
                 sort=(window.proxy.inner.sortColumn(), header.sortIndicatorOrder()))
    first = services[0]
    try:
        history.add_query = lambda *args, **kwargs: None
        history.set_count = lambda *args, **kwargs: None
        runtime.config = replace(runtime.config, load_step=step.get('ladeschritt', 0),
                                 result_memory_mb=step.get('speicher_mb'), page_size=20, spelling_enabled=False,
                                 name_spellings=False, content_spellings=False, history_enabled=False,
                                 include_drive_shared='drive_treffer' in step)
        _stage_search(runtime, first)
        if len(services) > 1:
            accounts = AccountSearch(tuple((_account(f'konto-{index}', service.name), service)
                                           for index, service in enumerate(services)))
            runtime.account_search = accounts
            runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', accounts)
        if bar.expand_check.isChecked():
            bar.expand_check.setChecked(False)
        window.table.sortByColumn(-1, header.sortIndicatorOrder())
        yield window
    finally:
        for service in services:
            service.release.set()
        for name in ('add_query', 'set_count'):
            history.__dict__.pop(name, None)
        flow.cancel_search()
        _wait(lambda: not flow.search_running(), 30, 'Die gestellte Suche endet nicht.')
        runtime.account_search = None
        _unstage_search(runtime, saved['service'])
        runtime.config = saved['config']
        bar.expand_check.setChecked(saved['expand'])
        _restore_text(field, saved['text'])
        window.table.sortByColumn(*saved['sort'])
        window.resize(saved['size'])


def search(window, text=SEARCH_TEXT):
    window.search_input.setText(text)
    window.search_flow_part.start_search()


def settle(window, seconds=60, what='Die gestellte Suche kommt nicht zur Ruhe.'):
    """Warten, bis keine Seite, Zählung, Drive- oder Begriffssuche mehr läuft (``SETTLE_MS`` ruhig)."""
    flow = window.search_flow_part
    quiet = [None]

    def calm():
        if flow.search_running() or flow.search_progress.loading or flow.related.single_inflight:
            quiet[0] = None
            return False
        quiet[0] = quiet[0] or time.monotonic()
        return time.monotonic() - quiet[0] >= SETTLE_MS / 1000

    _wait(calm, seconds, what)


def loaded(window, source=None):
    rows = window.model.rows
    if source == 'drive':
        return sum(hit.source == 'drive' for hit, _ in rows)
    return sum(hit.source != 'drive' for hit, _ in rows)


def main_search(window):
    """Runde L1, Punkt 5: Treffer der Hauptsuche (ohne Drive und ohne Schreibweisen aus S-d/S-e).

    Nur sie zählt der Ladeschritt; Schreibweisen kommen als eigene Anfragen dazu."""
    return sum(hit.source != 'drive' and not hit.spelling for hit, _ in window.model.rows)


def buttons(window):
    return [button.text() for button in (window.next_button, window.more_button) if button.isVisible()]


def footer(window):
    return window.load_state.text() if window.load_state.isVisible() else ''


def _load_command(text):
    if text.startswith("Nächste "):
        return "next"
    return {"Alle laden": "all", "Erneut versuchen": "retry"}[text]


def compare_buttons(problems, values, window, expected):
    shown = [widget.property("loadCommand") for widget in (window.next_button, window.more_button)
             if widget.isVisible()]
    values["knoepfe"] = buttons(window)
    if shown != [_load_command(text) for text in expected]:
        problems.append(f"Unerwartete Ladeknöpfe: {values['knoepfe']} statt {expected}")


def compare_footer(problems, values, window, expected):
    values["fusszeile"] = footer(window)
    shown = window.load_state.property("loadState") if window.load_state.isVisible() else ""
    if expected.startswith("unvollständig: Speichergrenze"):
        state = "memory"
    elif expected.startswith("unvollständig: die NAS"):
        state = "nas_end"
    else:
        state = {"Ladeschritt fertig": "step_complete", "Laden angehalten": "stopped", "": ""}[expected]
    if shown != state:
        problems.append(f"Unerwarteter Ladezustand: {values['fusszeile']} statt {expected}")


def click(window, text):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    button = next((button for button in (window.next_button, window.more_button)
                   if button.isVisible() and button.property("loadCommand") == _load_command(text)), None)
    if button is None:
        raise AssertionError(f'Knopf „{text}“ fehlt in der Fußzeile; sichtbar: {buttons(window)}.')
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def notice(window):
    label = window.search_flow_part.controls.filter_scope_notice
    if not label.isVisible():
        return None
    return re.sub(r'<[^>]+>', '', str(label.property('scope_text') or label.text())).strip()


def compare(problems, values, key, actual, expected):
    values[key] = actual
    if actual != expected:
        problems.append(f'{key}: {actual!r} statt {expected!r}')


def finish(problems, values):
    if problems:
        error = AssertionError('; '.join(problems))
        error.values = values  # Runde L1, Punkt 4: Messwerte auch im fehlgeschlagenen Schritt
        raise error
    return values


def _keep_values(runner, error, **extra):
    """Werte eines fehlgeschlagenen Schritts in den Bericht (``record_step`` nach ``fail``)."""
    target = getattr(runner, 'extra', None)
    if isinstance(target, dict):
        target.update(getattr(error, 'values', {}), **extra)


# Schritte -----------------------------------------------------------------------------------------
def load_step(runner, step):
    """``laden``: ein Fall aus ``CASES``."""
    case = step['fall']
    handler = {'ladeschritt_einstellung': setting_case, 'ladeschritt': step_case, 'abbrechen': cancel_case,
               'kein_scrollen': scroll_case, 'sortieren_teilweise': sort_case,
               'speicher_einstellung': memory_setting_case, 'speicher_grenze': memory_limit_case,
               'ende_nas': nas_end_case, 'migration': migration_case, 'abbruch_verbindung': connection_case,
               'fusszeile_schmal': narrow_case, 'speicher_messung': measurement_case}[case]
    try:
        values = handler(runner, step)
    except AssertionError as error:
        _keep_values(runner, error, fall=case)
        raise
    values['fall'] = case
    return values


def _stage(runner, step, **options):
    window = runner.window
    real = window.search_flow_part.runtime.service
    return LoadingSearch(real, hits=step.get('treffer', 0), terms=step.get('begriffe'),
                         snippets=step.get('ausschnitte_je_treffer', 1), drive_hits=step.get('drive_treffer', 0),
                         **options)


@contextmanager
def _settings_dialog(runner, config):
    """Einstellungen für einen Schritt; Runde L1, Punkt 1: beim Testlauf angemeldet (kein „unerwartetes
    Dialogfenster“), danach selbst geschlossen und abgewartet, bis das Fenster zu und gelöscht ist."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    from .ui.dialogs import SettingsDialog

    dialog = SettingsDialog(config, parent=runner.window)
    dialog.tabs.set_page('search')
    known = getattr(runner, 'surface_dialogs', None)
    if known is not None:
        known.add(dialog)
    try:
        yield dialog
    finally:
        dialog.reject()
        dialog.close()
        dialog.deleteLater()
        ends = time.monotonic() + 5
        while isValid(dialog) and time.monotonic() < ends:
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            wait_ms(10)
        if known is not None:
            known.discard(dialog)
        if isValid(dialog) and dialog.isVisible():
            raise AssertionError('Die Einstellungen schließen sich nicht.')


def _form_rows(dialog, title):
    from .ui.kit import Form, Section

    section = next((section for section in dialog.findChildren(Section) if section.title_label.text() == title), None)
    if section is None:
        raise AssertionError(f'Abschnitt „{title}“ fehlt in den Einstellungen.')
    rows = [row.label.text() for form in section.findChildren(Form) for row in form.rows]
    return section, rows


def setting_case(runner, step):
    """Punkt 1 und 8: Zeilen unter Einstellungen › Suche › Leistung, Standard 0."""
    from PySide6.QtWidgets import QApplication, QLabel

    from .config.settings import Config

    problems, values = [], {}
    window = runner.window
    compare(problems, values, 'ladeschritt_standard', Config().load_step, step.get('ladeschritt_standard', 0))
    with _settings_dialog(runner, window.config) as dialog:
        from .ui.settings_search import SettingsSearchTexts

        section, rows = _form_rows(dialog, SettingsSearchTexts.tr('Performance'))
        if 'zeilen_leistung' in step:
            compare(problems, values, 'zeilen_leistung', rows, step['zeilen_leistung'])
        texts = {label.text() for label in dialog.findChildren(QLabel)}
        left = [text for text in step.get('nicht_mehr', ()) if any(text in shown for shown in texts)]
        compare(problems, values, 'noch_vorhanden', left, [])
        if step.get('bild'):
            section.set_expanded(True)
            dialog.resize(1000, 640)
            dialog.show()
            QApplication.processEvents()
            values['bild'] = _picture(runner, dialog, 'laden-einstellung')
    values['dialog_geschlossen'] = True
    return finish(problems, values)


def step_case(runner, step):
    """Punkt 1 und 2: Ladeschritt, Seiten, Fußzeile, „Nächste N“, „Alle laden“, Begriffe, Konten, Drive."""
    problems, values = [], {}
    if 'konten' in step:
        stages = [_stage(runner, dict(step, treffer=count), name=name) for name, count in step['konten'].items()]
    else:
        stages = [_stage(runner, step)]
    with staged(runner, step, stages) as window:
        search(window)
        settle(window)
        if 'begriffe' in step:
            term = next(iter(step['begriffe']))
            window.search_flow_part.related.search_related_term(SEARCH_TEXT, term)
            settle(window)
            rows = [hit for hit, _ in window.model.rows if getattr(hit, 'variant_text', '') or
                    term in hit.share_path]
            values['begriff_geladen'] = len(rows)
            started = 0 < len(rows) < step['begriffe'][term]
            if 'begriff_angefangen' in step:
                compare(problems, values, 'begriff_angefangen', started, step['begriff_angefangen'])
        before = [dict(request) for stage in stages for request in stage.requests]
        if 'seiten' in step:
            compare(problems, values, 'seiten', [request['size'] for request in before], step['seiten'])
        # Mit Klick ohne ``geladen_danach`` steht ``geladen`` für den Stand nach dem Klick; davor gilt der Schritt.
        after_key = 'geladen' if 'klick' in step and 'geladen_danach' not in step else 'geladen_danach'
        if after_key == 'geladen':
            compare(problems, values, 'geladen_vorher', loaded(window), step['ladeschritt'])
        elif 'geladen' in step:
            compare(problems, values, 'geladen', loaded(window), step['geladen'])
        if 'drive_treffer' in step:
            compare(problems, values, 'drive_geladen', loaded(window, 'drive'), step['drive_geladen'])
        if 'klick' in step:
            values['knoepfe_vorher'] = buttons(window)
            click(window, step['klick'])
            settle(window, 120)
            compare(problems, values, after_key, loaded(window), step[after_key])
            if step.get('gleiche_query_id'):
                after = [request for stage in stages for request in stage.requests][len(before):]
                ids = {request['query_id'] for request in before + after if request['wort'] == SEARCH_TEXT}
                serials = [request['serial'] for request in before + after if request['wort'] == SEARCH_TEXT]
                values.update(query_ids=len(ids), serials_steigen=serials == sorted(serials) and
                              len(set(serials)) == len(serials), nach_klick_angefragt=len(after))
                if len(ids) != 1 or not values['serials_steigen'] or not after:
                    problems.append(f'Fortsetzen mit anderer query_id oder ohne neue Seite: {values}')
                values['erste_anfrage_nach_klick'] = after[0]['offset'] if after else None
                if after and after[0]['offset'] != step.get('ladeschritt'):
                    problems.append(f'„Nächste“ setzt bei {after[0]["offset"]} statt {step.get("ladeschritt")} fort.')
        if 'fusszeile' in step:
            compare_footer(problems, values, window, step['fusszeile'])
        if 'knoepfe' in step:
            compare_buttons(problems, values, window, step['knoepfe'])
        values['anfragen'] = sum(len(stage.requests) for stage in stages)
        if step.get('bild'):
            values['bild'] = _picture(runner, window, 'laden-ladeschritt')
    return finish(problems, values)


def cancel_case(runner, step):
    """Punkt 3: „Abbrechen“ hält an („Laden angehalten“); vorübergehender Fehler: „Erneut versuchen“."""
    problems, values = [], {}
    if 'fehler_vorubergehend' in step:
        stage = _stage(runner, step, fail_at=20, error=step['fehler_vorubergehend'])
    else:
        stage = _stage(runner, step, hold_at=step['abbrechen_nach'])
    with staged(runner, step, [stage]) as window:
        search(window)
        if 'abbrechen_nach' in step:
            _wait(lambda: stage.waiting.is_set() and loaded(window) >= step['abbrechen_nach'], 60,
                  lambda: f'Die gestellte Suche hält nicht bei {step["abbrechen_nach"]} an ({loaded(window)}).')
            wait_ms(50)
            window.cancel_button.trigger()
        settle(window)
        values['geladen'] = loaded(window)
        if 'fusszeile' in step:
            compare_footer(problems, values, window, step['fusszeile'])
        compare_buttons(problems, values, window, step['knoepfe'])
    return finish(problems, values)


def scroll_case(runner, step):
    """Punkt 4: ans Ende der Liste scrollen lädt nichts nach."""
    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window)
        before = len(stage.requests)
        if step.get('ans_ende_scrollen'):
            bar = window.table.verticalScrollBar()
            for _ in range(3):
                bar.setValue(bar.maximum())
                wait_ms(150)
        settle(window)
        compare(problems, values, 'geladen', loaded(window), step['geladen'])
        compare(problems, values, 'neue_anfragen', len(stage.requests) - before, 0)
    return finish(problems, values)


def sort_case(runner, step):
    """Punkt 5: Hinweis „Sortiert sind … von … Treffern. Alle laden“; Umsortieren lädt nichts nach."""
    from PySide6.QtCore import Qt

    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window)
        before = len(stage.requests)
        column = SORTINGS[step['sortierung']]
        window.table.sortByColumn(column if column != 5 else -1, Qt.SortOrder.DescendingOrder)
        wait_ms(SETTLE_MS)
        settle(window)
        values["hinweis"] = notice(window)
        scope = window.search_flow_part.controls.filter_scope_notice.property("scopeState")
        expected = step["hinweis"]
        if expected is None:
            if scope is not None:
                problems.append(f"Unerwarteter Hinweis: {values['hinweis']}")
        else:
            counts = re.findall(r"\d[\d.]*", expected)
            planned = ("sorted", *(int(value.replace(".", "")) for value in counts))
            if tuple(scope or ()) != planned:
                problems.append(f"Sortierumfang: {values['hinweis']} statt {expected}")
        compare(problems, values, 'neue_anfragen', len(stage.requests) - before, 0)
        if 'geladen' in step:
            compare(problems, values, 'geladen', loaded(window), step['geladen'])
        if step.get('bild'):
            values['bild'] = _picture(runner, window, 'laden-sortieren')
    return finish(problems, values)


def memory_setting_case(runner, step):
    """Punkt 6: Standard 25 % des Arbeitsspeichers (mindestens 512 MB), „reicht für etwa N Treffer“."""
    from unittest.mock import patch

    from PySide6.QtTest import QTest

    from .ocr import capacity
    from .ui.settings_search import chosen_memory

    problems, values = [], {}
    window = runner.window
    cores = capacity.specs()[0]
    with patch.object(capacity, 'specs', lambda **_: (cores, step['arbeitsspeicher_mb'])):
        with _settings_dialog(runner, replace(window.config, result_memory_mb=None)) as dialog:
            field = dialog.result_memory_mb
            compare(problems, values, 'standard_mb', field.limit(), step['standard_mb'])
            if 'anzeige' in step:
                compare(problems, values, 'anzeige', dialog.result_memory_hits.text(), step['anzeige'])
            compare(problems, values, 'gewaehlt_ohne_eingabe', chosen_memory(dialog), None)
            if 'eingabe_mb' in step:
                edit = field.lineEdit()
                edit.selectAll()
                QTest.keyClicks(edit, str(step['eingabe_mb']))
                wait_ms(0)
                compare(problems, values, 'anzeige_danach', dialog.result_memory_hits.text(), step['anzeige_danach'])
                compare(problems, values, 'gewaehlt', chosen_memory(dialog), step['eingabe_mb'])
    return finish(problems, values)


def memory_limit_case(runner, step):
    """Punkt 6: Speichergrenze erreicht → Laden hört auf, Fußzeile, keine Knöpfe; Drive ebenso."""
    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window, 120)
        memory = window.search_flow_part.search_progress.memory
        values.update(geschaetzt_bytes=memory.used, grenze_bytes=memory.limit_bytes)
        if 'geladen_hoechstens' in step:
            values['geladen'] = loaded(window)
            if values['geladen'] > step['geladen_hoechstens']:
                problems.append(f'{values["geladen"]} Treffer geladen statt höchstens {step["geladen_hoechstens"]}.')
            compare_footer(problems, values, window, step['fusszeile'])
            compare_buttons(problems, values, window, step['knoepfe'])
        if 'drive_geladen_hoechstens' in step:
            values['drive_geladen'] = loaded(window, 'drive')
            values['drive_status'] = window.drive.status
            if values['drive_geladen'] > step['drive_geladen_hoechstens']:
                problems.append(f'Drive: {values["drive_geladen"]} statt höchstens {step["drive_geladen_hoechstens"]}.')
            if window.drive.end_reason != 'memory':
                problems.append(f'Drive-Status ohne Speichergrenze: {window.drive.status!r}')
    return finish(problems, values)


def nas_end_case(runner, step):
    """Punkt 7: scheitert eine Seite nach der vorhandenen Wiederholung, endet das Laden dieser Quelle."""
    problems, values = [], {}
    if 'drive_treffer' in step:
        stage = _stage(runner, step, drive_fail_at=step['drive_scheitert_ab'])
    else:
        stage = _stage(runner, step, fail_at=step['seite_scheitert_ab'], error=step.get('fehler', ''),
                       repeats=step.get('wiederholungen', 0))
    with staged(runner, step, [stage]) as window:
        search(window)
        settle(window, 180)
        if 'drive_treffer' in step:
            values['drive_geladen'] = loaded(window, 'drive')
            values["drive_fusszeile"] = window.drive.status
            if window.drive.end_reason != "nas_end":
                problems.append(f"Drive-Abrufzustand: {window.drive.status}")
            compare(problems, values, 'drive_wiederholungen', stage.drive_retries, step.get('drive_wiederholungen', 1))
        else:
            values['geladen'] = loaded(window)
            # Die vorhandene Wiederholung (Universal Search 2, 5, 10 s) liegt im echten Dienst; der gestellte
            # Dienst scheitert je Anfrage der App einmal. Danach fragt die App an dieser Stelle nicht mehr.
            compare(problems, values, 'anfragen_an_der_stelle', len(stage.failures), 1)
            values['wiederholungen_im_dienst'] = step.get('wiederholungen', 0)
            if 'fusszeile' in step:
                compare_footer(problems, values, window, step['fusszeile'])
            compare_buttons(problems, values, window, step['knoepfe'])
        if step.get('bild'):
            values['bild'] = _picture(runner, window, 'laden-ende-nas')
    return finish(problems, values)


def migration_case(runner, step):
    """Punkt 8: Übernahme ``preload_results`` → Ladeschritt; ``cache_limit``, ``drive_max_hits`` entfallen."""
    from .config.settings import Config

    problems, values = [], {}
    config = Config.from_settings(dict(step['alt']))
    compare(problems, values, 'ladeschritt', config.load_step, step['neu']['ladeschritt'])
    written = config.to_settings()
    kept = [key for key in step.get('nicht_uebernommen', ()) if key in written or hasattr(config, key)]
    compare(problems, values, 'uebernommen', kept, [])
    return finish(problems, values)


class SilentServer:
    """Örtlicher Server, der Verbindungen annimmt und nie antwortet (keine NAS)."""

    def __init__(self, hold_s):
        self.socket = socket.socket()
        self.socket.bind(('127.0.0.1', 0))
        self.socket.listen(8)
        self.socket.settimeout(.1)
        self.connections = []
        self.hold_s = hold_s
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self.run, name='testlauf-stummer-server', daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'https://127.0.0.1:{self.socket.getsockname()[1]}'

    def run(self):
        ends = time.monotonic() + self.hold_s
        while not self.stopped.is_set() and time.monotonic() < ends:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                continue
            self.connections.append(connection)
        self.close()

    def close(self):
        self.stopped.set()
        for connection in self.connections:
            connection.close()
        self.socket.close()


def connection_case(runner, step):
    """Punkt 8a: Abbrechen schließt die Verbindung; Schließen der App wartet nicht auf Lesezugriffe."""
    from .api.transport import HttpsTransport, nas_request_slots

    problems, values = [], {}
    server = SilentServer(step['anfrage_dauer_ms'] / 1000)
    try:
        transport = HttpsTransport(server.url, timeout=30)
        if step.get('schliessen'):
            return close_case(runner, step, transport, server)
        cancelled = threading.Event()
        outcome = {}

        def read():
            try:
                with transport.response({'api': 'SYNO.Testlauf.Stumm'}, cancelled=cancelled) as response:
                    response.read()
                outcome['ergebnis'] = 'Antwort'
            except Exception as error:  # Ergebnisart geht in den Bericht
                outcome['ergebnis'] = type(error).__name__
            outcome['ende'] = time.monotonic()

        thread = threading.Thread(target=read, name='testlauf-abbruch-anfrage', daemon=True)
        thread.start()
        _wait(lambda: server.connections, 5, 'Die Anfrage erreicht den örtlichen Server nicht.')
        wait_ms(max(0, step.get('abbrechen_nach_ms', 500) - 50))
        aborted = time.monotonic()
        cancelled.set()
        _wait(lambda: 'ende' in outcome, step['anfrage_dauer_ms'] / 1000 + 5, 'Die Anfrage endet nicht.')
        values['zurueck_ms'] = round((outcome['ende'] - aborted) * 1000, 1)
        if values['zurueck_ms'] > step.get('zurueck_hoechstens_ms', 300):
            problems.append(f'Zurück nach {values["zurueck_ms"]} ms statt höchstens {step["zurueck_hoechstens_ms"]} ms.')
        compare(problems, values, 'ergebnis', outcome['ergebnis'], step.get('ergebnis', 'UserCancelled'))
        if 'platz_frei' in step:
            compare(problems, values, 'platz_frei', nas_request_slots(transport.base_url).snapshot()[0] == 0,
                    step['platz_frei'])
    finally:
        server.close()
    return finish(problems, values)


class _StandInService:
    """Dienst des Ersatzfensters: ``close_session`` meldet ihn ab und schließt ihn (hier ohne Wirkung)."""

    def logout(self):
        pass

    def close(self):
        pass


def close_case(runner, step, transport, server):
    """Schließen mit hängendem Lesezugriff: ``CloseCoordinator`` mit Ersatzfenster (das Testlauf-Fenster
    bleibt offen); gemessen bis „bereit zum Schließen“, hartes Beenden wird nur aufgezeichnet."""
    from PySide6.QtCore import QRunnable, QThreadPool
    from PySide6.QtWidgets import QWidget

    from .ui.close_coordinator import CloseCoordinator

    problems, values = [], {}
    stand_in = QWidget()
    stand_in.transfers = SimpleNamespace(manager=SimpleNamespace(busy=False))
    stand_in.service = _StandInService()  # hashbar wie ein echter Dienst (Runde L1, Punkt 3)
    stand_in.config = SimpleNamespace(logout_on_exit=False)
    stand_in.demo = True
    stand_in._runtime = None
    pool = QThreadPool(stand_in)
    outcome = {}

    class Read(QRunnable):
        def run(self):
            try:
                with transport.response({'api': 'SYNO.Testlauf.Stumm'}) as response:
                    response.read()
                outcome['ergebnis'] = 'Antwort'
            except Exception as error:
                outcome['ergebnis'] = type(error).__name__

    exits, steps = [], []

    def listen(record):
        if record.get('event') in ('close_step', 'ui_exception'):
            steps.append(record)

    pool.start(Read())
    _wait(lambda: server.connections, 5, 'Die Anfrage erreicht den örtlichen Server nicht.')
    wait_ms(100)
    started = time.monotonic()
    coordinator = CloseCoordinator(stand_in, (pool,), office_stop=lambda: None, exit_process=exits.append)
    diagnostics.add_listener(listen)
    try:
        coordinator.start()
        _wait(lambda: getattr(stand_in, '_close_ready', False) or exits, 10, 'Schließen endet nicht.')
        values['beendet_ms'] = round((time.monotonic() - started) * 1000, 1)
        values['ergebnis'] = outcome.get('ergebnis', 'läuft')
        values['schritte'] = [f"{row.get('step', row['event'])}: {row.get('outcome', row.get('exception'))}"
                              for row in list(steps)]
        if values['beendet_ms'] > step['beendet_hoechstens_ms']:
            problems.append(f'Beendet nach {values["beendet_ms"]} ms statt höchstens {step["beendet_hoechstens_ms"]} ms.')
        compare(problems, values, 'hart_beendet', bool(exits), step.get('hart_beendet', False))
        # Runde L1, Punkt 3: der Lesezugriff endet abgebrochen, kein Schritt scheitert.
        compare(problems, values, 'ergebnis', values['ergebnis'], 'UserCancelled')
        failed = [row for row in steps if row.get('outcome') == 'error' or row['event'] == 'ui_exception']
        if failed:
            problems.append(f'Schritt beim Schließen fehlgeschlagen: {values["schritte"]}.')
    finally:
        diagnostics.remove_listener(listen)
        coordinator.cancel_watchdogs()
        pool.waitForDone(2000)
        stand_in.deleteLater()
    return finish(problems, values)


def gap_before_downloads(window):
    """Runde N2: Abstand in px vom rechten Rand des letzten sichtbaren Elements vor „Downloads“ bis „Downloads“
    (ausgeblendete Elemente halten keinen Platz; höchstens ``tokens.SPACE_M``)."""
    from PySide6.QtCore import QPoint

    footer = window.status_footer
    downloads = window.transfers.button
    left = downloads.mapTo(footer, QPoint(0, 0)).x()
    before = (window.result_status.details_button, window.progress, window.load_state, window.next_button,
              window.more_button, window.files.show_folder)
    rights = [widget.mapTo(footer, QPoint(widget.width(), 0)).x() for widget in before
              if widget.isVisible() and widget.mapTo(footer, QPoint(0, 0)).x() < left]
    return left - max(rights) if rights else None


def narrow_case(runner, step):
    """Punkt 9: Fußzeile bei 900 px: Knöpfe sichtbar und vollständig, keine Überlappung."""
    problems, values = [], {}
    stage = _stage(runner, step)
    with staged(runner, step, [stage]) as window:
        window.resize(step['fensterbreite'], max(window.height(), 600))
        wait_ms(50)
        search(window)
        settle(window)
        wait_ms(50)
        values['fensterbreite'] = window.width()
        visible = [widget for widget in (window.result_status.summary, window.result_status.details_button,
                                         window.progress, window.load_state, window.next_button,
                                         window.more_button, window.files.show_folder,
                                         window.transfers.button, window.network_location.button,
                                         window.account_controls.button) if widget.isVisible()]
        boxes = [(widget, widget.rect().translated(widget.mapTo(window, widget.rect().topLeft()))) for widget in visible]
        overlaps = [(type(a).__name__ + ':' + a.objectName(), type(b).__name__ + ':' + b.objectName())
                    for index, (a, box) in enumerate(boxes) for b, other in boxes[index + 1:]
                    if box.intersects(other)]
        if 'ueberlappung' in step:
            compare(problems, values, 'ueberlappung', bool(overlaps), step['ueberlappung'])
            values['ueberlappungen'] = overlaps
        shown = buttons(window)
        if 'knoepfe_sichtbar' in step:
            compare(problems, values, 'knoepfe_sichtbar', len(shown) == 2, step['knoepfe_sichtbar'])
        cut = [button.text() for button in (window.next_button, window.more_button)
               if button.isVisible() and button.width() < button.sizeHint().width()]
        compare(problems, values, 'knoepfe_abgeschnitten', cut, [])
        right = window.statusBar().mapTo(window, window.statusBar().rect().topRight()).x()
        outside = [widget.objectName() or type(widget).__name__ for widget, box in boxes if box.right() > right]
        compare(problems, values, 'ausserhalb', outside, [])
        values.update(knoepfe=shown, fusszeile=footer(window), fusszeile_gekuerzt=window.load_state.is_elided())
        from .ui.kit import tokens

        gap = gap_before_downloads(window)
        values['luecke_vor_downloads'] = gap
        if gap is not None and gap > tokens.SPACE_M:
            problems.append(f'Lücke vor „Downloads“: {gap} px (höchstens {tokens.SPACE_M})')
        if step.get('bild'):
            values['bild'] = _picture(runner, window, 'laden-fusszeile-schmal')
    return finish(problems, values)


def process_memory():
    """Belegter Prozessspeicher in Bytes (Windows: private Bytes; Linux: RSS; sonst Höchstwert)."""
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),
                        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                        ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t),
                        ('PrivateUsage', ctypes.c_size_t)]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        # Runde L1, Punkt 4: Rückgabe- und Argumenttypen festlegen; ohne sie wird der Pseudo-Handle (-1) von
        # ``GetCurrentProcess`` als 32-Bit-Zahl übergeben. ``K32…`` steht in kernel32 (ab Windows 7).
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetCurrentProcess.argtypes = []
        query = getattr(kernel, 'K32GetProcessMemoryInfo', None) or ctypes.WinDLL('psapi').GetProcessMemoryInfo
        query.restype = wintypes.BOOL
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise OSError(f'GetProcessMemoryInfo fehlgeschlagen (Fehler {ctypes.get_last_error()}).')
        return int(counters.PrivateUsage)
    try:
        with open('/proc/self/status', encoding='ascii') as status:
            for line in status:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == 'darwin' else peak * 1024)


def measure_child(hits, snippets):
    """``main.py --speicher-messung N S``: frischer Prozess mit dem Hauptfenster (ohne Anzeige, gestellter
    Dienst, Einstellungen im Zeitordner); lädt N erfundene Treffer mit je S Ausschnitten und schreibt Zuwachs
    des Prozessspeichers und Schätzung als JSON. Ein frischer Prozess, weil freigegebener Speicher früherer
    Schritte sonst wiederverwendet wird und den Zuwachs kleiner erscheinen lässt."""
    import json
    import os
    from pathlib import Path

    try:
        values = _measure(hits, snippets)
    except BaseException as error:  # noqa: BLE001 - Art und Stelle gehen in den Bericht des Testlaufs
        import traceback

        frames = ';'.join(f'{Path(frame.filename).name}:{frame.name}:{frame.lineno}'
                          for frame in traceback.extract_tb(error.__traceback__)[-6:])
        os.write(1, (json.dumps({'fehler': type(error).__name__, 'stelle': frames}) + '\n').encode('ascii'))
        return 1
    # Ohne Schließen (``CloseCoordinator``): der Messprozess endet sofort, der Zeitordner wird gelöscht.
    os.write(1, (json.dumps(values) + '\n').encode('ascii'))
    return 0


def _measure(hits, snippets):
    import tempfile
    from pathlib import Path

    from PySide6.QtWidgets import QApplication

    from .config.settings import Config, SettingsStore
    from .search.result_memory import estimate_rows
    from .ui.demo import DemoService
    from .ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(['speicher-messung'])
    config = Config(page_size=20, load_step=0, history_enabled=False, spelling_enabled=False,
                    name_spellings=False, content_spellings=False, include_drive_shared=False,
                    result_memory_mb=1024 * 1024)
    with tempfile.TemporaryDirectory(prefix='speicher-messung-', ignore_cleanup_errors=True) as folder:
        service = LoadingSearch(DemoService(config), hits=hits, snippets=snippets)
        window = MainWindow(config, SettingsStore(Path(folder) / 'settings.json'), service=service,
                            service_factory=DemoService, demo=True)
        _wait(lambda: not window.jobs, 30, 'Das Messfenster kommt nicht zur Ruhe.')
        wait_ms(200)
        gc.collect()
        before = process_memory()
        started = time.monotonic()
        search(window)
        settle(window, 600)
        gc.collect()
        grown = process_memory() - before
        values = dict(treffer=loaded(window), zuwachs_bytes=grown, schaetzung_bytes=estimate_rows(window.model.rows),
                      dauer_s=round(time.monotonic() - started, 1))
        window.search_flow_part.cancel_search()
        window.hide()
    app.processEvents()
    return values


def measurement_case(runner, step):
    """Punkt 10: Zuwachs des Prozessspeichers beim Laden von N Treffern gegen die Schätzung."""
    import json
    import subprocess

    from . import console_process
    from .testlauf_startbild import main_command

    problems = []
    completed = console_process.run(
        main_command('--speicher-messung', str(step['treffer']), str(step.get('ausschnitte_je_treffer', 3))),
        purpose='speicher_messung', stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding='utf-8', errors='replace', timeout=600)
    # Runde L1, Punkt 4: Ausgaben des Messprozesses (je die letzten 20 Zeilen) gehören zu den Messwerten.
    lines = (completed.stdout or '').strip().splitlines()
    result = {}
    if lines:
        try:
            result = json.loads(lines[-1])
        except ValueError:
            result = {}
    if completed.returncode or 'treffer' not in result:
        values = dict(rueckgabe=completed.returncode, stdout=lines[-20:],
                      stderr=(completed.stderr or '').strip().splitlines()[-20:], **result)
        problems.append(f'Messprozess endet mit {completed.returncode}'
                        + (f' ({result["fehler"]} bei {result.get("stelle")})' if 'fehler' in result else '') + '.')
        return finish(problems, values)
    values = result
    hits, grown, estimate = values['treffer'], values['zuwachs_bytes'], values['schaetzung_bytes']
    values.update(zuwachs_je_treffer=round(grown / max(1, hits)), schaetzung_je_treffer=round(estimate / max(1, hits)))
    compare(problems, values, 'geladen', hits, step['treffer'])
    factor = step.get('abweichung_hoechstens_faktor', 2)
    ratio = max(grown, 1) / max(estimate, 1)
    values['verhaeltnis'] = round(ratio, 2)
    if not 1 / factor <= ratio <= factor:
        problems.append(f'Zuwachs {grown} Bytes und Schätzung {estimate} Bytes weichen um mehr als Faktor {factor} ab.')
    return finish(problems, values)


# echt_laden ---------------------------------------------------------------------------------------
def real_step(runner, step):
    """``echt_laden``: an der NAS (nur lesend), Ladeschritt nur im Speicher; danach zurück."""
    from PySide6.QtCore import Qt

    from .testlauf_runde_0460g import _restore_text

    problems, values = [], {}
    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    _wait(lambda: not flow.search_running(), 60, 'Suche aus dem Schritt davor läuft noch.')
    header = window.table.horizontalHeader()
    saved = dict(config=runtime.config, text=window.search_input.text(),
                 sort=(window.proxy.inner.sortColumn(), header.sortIndicatorOrder()))
    try:
        runtime.config = replace(runtime.config, load_step=step['ladeschritt'])
        window.table.sortByColumn(-1, header.sortIndicatorOrder())
        search(window, step['tippen'])
        settle(window, 900, 'Die Suche an der NAS kommt nicht zur Ruhe.')
        progress = flow.search_progress
        values.update(geladen=loaded(window), geladen_hauptsuche=main_search(window), knoepfe=buttons(window),
                      fusszeile=footer(window))
        if 'erwartet_geladen' in step:
            compare(problems, values, 'geladen_hauptsuche', main_search(window), step['erwartet_geladen'])
        if step.get('ohne_halt'):
            compare(problems, values, 'angehalten', progress.step_done, False)
        steps = []
        for text in step.get('klicks', ()):
            click(window, text)
            settle(window, 900, f'Nach „{text}“ kommt die Suche nicht zur Ruhe.')
            steps.append(dict(klick=text, geladen=loaded(window), geladen_hauptsuche=main_search(window),
                              knoepfe=buttons(window), fusszeile=footer(window)))
        if steps:
            values['klicks'] = steps
            first = step['klicks'][0]
            if (first.startswith('Nächste') and steps[0]['knoepfe']
                    and steps[0]['geladen_hauptsuche'] != 2 * step['ladeschritt']):
                problems.append(f'„{first}“ lädt in der Hauptsuche bis {steps[0]["geladen_hauptsuche"]} '
                                f'statt {2 * step["ladeschritt"]}.')
            if step['klicks'][-1] == 'Alle laden' and steps[-1]['knoepfe']:
                problems.append(f'Nach „Alle laden“ bleiben Knöpfe: {steps[-1]["knoepfe"]}.')
        if 'sortierung_danach' in step:
            before = len(window.model.rows)
            column = SORTINGS[step['sortierung_danach']]
            window.table.sortByColumn(column if column != 5 else -1, Qt.SortOrder.DescendingOrder)
            settle(window, 60)
            values.update(hinweis=notice(window), nachgeladen=len(window.model.rows) - before)
            if values['nachgeladen']:
                problems.append(f'Sortieren lud {values["nachgeladen"]} Treffer nach.')
        if step.get('bild'):
            values['bild'] = _picture(runner, window, 'echt-laden')
    except AssertionError as error:
        _keep_values(runner, error, **values)
        raise
    finally:
        flow.cancel_search()
        runtime.config = saved['config']
        _restore_text(window.search_input, saved['text'])
        window.table.sortByColumn(*saved['sort'])
    try:
        return finish(problems, values)
    except AssertionError as error:
        _keep_values(runner, error)
        raise
