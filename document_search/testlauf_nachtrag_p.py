"""Testlauf-Schritte für Auftrag 42, Nachtrag P (Testlauf 0440l und Sichtung).

Alle Schritte arbeiten mit erzeugten Konten, Diensten und Windows-Backends;
keine echten Namen, keine Verbindungen, nichts in den Einstellungen des Anwenders.
"""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from .ui.main.search_words import word_links
from dataclasses import replace
from types import SimpleNamespace

DICTIONARIES_READY_S = 120  # the first word indexes on a new computer, as in ``testlauf_rechtschreibung``


class _Controller:
    """Speicher-Controller mit Aufgaben im nächsten Ereignisdurchlauf (wie der echte)."""

    def __init__(self):
        self.next_id = 0
        self.cancelled = set()

    def run(self, kind, operation, receiver=None):
        from threading import Event

        from PySide6.QtCore import QTimer

        self.next_id += 1
        identifier = self.next_id

        def finish():
            if identifier in self.cancelled or receiver is None:
                return
            try:
                value = operation(Event())
            except Exception as error:  # Anzeige wie im echten Controller
                receiver.failed(identifier, kind, str(error), False)
                return
            receiver.completed(identifier, kind, value)

        QTimer.singleShot(0, finish)
        return identifier

    def cancel_task(self, identifier):
        self.cancelled.add(identifier)

    def nas_services(self, config=None):
        return {}


class _Service:
    def __init__(self, shares, password):
        self.shares = shares
        self.access = []
        self._password = password

    def locations(self, event):
        return [{'path': '/' + name} for name in self.shares]

    def folders(self, path, event, offset=0):
        return {'folders': [], 'next_offset': None}

    def folder_access(self, path, event):
        self.access.append(path)
        return {'readable': True, 'writable': True}

    def vault(self):
        return SimpleNamespace(password=lambda: self._password)


def _accounts():
    from .config.accounts import Account
    from .config.settings import Config

    primary = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                     network_servers=('192.0.2.10',)).with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b'), name='Konto B')
    return replace(primary, accounts=(*primary.accounts, peer)), primary.account_id, peer.id


def network_shares_accounts_step():
    """P1/P2: „Anmelden als“ wechselt Baum, Zugriffsprüfung, Kennwort und Adresse des Kontos."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget

    from .drive.windows_shares import Connection
    from .testlauf_nachtrag_l import FakeShares
    from .ui.network_shares_dialog import NetworkSharesDialog

    config, first, second = _accounts()
    services = {first: _Service(('fotos', 'rechnungen'), None), second: _Service(('projekte',), 'kennwort-b')}

    class Owner(QWidget):
        settings_store = None

    owner = Owner()
    owner.config = config
    owner.service = services[first]
    owner.storage = _Controller()
    owner._runtime = SimpleNamespace(service_for_account=lambda identifier: services[identifier])
    # Einstellungsseite mit Bestand und Zuordnungen des ersten Kontos (Liste des Anwenders).
    settings = QWidget(owner)
    settings.config = config
    settings.storage_controller = owner.storage
    settings.inventory_snapshot = SimpleNamespace(shares=({'path': '/fotos'}, {'path': '/rechnungen'}))
    backend = FakeShares((Connection('\\\\nas.example.invalid\\projekte', 'Z:'),))
    dialog = NetworkSharesDialog(settings, backend=backend)

    def top_level():
        return sorted(dialog.tree.topLevelItem(i).text(0) for i in range(dialog.tree.topLevelItemCount()))

    try:
        dialog.finish_contents()
        dialog.owners = {'nas.example.invalid': second}
        wait_ms(50)
        first_tree = top_level()
        dialog.tree.select_path('/fotos')
        wait_ms(500)
        first_address, first_state = dialog.address_value(), (dialog.status.word.text(), dialog.status.detail.text())
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(second))
        wait_ms(50)
        second_tree = top_level()
        dialog.tree.select_path('/projekte')
        wait_ms(500)
        second_address, second_state = dialog.address_value(), (dialog.status.word.text(), dialog.status.detail.text())
        password = dialog.account_password()
        if first_tree != ['fotos', 'rechnungen'] or second_tree != ['projekte']:
            raise AssertionError(f'Ordnerbaum je Konto falsch: {first_tree} / {second_tree}')
        if '/projekte' not in services[second].access:
            raise AssertionError(f'Zugriffsprüfung nicht über das gewählte Konto: {services[second].access}')
        if password != 'kennwort-b':
            raise AssertionError('Verbinden muss das Kennwort des gewählten Kontos verwenden.')
        # Runde nach 0460g (5e): Zustand ohne Pfad, der Name steht gedämpft daneben.
        # Task 43 D3: expected texts in the interface language.
        from .ui.network_share_state import NetworkShareStateTexts
        from .ui.network_shares_dialog import NetworkSharesTexts
        from .ui.result_filter_labels import fill
        state = NetworkSharesTexts.tr("In Windows: %1")
        if first_address != '192.0.2.10' or first_state != (
                fill(state, NetworkSharesTexts.tr("not connected")), fill(NetworkShareStateTexts.tr("“Connect” uses %1"), '192.0.2.10')):
            raise AssertionError(f'Vorauswahl unter dem ersten Konto: {first_address!r}, {first_state!r}')
        if second_address != 'nas.example.invalid' or second_state != (
                fill(state, fill(NetworkShareStateTexts.tr("connected through %1"), 'Z:')), fill(NetworkShareStateTexts.tr("to %1 as %2"), 'nas.example.invalid', 'Konto B')):
            raise AssertionError(f'Vorauswahl unter Konto B: {second_address!r}, {second_state!r}')
        index = dialog.address.findData('nas.example.invalid')
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(first))
        wait_ms(500)
        if dialog.address.model().item(dialog.address.findData('nas.example.invalid')).isEnabled() or index < 0:
            raise AssertionError('Der Name eines anderen Kontos muss gesperrt sein.')
        return {'baum_konto_a': first_tree, 'baum_konto_b': second_tree, 'adresse_a': first_address,
                'adresse_b': second_address, 'in_windows_a': first_state, 'in_windows_b': second_state}
    finally:
        dialog.reject()
        dialog.deleteLater()
        owner.deleteLater()


def connect_without_password_step():
    """P3: ohne Kennwort keine Windows-Abfrage, klare Meldung; share_connect mit password/interactive."""
    from . import diagnostics
    from .drive.windows_shares import MissingPassword, WindowsShares, connect_flags

    calls, records = [], []

    class Mpr:
        def __init__(self, code):
            self.code = code

        def WNetAddConnection3W(self, owner, resource, password, username, flags):
            calls.append((password is not None, flags))
            return self.code

    shares = WindowsShares.__new__(WindowsShares)
    shares.invalidate_sessions = lambda: None
    shares.remembered_connections = lambda: ()
    listen = records.append
    diagnostics.add_listener(listen)
    try:
        shares._mpr = lambda: Mpr(1326)
        try:
            shares.connect('\\\\nas.example.invalid\\home', 'Y:', username='synthetic-b', password=None)
        except MissingPassword as error:
            message = str(error)
        else:
            raise AssertionError('Ohne Kennwort muss eine klare Meldung folgen.')
        without = list(calls)
        calls.clear()
        shares._mpr = lambda: Mpr(1326)
        try:
            shares.connect('\\\\nas.example.invalid\\home', 'Y:', username='synthetic-b', password='example-synthetisch')
        except MissingPassword:
            raise AssertionError('Mit Kennwort gilt die bisherige Windows-Fehlermeldung.') from None
        except Exception:
            pass
        with_password = list(calls)
    finally:
        diagnostics.remove_listener(listen)
    if without != [(False, connect_flags('Y:', False))] or without[0][1] & 8:
        raise AssertionError(f'Ohne Kennwort darf Windows nicht fragen: {without}')
    if not with_password or not with_password[0][1] & 8:
        raise AssertionError(f'Mit Kennwort bleibt die Windows-Abfrage erlaubt: {with_password}')
    events = [record for record in records if record.get('event') == 'share_connect']
    if not events or any('password' not in record or 'interactive' not in record for record in events):
        raise AssertionError(f'share_connect ohne Feld password/interactive: {events}')
    from .drive.windows_shares import WindowsShareTexts
    from .ui.result_filter_labels import fill
    expected = fill(WindowsShareTexts.tr("The app has no saved password for “%1”, so Windows does not ask. Choose “Remember password” when signing in or connect the share once in Windows with this user."), 'synthetic-b')
    if message != expected:
        raise AssertionError(f'Meldung unklar: {message}')
    return {'ohne_kennwort': message, 'versuche_ohne_kennwort': len(without), 'ereignisse': len(events)}


TERMS_FIELDS = ('own_words', 'entries', 'choices')


def terms_snapshot(window):
    """Teil P4: Schlüssel des Begriffsspeichers des Anwenders (eigene Wörter, Bearbeitungen, Merk-Auswahlen)."""
    store = getattr(getattr(window, '_runtime', None), 'related', None)
    if store is None:
        return None
    return {field: set(getattr(store, field, {}) or {}) for field in TERMS_FIELDS}


def terms_unchanged_step(runner):
    """P4: Testlauf-Schritte hinterlassen keine eigenen Wörter, Ausnahmen oder Merk-Auswahlen.

    Was seit Beginn des Testlaufs hinzugekommen ist, wird entfernt (nur Hinzugefügtes;
    nichts, was vorher da war). Bericht nur mit Anzahlen, ohne Wörter.
    """
    store = getattr(getattr(runner.window, '_runtime', None), 'related', None)
    baseline = getattr(runner, 'terms_baseline', None)
    if store is None or baseline is None:
        return {'begriffsspeicher': False}
    added = {field: sorted(set(getattr(store, field, {}) or {}) - baseline[field]) for field in TERMS_FIELDS}
    counts = {field: len(keys) for field, keys in added.items()}
    if any(added.values()):
        for field, keys in added.items():
            values = getattr(store, field)
            for key in keys:
                values.pop(key, None)
        store.save()
        raise AssertionError(f'Der Testlauf hat Einträge im Begriffsspeicher hinterlassen (entfernt): {counts}')
    return {'begriffsspeicher': True, 'hinzugefuegt': counts}


def typing_list_correction_step(runner):
    """P4: „Meinten Sie“ aus der Tippliste mit Enter; Zeile und Menü behalten getipptes Wort und Korrektur."""
    from time import monotonic

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .search.models import SearchPage
    from .search.service import SearchResults
    from .testlauf_runde_0460g import StagedSearch, _stage_search, _unstage_search
    from .testlauf_vocabulary import fixture
    from .ui.kit import ChoiceLink
    from .ui.latency import testlauf_work

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    bar = window.search_bar
    saved = (runtime.dictionary, runtime.config, runtime.service, bar.expand_check.isChecked(), window.search_input.text())
    requests = []

    class EmptySearch(StagedSearch):
        # Runde A, Punkt 4: Sitzung, Konfiguration und ``resolver`` vom echten Dienst wie ``StagedSearch``;
        # sonst warf ``StorageRefresh.refresh`` (Windows, alle 2 s) beim Zugriff auf ``service.resolver``.
        def search(self, keyword, mode, offset, event, **options):
            if not options.get('probe_only'):  # Teil S-c: Proben zählen nicht als Suche des Schritts
                requests.append(keyword)
            return SearchResults(SearchPage((), 0, offset, 20), (), keyword, mode)

    def wait(predicate, message, seconds=5):
        deadline = monotonic() + seconds
        while not predicate():
            if monotonic() >= deadline:
                raise AssertionError(message())
            wait_ms(10)

    def links():
        return word_links(bar)

    if saved[0] is not None and saved[0].background:
        wait(lambda: saved[0].sources_ready, lambda: 'Wörterbücher laden noch.', DICTIONARIES_READY_S)
    with testlauf_work():
        runtime.dictionary = fixture(runner.directory / 'synthetische-tippliste')
    try:
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        # Runde K: ohne Fotosuche und Konten (wie ``_stage_search``); sonst ruft die Photos-Aufgabe
        # ``photos_search`` des Platzhalters auf (AttributeError ``photos_account_error``).
        _stage_search(runtime, EmptySearch(runtime.service))
        # Teil S-b (Entwurf 0452e A): das Wort mit dem Cursor bleibt beim Tippen wie getippt (wellig);
        # Enter ersetzt die eindeutige Korrektur im Feld und sucht das Getippte mit.
        flow.related.word_results().clear()
        window.search_input.clear()
        window.search_input.setFocus()
        QTest.keyClicks(window.search_input, 'Rechung')
        wait(lambda: flow.related.word_result('Rechung') is not None,
             lambda: f'Prüfung von „Rechung“ fehlt: {[(l.text_value(), l.kind) for l in links()]}')
        if window.search_input.text() != 'Rechung':
            raise AssertionError(f'Das Wort mit dem Cursor wird nie ersetzt: {window.search_input.text()!r}')
        if window.completer.popup().isVisible():
            raise AssertionError('Beim Tippen darf keine Liste aufgehen.')
        QTest.keyClick(window.search_input, Qt.Key.Key_Return)
        wait(lambda: requests and not flow.search_running(),
             lambda: f'Suche fehlt: {requests}, {window.search_input.text()!r}')
        link = next(link for link in links() if link.property('wordMenu'))
        link.menu_requested.emit()
        menu = link.menu
        from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections
        texts = menu_sections(menu)
        checks = {action.data(): action.isChecked() for action in menu.actions() if action.isCheckable()}
        if window.search_input.text() != 'Rechnung' or requests[-1] != '(Rechnung OR Rechung)':
            raise AssertionError(f'Enter ersetzt im Feld und sucht das Getippte mit: {requests}, '
                                 f'{window.search_input.text()!r}')
        if menu_section_ids(menu)[:1] != ["word_search"] or not any(a.data() == "did_you_mean" for a in menu.actions()):
            raise AssertionError(f'Das Menü muss getipptes Wort und „Gemeint“ zeigen: {texts}')
        if checks.get('meant:Rechnung') is not True or checks.get('term:Rechung') is not True:
            raise AssertionError(f'„Rechnung“ gemeint und „Rechung“ mitgesucht: {checks}')
        notes = [action.text() for action in menu.actions()]
        if not menu._meant['auto']:
            raise AssertionError(f'Hinweis „von selbst gewählt“ fehlt: {notes}')
        return {'gesucht': requests[-1], 'menue': [text for text in texts if text], 'haken': checks}
    finally:
        flow.related.clear_spelling()
        runtime.dictionary, runtime.config = saved[:2]
        _unstage_search(runtime, saved[2])
        bar.expand_check.setChecked(saved[3])
        window.search_input.setText(saved[4])


def search_words_limits_step():
    """P5/P6, seit S-b (Abnahme 10): nur die erste Bedeutung, höchstens 4 Wörterbuchbegriffe und 2
    Übersetzungen; „Weitere Begriffe und Bedeutungen …“ öffnet das Fenster (kein Aufklappen im Menü)."""
    from PySide6.QtWidgets import QApplication

    from .search.expansion import SearchVariant, SuggestionMeaning
    from .search.nas_query import NasQuery
    from .testlauf_nachtrag_l import search_words_flow
    from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections

    flow, bar, panel, events = search_words_flow()
    try:
        query = 'Rechnung'
        bar.expand_check.setChecked(True)
        bar.search_input.setText(query)
        planned = NasQuery(text=query, expand=True)
        groups = (('Beleg', 'Quittung', 'Abrechnung'), ('Faktura', 'Liquidation'), ('Formel', 'Gleichung'),
                  ('Kalkulation', 'Berechnung'))
        meanings, index = [], 1
        for position, terms in enumerate(groups):
            meaning = SuggestionMeaning(query, 'synonym', position)
            meanings += [(term, meaning) for term in terms]
        for position, term in enumerate(('invoice', 'bill', 'facture')):
            meanings.append((term, SuggestionMeaning(query, 'translation', 10 + position, language='en')))
        variants = [SearchVariant(planned, (query,))]
        for index, (term, meaning) in enumerate(meanings, start=1):
            variants.append(SearchVariant(planned, (term,), index, source_word=query, related_word=term, meaning=meaning))
        flow.word_variants = (query, tuple(variants))
        flow.show_spelling()
        link = word_links(bar)[0]
        # Auftrag 44 O3: Menügruppen aus ``term_groups``; das Wörterbuch nur für den Aufbau des Menüs.
        from .testlauf_nachtrag_l import StandInDictionary
        flow.runtime.dictionary = StandInDictionary({query: [list(terms) for terms in groups]},
                                                    {query: [('en', ['invoice', 'bill', 'facture'])]})
        try:
            link.menu_requested.emit()
        finally:
            flow.runtime.dictionary = None  # Menü entsteht beim Öffnen (0460e, Punkt 5)
        menu = link.menu
        menu.popup(bar.mapToGlobal(bar.rect().bottomLeft()))
        QApplication.processEvents()
        visible = [key[5:] for key in menu.state() if key.startswith('term:') and key[5:] != query]
        captions = menu_captions(menu)
        synonyms = [term for term in visible if term not in ('invoice', 'bill', 'facture')]
        translations = [term for term in visible if term in ('invoice', 'bill', 'facture')]
        if len(synonyms) > 4 or len(translations) > 2 or not set(synonyms) <= set(groups[0]):
            raise AssertionError(f'Nur die erste Bedeutung, höchstens 4 Wörterbuchbegriffe und 2 Übersetzungen: {visible}')
        if any(caption in captions for caption in ('Faktura, Liquidation', 'Formel, Gleichung', 'Kalkulation, Berechnung')):
            raise AssertionError(f'Weitere Bedeutungen gehören ins Fenster: {captions}')
        more = next((action for action in menu.actions() if action.data() == 'more_terms'), None)
        if more is None or more.isCheckable() or more.menu() is not None:
            raise AssertionError('„Weitere Begriffe und Bedeutungen …“ fehlt oder ist kein einfacher Eintrag.')
        sections = menu_sections(menu)
        everything = visible
        if menu_section_ids(menu) != ['word_search', 'word_related']:
            raise AssertionError(f'Abschnitte nach Entwurf suchwoerter-0452e: {sections}')
        menu.close()
        return {'gezeigt': visible, 'unterueberschriften': captions, 'nach_weitere': len(everything),
                'abschnitte': sections}
    finally:
        flow.preview_timer.stop()
        panel.deleteLater()
        bar.deleteLater()


def map_filters_step(runner):
    """P8: Tag ohne Ort und Kartengruppe – Karte bleibt sichtbar, zeigt nur Fotos der übrigen Trefferfilter."""
    from PySide6.QtWidgets import QApplication

    from .search.models import SearchHit
    from .search.result_filters import ResultFilters

    window = runner.window
    model, panel, proxy = window.model, window.filters, window.proxy
    initial = window.tiles.mode
    saved_rows, saved_filters, predicate = model.rows[:], panel.values(), proxy.nas_predicate
    unlocated = [replace(SearchHit(f'Jahr2011_{index:02}.jpg', f'/photo/Synthetisch/Jahr2011_{index:02}.jpg', '', False, 'jpg',
                                   source='photos'), from_photos=True, photo_tags=('2011',)) for index in range(37)]
    located = [replace(SearchHit(f'Ort_{index}.jpg', f'/photo/Synthetisch/Ort_{index}.jpg', '', False, 'jpg',
                                 source='photos', photo_coordinates=(50 + index / 10, 10.0)), from_photos=True)
               for index in range(5)]

    def apply(filters):
        panel.restore(filters)
        window.commit_filters()
        QApplication.processEvents()

    window.set_result_view('map', save=False)
    view = window.tiles.photo_map
    position = view.position
    try:
        view.set_position('right', save=False)
        view.couple(False)
        proxy.set_nas_predicate(None)
        model.clear()
        model.append_rows((hit, None) for hit in (*unlocated, *located))
        apply(ResultFilters())
        view.update_points()
        everything = len(view.points)
        apply(ResultFilters(photo_tag='2011'))
        view.update_points()
        tagged = dict(points=len(view.points), without=view.without_location, empty=view.web_state_values()['empty'])
        group = tuple(view.token(hit) for hit in located[:2])
        apply(replace(ResultFilters(photo_tag='2011'), map_group=group))
        view.update_points()
        page = window.connection_notice.body_stack.currentWidget()
        from .ui.result_filter_chips import chip_keys
        chips = chip_keys(panel)
        visible = proxy.visible_hits
        if everything != 5:
            raise AssertionError(f'Ohne Trefferfilter zeigt die Karte alle verorteten Fotos: {everything}')
        if tagged != {'points': 0, 'without': 37, 'empty': True}:
            raise AssertionError(f'Tag ohne Ort: keine Punkte, 37 ohne Ort, Hinweis auf der Karte erwartet: {tagged}')
        if visible != 0 or page is not window.tiles.stack or window.tiles.stack.currentWidget() is not view:
            raise AssertionError('Bei null Treffern muss die Kartenansicht sichtbar bleiben.')
        if view.empty_list.isHidden() and view.result_list().isVisible():
            raise AssertionError('Die Liste neben der Karte braucht bei null Treffern einen Hinweis.')
        if not any(key == 'map_group' for key, _member in chips):
            raise AssertionError(f'Kartengruppe als Chip erwartet: {chips}')
        if len(view.points) != 0 or view.without_location != 37:
            raise AssertionError('Die Karte ignoriert ihren eigenen Filter (Gruppe) und folgt dem Tag.')
        return {'alle_punkte': everything, 'tag_ohne_ort': tagged, 'karte_sichtbar': True, 'chips': chips}
    finally:
        model.clear()
        model.append_rows(saved_rows)
        proxy.set_nas_predicate(predicate)
        apply(saved_filters)
        view.set_position(position, save=False)
        window.set_result_view(initial, save=False)


def search_button_width_step():
    """P7: „Suche aktualisieren“ passt mit Symbol und Abstand in den Knopf (breit und schmal)."""
    from PySide6.QtWidgets import QApplication

    from .config.settings import Config
    from .ui.search_bar import SearchBar

    results = {}
    for width in (1280, 640):
        bar = SearchBar(Config(), window_width=width)
        bar.resize(width, bar.sizeHint().height())
        bar.show()
        QApplication.processEvents()
        try:
            for dirty, searching in ((False, False), (True, False), (False, True)):
                bar.set_searching(searching)
                bar.set_dirty(dirty)
                QApplication.processEvents()
                button = bar.search_button
                needed = SearchBar.button_width(button, button.text())
                results[f'{width}:{button.text()}'] = (button.width(), needed)
                if button.width() < needed:
                    raise AssertionError(f'„{button.text()}“ abgeschnitten: {button.width()} < {needed} px')
        finally:
            bar.close()
            bar.deleteLater()
    return {'breiten': results}
