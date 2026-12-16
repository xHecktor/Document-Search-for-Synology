"""Testlauf-Schritte zu Auftrag 42, Teil L (ohne Karte), mit erzeugten Daten."""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
from .ui.main.search_words import word_links
from threading import Event
from time import monotonic


def wait_events(condition, seconds=3.0):
    from PySide6.QtWidgets import QApplication

    deadline = monotonic() + seconds
    while not condition():
        if monotonic() >= deadline:
            return False
        QApplication.processEvents()
    return True


def spelling_start_step():
    """L3: Eine Prüfung während des Wörterbuchladens wird danach nachgeholt."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace

    from .config.settings import Config
    from .search.nas_query import NasQuery
    from .search.related_terms import TermsStore
    from .ui.kit import ChoiceLink
    from .ui.main.related_flow import RelatedControls, RelatedFlow
    from .ui.main.state import SearchProgress
    from .ui.related_terms_panel import RelatedTermsPanel
    from .ui.search_bar import SearchBar

    query = 'qy zor reifn rechung'
    with TemporaryDirectory() as folder:
        store = TermsStore(Path(folder) / 'begriffe.json')
        bar = SearchBar(Config(), window_width=1024)
        bar.layout().addWidget(bar.spelling_notice)
        panel = RelatedTermsPanel(bar)  # Teil M3: mit Elternteil, kein fremdes Fenster
        state = SimpleNamespace(active=SimpleNamespace(query=NasQuery(text=query)))
        controls = RelatedControls(panel, bar, bar.few_notice, None, None, state, bar.search_input, bar.spelling_notice)
        # Teil S: Prüfung nur mit Hunspell und fertiger Vorschlagssuche (kleines synthetisches Deutsch).
        from .search.mythes import SpellingDictionary
        from .testlauf_vocabulary import fixture_engines

        root = Path(folder) / 'woerterbuch'
        root.mkdir()
        (root / 'de_DE.dic').write_text('2\nReifen\nRechnung\n', encoding='utf-8')
        (root / 'de_DE.aff').write_text('SET UTF-8\n', encoding='utf-8')
        spelling = (SpellingDictionary('de-de', root / 'de_DE.dic', root / 'de_DE.aff'),)
        dictionary = SimpleNamespace(background=True, sources_ready=False, spelling=spelling, lookup={},
                                     spelling_engines=fixture_engines(root, spelling), disabled_thesauri=(),
                                     spelling_region='de-de')
        runtime = SimpleNamespace(related=store, dictionary=dictionary, config=Config(spelling_enabled=True))
        flow = RelatedFlow(runtime, SimpleNamespace(closing=False), controls, SearchProgress())
        flow.preview_timer.timeout.disconnect()
        try:
            bar.search_input.setText(query)
            flow.start_spelling(state.active.query)
            if flow.spelling_task is not None or flow.spelling_pending is None:
                raise AssertionError('Während des Ladens muss die Prüfung zurückgestellt werden.')
            started = monotonic()
            dictionary.sources_ready = True
            flow.resume_spelling()
            if flow.spelling_task is None:
                raise AssertionError('Nach dem Laden der Wörterbücher wurde die Prüfung nicht nachgeholt.')
            # Teil R7: Ergebnisse kommen je Wort; erst vergleichen, wenn alle Wörter geprüft sind.
            if not wait_events(lambda: flow.spelling_result is not None and flow.spelling_task.finished_event.is_set()):
                raise AssertionError('Die Zeile „Meintest du“ erscheint nach dem Laden nicht.')
            # Teil S-b (Enter-Regel): nach dem Suchstart kommen die Ergebnisse spät; sie werden nur
            # angeboten (wellig), nicht ersetzt.
            words = [link.text_value() for link in word_links(bar) if link.kind == 'typo']
            if [word.casefold() for word in words] != ['reifn', 'rechung'] or bar.search_input.text() != query:
                raise AssertionError(f'Die Zeile „Gesucht wird:“ zeigt {words} statt zweier Angebote '
                                     f'(Feld {bar.search_input.text()!r}).')
            # Geänderte Eingabe: eine alte, zurückgestellte Anfrage verfällt.
            dictionary.sources_ready = False
            flow.start_spelling(NasQuery(text='rechung alt'))
            bar.search_input.setText('etwas anderes')
            dictionary.sources_ready = True
            flow.resume_spelling()
            # Teil R7: ``spelling_task`` bündelt die Prüfungen je Wort; „nachgeholt“ hieße, es läuft eine.
            stale = flow.spelling_task is not None and not flow.spelling_task.finished_event.is_set()
            if stale:
                raise AssertionError('Eine veraltete Anfrage darf nicht nachgeholt werden.')
            return {'zurueckgestellt': True, 'nachgeholt_ms': round((monotonic() - started) * 1000, 1),
                    'markierungen': words, 'veraltet_verworfen': True}
        finally:
            if flow.spelling_task is not None:
                flow.spelling_task.cancelled.set()
                # Runde A (6): Im Gesamtlauf ist der Pool belegt (Wortlisten, frühere Schritte); erst
                # nach dem Ende der Prüfung die Dateien schließen, sonst bleibt ``symspell-de.sqlite3``
                # offen und Windows kann den Ordner nicht löschen (``WinError 32``).
                wait_events(flow.spelling_task.finished_event.is_set, 10.0)
            from .search.wordlists import release_engines

            release_engines(root)
            panel.deleteLater()
            bar.deleteLater()


def photo_sidebar_step():
    """L1/L2: Seitenleiste „Photos“ nach seitenleiste-photos-0450 und 0450b (Fall B)."""
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from PySide6.QtCore import QPoint, QSettings, Qt
    from PySide6.QtWidgets import QApplication

    from .photos.metadata import PLACE_SEPARATOR
    from .search.facets import counts
    from .search.models import SearchHit
    from .search.result_filters import ResultFilters
    from .ui.kit import ScrollPane, Section, TextField
    from .ui.photo_filters import CAPTURE, group_labels, group_row
    from .ui.result_filter_panel import ResultFilterPanel

    people = ('Erika Beispiel', 'Mara Muster', 'Marek Beispiel', 'Tom Probe', 'Lena Probe', 'Paul Beispiel',
              'Eva Muster', 'Jonas Probe', 'Nina Beispiel', 'Ole Muster', 'Ida Probe', 'Ben Beispiel')
    place = PLACE_SEPARATOR.join(('Beispielland', 'Beispielregion', 'Beispielstadt'))
    hits = [SearchHit(f'Foto {index}.jpg', f'/photo/Foto {index}.jpg', '', False, 'jpg', from_photos=True,
                      photo_people=(person,), photo_tags=('Urlaub',) if index % 2 else ('Probe',),
                      photo_places=(place,), photo_camera=('Beispielkamera',))
            for index, person in enumerate(people)]
    with TemporaryDirectory() as directory:
        settings = QSettings(str(Path(directory) / 'layout.ini'), QSettings.Format.IniFormat)
        panel = ResultFilterPanel(None, layout_settings=settings)
        area = ScrollPane()
        area.setWidgetResizable(True)
        area.setWidget(panel)
        area.resize(360, 900)
        area.show()
        result = {}
        try:
            rows = tuple((hit, None) for hit in hits)
            panel.set_facets(counts(rows, panel.current))
            panel.present_empty(len(hits), searched=True)
            panel.set_photos_present(True, len(hits))
            section = panel.photos_section
            section.set_expanded(True)
            QApplication.processEvents()
            if section.grouped or section.sub or not section.flat:
                raise AssertionError('„Photos“ muss ein gewöhnlicher Abschnitt wie „Dateitypen“ sein.')
            if any(isinstance(child, Section) and child.title_label.text() for child in section.body.findChildren(Section)):
                raise AssertionError('Innerhalb von Photos darf es keine Unterabschnitts-Köpfe geben.')
            if section.body.findChildren(Section) or panel.photo_groups.parentWidget() is not panel.photos_only.parentWidget():
                raise AssertionError('Zwischen „Nur Treffer aus Synology Photos“ und „Orte“ darf kein Abschnittsrahmen liegen.')
            if any(isinstance(field, TextField) and field.isVisibleTo(panel) for field in section.body.findChildren(TextField)):
                raise AssertionError('Vor dem Aufklappen einer Gruppe darf kein Suchfeld sichtbar sein.')
            groups = panel.photo_groups
            shown_groups = [key for key in groups.entries if not groups.entries[key].isHidden()]
            captions = [group_row(groups, key).checkbox.text() for key in shown_groups]
            # Schlüssel statt deutscher Beschriftungen; die Beschriftung muss zur Gruppe gehören.
            labels = group_labels()
            if shown_groups != ['photo_places', 'photo_people', 'photo_tags', CAPTURE] \
                    or captions != [labels[key] for key in shown_groups]:
                raise AssertionError(f'Gruppenzeilen falsch: {shown_groups} {captions}')
            person_row, person_choices = panel.photo_facets['photo_people']
            if person_row.count.text() != str(len(people)):
                raise AssertionError('Die Gruppe „Personen“ muss die Anzahl der Einträge zeigen.')
            person_row.set_expanded(True)
            if not settings.value('result_filters/photos/photo_people/expanded', False, type=bool):
                raise AssertionError('Der Aufklappzustand der Gruppe wird nicht gespeichert.')
            QApplication.processEvents()
            search = person_choices.search
            if search.isHidden() or not search.placeholderText():
                raise AssertionError('Ab mehr als acht Einträgen fehlt das Suchfeld der Gruppe.')
            search.setText('mar')
            QApplication.processEvents()
            entry = person_choices.checkboxes['Mara Muster']
            indent = entry.mapTo(panel, QPoint()).x() - person_row.checkbox.mapTo(panel, QPoint()).x()
            arrows = {group_row(groups, key).arrow.mapTo(panel, QPoint()).x() for key in groups.entries
                      if not groups.entries[key].isHidden()}
            if indent < 16 or len(arrows) != 1:
                raise AssertionError(f'Einträge müssen eine Stufe eingerückt, Pfeile bündig rechts stehen ({indent}, {sorted(arrows)}).')
            visible = [key for key, row in person_choices.entries.items() if not row.isHidden()]
            if sorted(visible) != ['Mara Muster', 'Marek Beispiel'] or not person_choices.more.isHidden():
                raise AssertionError(f'Das Suchfeld kürzt die Liste nicht auf zwei Einträge: {visible}')
            if not all(group_row(groups, key).checkbox.emphasis for key in groups.entries) or entry.emphasis:
                raise AssertionError('Gruppenzeilen halbfett, Einträge normal (CheckRow group=True).')
            matches = {key: person_choices.rows[key].checkbox.match for key in visible}
            if matches != {'Mara Muster': 'mar', 'Marek Beispiel': 'mar'}:
                raise AssertionError(f'Suchtreffer in den sichtbaren Einträgen nicht hervorgehoben: {matches}')
            place_row, places = panel.photo_facets['photo_places']
            if place_row.checkbox.emphasis is not True:
                raise AssertionError('„Orte“ muss eine halbfette Gruppenzeile sein.')
            from .ui.photo_places import PhotoPlaceChoices
            tree = PhotoPlaceChoices()
            try:
                cities = {PLACE_SEPARATOR.join(('Beispielland', f'Region {index}', f'Ort {index}')): 1 for index in range(10)}
                tree.sync(cities, ())
                tree.search.setText('ort 3')
                shown = {key: row.checkbox.match for key, row in tree.rows.items() if not row.isHidden()}
                target = PLACE_SEPARATOR.join(('Beispielland', 'Region 3', 'Ort 3'))
                if tree.search.isHidden() or target not in shown or shown[target] != 'ort 3' or len(shown) != 1:
                    raise AssertionError(f'Orte-Suche zeigt nicht den Pfad mit hervorgehobenem Treffer: {shown}')
            finally:
                tree.deleteLater()
            result.update(gruppen_halbfett=True, treffer_hervorgehoben=sorted(matches), orte_treffer=target)
            if panel.values().photo_people:
                raise AssertionError('Das Suchfeld darf nicht selbst filtern.')
            entry.click()
            if panel.values().photo_people != ('Mara Muster',):
                raise AssertionError('Der Haken in der gekürzten Liste setzt den Filter nicht.')
            if person_row.checkbox.checkState() != Qt.CheckState.PartiallyChecked:
                raise AssertionError('Das Kästchen der Gruppe muss den Teilzustand zeigen.')
            person_row.checkbox.click()
            if set(panel.values().photo_people) != set(people):
                raise AssertionError('Das Kästchen der Gruppe muss alle Personen wählen.')
            person_row.checkbox.click()
            search.clear()
            if any(row.checkbox.match for row in person_choices.rows.values()):
                raise AssertionError('Ohne Suchwort darf kein Eintrag hervorgehoben sein.')
            shown = sum(not row.isHidden() for row in person_choices.entries.values())
            if shown != 6 or person_choices.hidden_count != 6 or person_choices.more.isChecked():
                raise AssertionError(f'Ohne Suchwort gelten wieder sechs Einträge und „6 weitere“ ({shown}, {person_choices.more.text()}).')
            result.update(kein_trennstrich=True, gruppen=shown_groups, einrueckung_px=indent, suchfeld='Personen durchsuchen',
                          gekuerzt_auf=len(visible), haken_setzt_filter=True)
            # Gespeicherte Suchwörter: Treffer werden zu Kästchen, sonst bleibt der Chip.
            panel.restore(ResultFilters(photo_tag='urlaub', photo_person='Niemand Bekannt'))
            values = panel.values()
            if values.photo_tags != ('Urlaub',) or values.photo_tag or values.photo_person != 'Niemand Bekannt':
                raise AssertionError('Gespeicherte Photos-Suchwörter werden nicht in Kästchen übersetzt.')
            from .ui.result_filter_chips import chip_keys
            if ('photo_person', 'Niemand Bekannt') not in chip_keys(panel):
                raise AssertionError('Ein Suchwort ohne Eintrag muss als Chip erhalten bleiben.')
            panel.restore(ResultFilters(photo_place='Beispielstadt'))
            if panel.values().photo_places != (place,):
                raise AssertionError('Ein gespeicherter Ort muss den passenden Baumeintrag wählen.')
            panel.restore(ResultFilters())
            if not ResultFilters(text='urlaub').matches(hits[1], None) or ResultFilters(text='urlaub').matches(hits[0], None):
                raise AssertionError('„In geladenen Ergebnissen suchen“ muss Photos-Tags durchsuchen.')
            if not ResultFilters(text='beispielstadt marek').matches(hits[2], None):
                raise AssertionError('„In geladenen Ergebnissen suchen“ muss Orte und Personen durchsuchen.')
            result.update(gespeichert_uebersetzt=True, chip_ohne_eintrag=True, textsuche_photos=True)
            return result
        finally:
            area.close()
            area.deleteLater()


class FakeShares:
    """Erzeugtes Windows-Backend: zeichnet Verbinden und Trennen nur auf."""

    def __init__(self, connections=(), resolved=None, occupied=None):
        self.rows = tuple(connections)
        self.resolved = dict(resolved or {})
        self.calls = []
        self.occupied = occupied or {}

    def resolve(self, path):
        return self.resolved.get(path[:2].upper(), '') + path[2:] if path[1:2] == ':' else path

    def native_connections(self, server='', cancelled=None):
        return self.rows

    def connections(self, server='', cancelled=None):
        return self.rows

    def occupied_letters(self, rows=()):
        return dict(self.occupied)

    def free_letters(self):
        return tuple(letter for letter in ('Y:', 'X:', 'W:') if letter not in self.occupied)

    def disconnect(self, connection, *, force=False):
        self.calls.append(('disconnect', connection.local or connection.remote))

    def connect(self, remote, local='', *, owner=0, username='', password=None, interactive=None):
        self.calls.append(('connect', remote, local, username, password is not None))
        failure = getattr(self, 'failure', None)
        if failure is not None and failure(remote):
            from .drive.windows_shares import WindowsShareError
            raise WindowsShareError(1219)


def mapping_disconnect_step():
    """L8: „Zuordnung entfernen“ trennt den Laufwerksbuchstaben, nicht nur den UNC-Pfad."""
    from .drive.windows_shares import Connection, mapping_connection

    backend = FakeShares((Connection('\\\\nas.example.invalid\\home', 'Y:'),),
                         resolved={'X:': '\\\\nas.example.invalid\\home'})
    connection = mapping_connection(backend, 'X:\\Ordner')
    backend.disconnect(connection)
    if backend.calls != [('disconnect', 'X:')]:
        raise AssertionError(f'Erwartet disconnect(X:), erhalten {backend.calls}.')
    backend.calls.clear()
    backend.disconnect(mapping_connection(backend, '\\\\nas.example.invalid\\home\\Unterordner'))
    if backend.calls != [('disconnect', 'Y:')]:
        raise AssertionError('Ein UNC-Speicherort muss das verbundene Laufwerk derselben Freigabe trennen.')
    return {'getrennt': 'X:', 'unc_getrennt': 'Y:'}


def share_account_step():
    """L6/L7: Netzwerkfreigabe mit dem Benutzer des Kontos, Ausweichname bei Fehler 1219,
    fremde Verbindung als „verbunden als <Benutzer>“. Erzeugtes Backend, keine Windows-Änderung."""
    from types import SimpleNamespace

    from .drive.windows_shares import Connection, WindowsShareTexts, connect_as_account, server_of, text_of
    from .errors import ConfigurationError
    from .ui.nas_folder_tree import NasFolderTree, NasFolderTreeTexts
    from .ui.result_filter_labels import fill

    remote = '\\\\nas.example.invalid\\home\\Fotos'
    backend = FakeShares()
    backend.failure = lambda path: server_of(path) == 'nas.example.invalid'
    used, note = connect_as_account(backend, remote, 'X:', username='konto-b', password='example-geheim',
                                    alternatives=('192.0.2.10',), bound={'nas.example.invalid': 'konto-a'})
    # Task 43 D3: the note is translated when it is shown.
    note = text_of(note)
    if used != '\\\\192.0.2.10\\home\\Fotos' or not note or 'konto-a' not in note:
        raise AssertionError(f'Ausweichname nicht verwendet: {used} / {note}')
    if any(call[0] == 'connect' and (call[3] != 'konto-b' or not call[4]) for call in backend.calls):
        raise AssertionError('Die Verbindung muss mit Benutzer und Kennwort des Kontos erfolgen.')
    try:
        connect_as_account(backend, remote, '', username='konto-b', password=None, alternatives=(),
                           bound={'nas.example.invalid': 'konto-a'})
    except ConfigurationError as error:
        message = str(error)
    else:
        raise AssertionError('Ohne freien Namen muss eine Meldung erscheinen.')
    expected = fill(WindowsShareTexts.tr("Windows allows only one sign-in per server name; “%1” is already connected as %2."),
                    'nas.example.invalid', 'konto-a')
    if message != expected:
        raise AssertionError(f'Meldung weicht ab: {message}')
    tree = NasFolderTree(SimpleNamespace(), None, '/home')
    try:
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),),
                                 foreign={'nas.example.invalid': 'konto-a'})
        state = tree.find_path('/home').text(1)
        # Teil R1: eine Verbindung eines anderen Kontos erscheint gar nicht (vorher „X:“ ohne Benutzer).
        if state != '–' or 'konto-a' in state:
            raise AssertionError(f'Der Ordnerbaum zeigt keine Verbindung eines anderen Kontos: „{state}“.')
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),), foreign={})
        own = tree.find_path('/home').text(1)
        tree.add_path('/home/Fotos')
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),))
        child = tree.find_path('/home/Fotos').text(1)
        tree.add_path('/music')
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),))
        if own != 'X:' or child != fill(NasFolderTreeTexts.tr("through %1"), 'X:') or tree.find_path('/music').text(1) != '–':
            raise AssertionError(f'Ordnerbaum: {own}, {child}, {tree.find_path("/music").text(1)}')
    finally:
        tree.deleteLater()
    return {'ausweichname': '192.0.2.10', 'hinweis': note, 'meldung_ohne_namen': message,
            'fremd': state, 'eigen': own}


def suggestion_rows_step(window):
    """L4, seit Teil R7 (Entwurf 0452c, G): Die Liste früherer Suchen kommt nur auf Wunsch und enthält
    keine Korrekturen („Meinten Sie“ entfällt); Tippen öffnet keine Liste und schließt eine offene."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    query = 'qy zor reifn rechung'
    corrections = ((7, 12, ('Reifen', 'reifen', 'Reif')), (13, 20, ('Rechnung',)))
    field = window.search_input
    saved_text = field.text()
    try:
        field.clear()
        field.setFocus()
        window.query_bar_part.set_spelling_suggestions(query, corrections)
        QTest.keyClicks(field, query)
        wait_ms(400)
        opened_while_typing = window.completer.popup().isVisible()
        window.refresh_suggestions()
        model = window.completer.items
        rows = []
        for row in range(model.rowCount()):
            payload = model.item(row).data(int(Qt.ItemDataRole.UserRole) + 1)
            if isinstance(payload, dict) and 'spelling' in payload:
                rows.append(payload['spelling'][1])
        if opened_while_typing or rows:
            raise AssertionError(f'Beim Tippen keine Liste und keine Korrekturen in der Liste: '
                                 f'offen={opened_while_typing}, Korrekturen={rows}')
        requested = []
        field.history_requested.connect(lambda: requested.append(True))
        QTest.keyClick(field, Qt.Key.Key_Down)
        QTest.keyClick(field, Qt.Key.Key_A)
        closed_by_typing = not window.completer.popup().isVisible()
        if not requested or not closed_by_typing:
            raise AssertionError(f'Pfeil nach unten fordert frühere Suchen an ({bool(requested)}), Tippen schließt '
                                 f'die Liste ({closed_by_typing}).')
        return {'liste_beim_tippen': False, 'korrekturen_in_liste': 0, 'pfeil_nach_unten': True,
                'tippen_schliesst': True}
    finally:
        window.completer.popup().hide()
        window.query_bar_part.set_spelling_suggestions('', ())
        blocked = field.blockSignals(True)
        field.setText(saved_text)
        field.blockSignals(blocked)


def smb_owner_step():
    """M1: Besitzer einer SMB-Anmeldung über den Home-Abgleich, nicht über den Windows-Benutzer."""
    from types import SimpleNamespace
    from threading import Event

    from .drive.account_bindings import Bindings
    from .drive.smb_owner import resolve_owners
    from .ui.account_line import foreign_users

    homes = {'konto-a': [{'path': '/home/Fotos'}, {'path': '/home/Rechnungen'}],
             'konto-b': [{'path': '/home/Projekte'}]}

    class Service:
        def __init__(self, account):
            self.account = account

        def folders(self, path, cancelled, offset=0):
            return {'folders': homes[self.account], 'next_offset': None}

    windows = {'nas.example.invalid': frozenset({'fotos', 'rechnungen'}),
               '192.0.2.10': frozenset({'projekte'}), 'nas-alias.example.invalid': frozenset({'andere'})}
    owners = resolve_owners(windows, {key: Service(key) for key in homes}, Event(),
                            list_windows=lambda server, cancelled: windows.get(server))
    expected = {'nas.example.invalid': 'konto-a', '192.0.2.10': 'konto-b', 'nas-alias.example.invalid': None}
    if owners != expected:
        raise AssertionError(f'Besitzer falsch erkannt: {owners}')
    accounts = SimpleNamespace(
        smb_owners={'https://nas.example.invalid': owners},
        windows_bindings={'https://nas.example.invalid': Bindings(smb_users={'nas.example.invalid': 'MicrosoftAccount\\x'})},
        config=SimpleNamespace(accounts=(SimpleNamespace(id='konto-a', name='Erika'), SimpleNamespace(id='konto-b', name='sds-test'))))
    settings = SimpleNamespace(storage_accounts=accounts)
    own = foreign_users(settings, SimpleNamespace(dsm_url='https://nas.example.invalid', account_id='konto-a', username='example'))
    other = foreign_users(settings, SimpleNamespace(dsm_url='https://nas.example.invalid', account_id='konto-b', username='sds-test'))
    if own != {'192.0.2.10': 'sds-test'} or other != {'nas.example.invalid': 'Erika'}:
        raise AssertionError(f'Fremde Anmeldungen falsch: {own} / {other}')
    return {'besitzer': {'nas.example.invalid': 'konto-a', '192.0.2.10': 'konto-b', 'unbekannt': 1},
            'windows_benutzer_ignoriert': True}


def storage_switch_step():
    """M3: Ungespeicherte Zuordnungen bleiben beim Kontowechsel und nach einem Neuladen erhalten."""
    from dataclasses import replace

    from PySide6.QtWidgets import QApplication

    from .config.accounts import Account
    from .config.settings import Config
    from .drive.paths import PathMapping
    from .ui.dialogs import SettingsDialog
    from .ui.settings_session import reload_values

    primary = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                     local_mappings=(PathMapping('/Docs', 'C:/Synthetic'),)).with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b', local_mappings=()), name='Konto B')
    config = replace(primary, accounts=(*primary.accounts, peer))
    dialog = SettingsDialog(config)
    try:
        dialog.tabs.set_page('storage')
        accounts = dialog.storage_accounts
        accounts.select_account(peer.id)
        dialog.add_mapping('/home', '\\\\nas.example.invalid\\home', 'SMB')
        dialog.update_dirty()
        accounts.select_account(primary.account_id)
        reload_values(dialog, dialog.config)
        accounts.select_account(peer.id)
        QApplication.processEvents()
        rows = [dialog.mappings.item(row, 0).text() for row in range(dialog.mappings.rowCount())]
        if rows != ['/home'] or not dialog.save_button.isEnabled():
            raise AssertionError(f'Die Zuordnung von Konto B ging beim Wechsel verloren: {rows}')
        accounts.select_account(primary.account_id)
        dialog.add_mapping('/music', '\\\\nas.example.invalid\\music', 'SMB')
        dialog.update_dirty()
        footer = dialog.changed_notice.text()
        from .ui.dialogs import DialogTexts
        entry = DialogTexts.tr('%1 (%n assignment(s))', '', 1).replace('%1', 'Konto B')
        prefix = DialogTexts.tr('Unsaved: %1').split('%1')[0]
        if entry not in footer or not footer.startswith(prefix):
            raise AssertionError(f'Die Fußzeile nennt die ungespeicherten Zuordnungen je Konto nicht: {footer}')
        values = dialog.collect_values()
        written = {row.get('account_storage_id'): sorted(item['share_prefix'] for item in row.get('smb_mappings', ()))
                   for row in values['accounts']}
        if written.get(peer.id) != ['/home'] or written.get(primary.account_id) != ['/music']:
            raise AssertionError(f'Speichern schreibt nicht beide Konten: {written}')
        dialog.reject()
        if accounts.drafts:
            raise AssertionError('Abbrechen muss alle Entwürfe verwerfen.')
        return {'nach_wechsel_erhalten': True, 'fusszeile': footer, 'beide_konten_gespeichert': True}
    finally:
        dialog.close()
        dialog.deleteLater()


def storage_page_step():
    """M2: Einstellungen › Speicherorte nach Entwurf 0451d, Fenster 1."""
    from dataclasses import replace

    from PySide6.QtWidgets import QApplication

    from .config.accounts import Account
    from .config.settings import Config
    from .drive.account_bindings import Bindings, DriveTask
    from .drive.paths import PathMapping
    from .drive.windows_shares import Connection
    from .ui.dialogs import SettingsDialog
    from .ui.kit import Banner, EmptyState

    primary = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                     smb_mappings=(PathMapping('/home', '\\\\nas.example.invalid\\home'),)).with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b', smb_mappings=()), name='Konto B')
    config = replace(primary, accounts=(*primary.accounts, peer))
    dialog = SettingsDialog(config)
    try:
        dialog.tabs.set_page('storage')
        accounts = dialog.storage_accounts
        dialog.windows_connections = (Connection('\\\\nas.example.invalid\\home', 'Z:'),)
        accounts.set_smb_owners({'nas.example.invalid': peer.id})
        accounts.set_windows_bindings(Bindings('synthetic-a', {}, drive_tasks=(
            DriveTask('home', '/', r'C:\Users\Beispiel\SynologyDrive', False, 1),),
            known_servers=frozenset({'nas.example.invalid', '192.0.2.20'})))
        table = accounts.access_table
        # Runde nach 0460g (5d, Entwurf 0451e D): Zeile wählen, Knöpfe unter der Liste (keine Knopfspalte).
        rows = [tuple(table.item(row, column).text() for column in range(4)) for row in range(table.rowCount())]
        buttons = [accounts.access_buttons_for(row) for row in range(table.rowCount())]
        # Task 43 D2a: texts in the interface language, buttons as keys.
        from .ui.settings_storage_accounts import StorageAccountsTexts
        expected = [('Synology Drive Client', primary.accounts[0].name, '–',
                     StorageAccountsTexts.tr("Folder: %1").replace('%1', 'C:\\Users\\…\\SynologyDrive')),
                    ('\\\\nas.example.invalid', 'Konto B', 'Z:', StorageAccountsTexts.tr("connected")),
                    ('\\\\192.0.2.20', StorageAccountsTexts.tr("free"), '–', StorageAccountsTexts.tr("home network only"))]
        expected_buttons = [{'connect': False, 'logout': False, 'manage': True},
                            {'connect': False, 'logout': True, 'manage': True},
                            {'connect_for': True, 'logout': False, 'manage': True}]
        if rows != expected or buttons != expected_buttons or table.columnCount() != 4:
            raise AssertionError(f'Windows-Anmeldungen weichen von 0451e ab: {rows}, {buttons}')
        if accounts.access.title_label.text() != StorageAccountsTexts.tr("Windows sign-ins at %1").replace('%1', 'nas.example.invalid'):
            raise AssertionError('Die Überschrift muss die NAS nennen.')
        banners = [banner for banner in dialog.findChildren(Banner) if banner.isVisibleTo(dialog) and banner.text.text()]
        empties = [state for state in dialog.findChildren(EmptyState) if state.isVisibleTo(dialog)]
        if banners or hasattr(accounts, 'peers') or empties:
            raise AssertionError('Hinweiskasten, „Andere Konten“ und leerer Zustand entfallen.')
        if accounts.mappings_card.title_label.text() != StorageAccountsTexts.tr("Assignments of %1").replace('%1', primary.accounts[0].name):
            raise AssertionError('Die Zuordnungen nennen das Konto nicht.')
        from .ui.storage_mappings import StorageMappingsTexts, hint_text
        if dialog.suggestions_status.text() != hint_text():
            raise AssertionError('Der HTTPS-Hinweis fehlt unter den Zuordnungen.')
        dialog.add_mapping('/home/Photos', '', '—')
        dialog.refresh_mapping_columns()
        row = dialog.mappings.rowCount() - 1
        if dialog.mappings.item(row, 2).text() != StorageMappingsTexts.tr("via %1").replace('%1', '/home') or dialog.mapping_root(row):
            raise AssertionError('Ein Unterordner einer Zuordnung muss „über /home“ zeigen.')
        accounts.select_account(peer.id)
        QApplication.processEvents()
        accounts.select_account(primary.account_id)
        dialog.set_account_loading('Konto B')
        reading = StorageMappingsTexts.tr("Reading storage locations for %1 …").replace('%1', 'Konto B')
        if dialog.mappings.isEnabled() or dialog.storage_loading.word.text() != reading:
            raise AssertionError('Beim Kontowechsel muss die Tabelle grau mit „werden für <Konto> gelesen …“ stehen.')
        if dialog.storage_empty.isVisibleTo(dialog):
            raise AssertionError('Nie gleichzeitig „Speicherorte werden gelesen“ und ein leerer Zustand.')
        dialog.set_storage_loading(0)
        if not dialog.mappings.isEnabled():
            raise AssertionError('Nach dem Lesen muss die Tabelle wieder bedienbar sein.')
        return {'windows_zugang': [row[0] for row in rows], 'konten': [row[1] for row in rows],
                'aktionen': [', '.join(text for text, free in row.items() if free) for row in buttons], 'ladezeile': True, 'ueber_home': True}
    finally:
        dialog.reject()
        dialog.deleteLater()


def mapping_dialog_step():
    """M4: „Speicherort hinzufügen“ nach 0451d, Fenster 2: Konto fest, Baum nur Weg, direkt verbinden."""
    from dataclasses import replace
    from threading import Event
    from types import SimpleNamespace
    from unittest.mock import Mock

    from .config.accounts import Account
    from .config.settings import Config
    from .drive.windows_shares import Connection
    from .ui.dialogs import SettingsDialog
    from .ui.mapping_dialog import MappingDialog

    primary = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                     network_servers=('192.0.2.10',)).with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b'), name='Konto B')
    config = replace(primary, accounts=(*primary.accounts, peer))
    dialog = SettingsDialog(config)
    wizard = None
    try:
        dialog.tabs.set_page('storage')
        dialog.storage_accounts.select_account(peer.id)
        backend = FakeShares((Connection('\\\\nas.example.invalid\\home', 'Z:'),))
        dialog.share_backend = backend
        dialog.storage_accounts.set_smb_owners({'nas.example.invalid': primary.account_id})
        controller = Mock()
        controller.config = config.for_account(peer.id)
        controller.service = SimpleNamespace(
            locations=lambda event: [{'path': '/home'}, {'path': '/music'}],
            folders=lambda path, event, offset=0: {'folders': []},
            vault=lambda: SimpleNamespace(password=lambda: 'synthetisch'))
        tasks = []

        def queue(kind, operation, receiver):
            identifier = len(tasks) + 1
            tasks.append((receiver, identifier, kind, operation(Event())))
            return identifier

        controller.run.side_effect = queue
        dialog.storage_controller = controller
        wizard = MappingDialog(dialog, '/music', '', 'SMB')
        wizard.finish_contents()
        from PySide6.QtWidgets import QApplication
        done = 0
        for _ in range(20):
            QApplication.processEvents()
            while done < len(tasks):
                receiver, identifier, kind, value = tasks[done]
                done += 1
                receiver.completed(identifier, kind, value)
        if hasattr(wizard, 'account_line') or wizard.account_tag.text() != 'Konto B · nas.example.invalid':
            raise AssertionError('Das Konto muss fest als „Konto B · nas.example.invalid“ stehen, ohne Auswahl.')
        texts = {item.data(0, 256): item.text(1) for item in wizard.tree.items()}
        # Teil R1: Z: gehört zur Anmeldung von Konto A (fremd) und zählt für Konto B nicht.
        if texts.get('/home') != '–' or texts.get('/music') != '–':
            raise AssertionError(f'Die Spalte „In Windows“ zeigt keine Verbindung eines anderen Kontos: {texts}')
        wizard.kind.setCurrentIndex(wizard.kind.findData('SMB'))
        from .ui.mapping_dialog import MappingDialogTexts
        from .ui.result_filter_labels import fill
        connect = fill(MappingDialogTexts.tr("Connect (drive %1) …"), 'Y:')
        if wizard.connect_button.text() != connect:
            raise AssertionError(f'Knopf: {wizard.connect_button.text()}')
        if wizard.derived_note.text() != fill(MappingDialogTexts.tr("signed in as %1"), 'Konto B'):
            raise AssertionError('Der Windows-Pfad nennt die Anmeldung des Kontos nicht.')
        if not wizard.derived_path.path().endswith('\\music'):
            raise AssertionError('Der Windows-Pfad fehlt.')
        before = len(tasks)
        wizard.connect_button.click()
        receiver, identifier, kind, value = tasks[before]
        receiver.completed(identifier, kind, value)
        for receiver, identifier, kind, value in tasks[before + 1:]:
            receiver.completed(identifier, kind, value)
        connects = [call for call in backend.calls if call[0] == 'connect']
        if not connects or connects[0][2] != 'Y:' or connects[0][3] != 'synthetic-b' or not connects[0][4]:
            raise AssertionError(f'Verbunden werden muss direkt mit dem Konto und Y:: {backend.calls}')
        if 'nas.example.invalid' in connects[0][1].casefold():
            raise AssertionError('Der Name eines anderen Kontos darf nicht verwendet werden.')
        return {'konto': wizard.account_tag.text(), 'knopf': connect,
                'verbunden_mit': connects[0][1], 'baum': texts}
    finally:
        if wizard is not None:
            wizard.reject()
            wizard.deleteLater()
        dialog.reject()
        dialog.deleteLater()


def shares_tool_step(window=None):
    """M5: Netzwerkfreigaben als Werkzeug nach 0451d, Fenster 3 (erzeugte Konten und Verbindungen)."""
    from dataclasses import replace
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication, QMenu, QWidget

    from .config.accounts import Account
    from .config.settings import Config
    from .drive.windows_shares import Connection
    from .ui.kit import ScrollPane
    from .ui.network_shares_dialog import NetworkSharesDialog
    from .ui.tool_menu import populate

    menu = QMenu()
    populate(menu, pdf=lambda: None, terms=lambda: None, settings=lambda: None, shares=lambda: None)
    entries = [action.text() for action in menu.actions()]
    identifiers = [action.data() for action in menu.actions()]
    menu.deleteLater()
    if identifiers[:4] != ["audit", "terms", "shares", None]:
        raise AssertionError(f'Werkzeuge: „Netzwerkfreigaben …“ fehlt vor dem Trenner: {entries}')

    primary = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                     network_servers=('192.0.2.10',)).with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b'), name='Konto B')
    config = replace(primary, accounts=(*primary.accounts, peer))

    class Owner(QWidget):
        settings_store = None
        storage = None

    owner = Owner()
    owner.config = config
    owner.service = SimpleNamespace(folder_access=lambda path, event: {'readable': True, 'writable': True})
    owner._runtime = SimpleNamespace(service_for_account=lambda identifier: owner.service)
    requests = []
    owner.edit_storage_mapping = lambda *values: requests.append(values)
    from .testlauf_nachtrag_l import FakeShares
    backend = FakeShares((Connection('\\\\nas.example.invalid\\home', 'Z:'),))
    dialog = NetworkSharesDialog(owner, prefix='/music', backend=backend, account_id=peer.id)
    try:
        dialog.finish_contents()
        dialog.owners = {'nas.example.invalid': primary.account_id}
        dialog.present(list(backend.rows), None, {}, {'readable': True, 'writable': True}, {'nas.example.invalid', '192.0.2.10'})
        QApplication.processEvents()
        if dialog.account_choice.currentData() != peer.id or 'Konto B' not in dialog.account_choice.currentText():
            raise AssertionError('„Anmelden als“ muss mit dem übergebenen Konto öffnen.')
        labels = [dialog.address.itemText(index) for index in range(dialog.address.count())]
        locked = dialog.address.model().item(dialog.address.findData('nas.example.invalid'))
        from .ui.network_shares_dialog import NetworkSharesTexts
        from .ui.result_filter_labels import fill
        if (fill(NetworkSharesTexts.tr("%1 · signed in as %2"), 'nas.example.invalid', primary.accounts[0].name) not in labels
                or fill(NetworkSharesTexts.tr("%1 · free"), '192.0.2.10') not in labels or locked.isEnabled()):
            raise AssertionError(f'Adresse der NAS: {labels}')
        if not dialog.use_app.isHidden() or dialog.zuordnen.isHidden():
            raise AssertionError('Kästchen entfällt; bei „nicht zugeordnet“ steht der Link „Als Speicherort zuordnen …“.')
        if not isinstance(dialog.right_scroll, ScrollPane):
            raise AssertionError('Die rechte Seite braucht einen Bildlauf.')
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(primary.account_id))
        if owner.config is not config:
            raise AssertionError('„Anmelden als“ darf keine Einstellungen der App ändern.')
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(peer.id))
        # Teil P1: der Baum gehört nach dem Wechsel Konto B; der Ordner kommt aus dessen Liste.
        dialog.tree.add_path('/music')
        dialog.tree.select_path('/music')
        dialog.assign_mapping()
        QApplication.processEvents()
        if (not requests or requests[0][0] != peer.id or requests[0][1] != '/music'
                or requests[0][2] != '\\\\192.0.2.10\\music'):
            raise AssertionError(f'„Als Speicherort zuordnen …“ öffnet Speicherorte nicht vorausgefüllt: {requests}')
        return {'werkzeug': True, 'adressen': labels, 'zuordnen': requests[0][1:3]}
    finally:
        dialog.reject()
        dialog.deleteLater()
        owner.deleteLater()


def photos_accounts_step():
    """M9: Photos-Suche über zwei Konten; ein interner Fehler eines Kontos bricht die Suche nicht ab."""
    from dataclasses import replace
    from threading import Event
    from time import time

    from .api.client import DsmClient, Session
    from .config.accounts import Account
    from .config.settings import Config
    from .photos.search import photos_across_accounts
    from .search.nas_query import NasQuery
    from .search.service import DocumentService
    from .testlauf_0440 import _SyntheticCredentials
    from .testlauf_photos import SyntheticPhotos

    primary = Config(dsm_url='https://photos.example.invalid', username='synthetic').with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b'), name='Konto B')
    config = replace(primary, accounts=(*primary.accounts, peer))
    services = []
    for account in config.accounts:
        backend = SyntheticPhotos()
        service = DocumentService(config.for_account(account.id), store=_SyntheticCredentials(),
                                  client_factory=lambda session, backend=backend: DsmClient(backend, session=session))
        service.vault().save_session(Session('synthetic-photos', time() + 600, True))
        services.append((account, service))
    query = NasQuery(text='Probe', photos=True, photo_tag='synthetisch')
    outcome = photos_across_accounts(tuple(services), query, Event())
    accounts = {hit.account_id for hit, _ in outcome.rows}
    if not outcome.complete or accounts != {primary.account_id, peer.id}:
        raise AssertionError(f'Beide Konten müssen Photos-Treffer liefern: {accounts}, {outcome.errors}')
    broken = services[1][1]
    broken.photos_api = lambda cancelled: None
    partial = photos_across_accounts(tuple(services), query, Event())
    errors = [getattr(error, 'internal', None) for error in partial.errors]
    if (partial.complete or {hit.account_id for hit, _ in partial.rows} != {primary.account_id}
            or not errors or errors[0] is None or errors[0][0] != 'AttributeError' or not errors[0][1]):
        raise AssertionError(f'Ein interner Fehler eines Kontos muss gemeldet werden, ohne die Suche abzubrechen: {errors}')
    return {'konten': 2, 'treffer': len(outcome.rows), 'fehler_ort': errors[0][1], 'fehler_attribut': errors[0][2]}


class _Sense(list):
    description = ''


class StandInDictionary:
    """Gestelltes Wörterbuch (Auftrag 44 O3): das Menü am Wort liest ``term_groups``, nicht die Varianten.

    ``senses``: ``{Wort: [[Begriff, …], …]}`` Bedeutungen; ``translations``: ``{Wort: [(Sprache, [Begriff, …]), …]}``."""

    spelling = ()  # keine Rechtschreibwörterbücher

    def __init__(self, senses, translations=None):
        self.senses, self.translations = senses, translations or {}

    def word_data(self, word):
        return None

    def inflections(self, word, *, filename=False, data=None):
        return ()

    def synonym_senses(self, word, *, data=None):
        return [list(terms) for terms in self.senses.get(word, ())]

    def translation_senses(self, word, *, data=None):
        return [(code, [_Sense(terms)]) for code, terms in self.translations.get(word, ())]

    def frequency(self, term, language):
        return 0


def search_words_flow():
    from pathlib import Path
    from tempfile import mkdtemp
    from types import SimpleNamespace

    from .config.settings import Config
    from .search.related_terms import TermsStore
    from .ui.main.related_flow import RelatedControls, RelatedFlow
    from .ui.main.state import SearchProgress
    from .ui.related_terms_panel import RelatedTermsPanel
    from .ui.search_bar import SearchBar

    store = TermsStore(Path(mkdtemp()) / 'begriffe.json')
    bar = SearchBar(Config(), window_width=1024)
    bar.layout().addWidget(bar.spelling_notice)
    panel = RelatedTermsPanel(bar)  # Teil M3: mit Elternteil, kein fremdes Fenster
    controls = RelatedControls(panel, bar, bar.few_notice, None, None, SimpleNamespace(active=None),
                               bar.search_input, bar.spelling_notice)
    # Runde K: eigener Aufgabenbus statt ``None``; ``pause_warm_up`` (Teil R) liest ``tasks.closing``, sobald
    # eine Wahl im Menü das Wort im Feld ersetzt (``textEdited``, Teil S-b).
    from PySide6.QtCore import QThreadPool

    from .ui.main.tasks import TaskBus

    flow = RelatedFlow(SimpleNamespace(related=store, dictionary=None), TaskBus(QThreadPool(panel)), controls,
                       SearchProgress())
    flow.preview_timer.timeout.disconnect()
    flow.preview_related = lambda **_: None
    events = []
    flow.spelling_search_requested.connect(lambda: events.append(bar.search_input.text()))
    return flow, bar, panel, events


def search_words_step():
    """M2: Zeile „Suchwörter:“ mit Menü je Wort nach Entwurf suchwoerter-0452."""
    from types import SimpleNamespace

    from .search.condition_text import describe_query
    from .search.expansion import SearchVariant, SuggestionMeaning
    from .search.nas_query import NasQuery

    query = 'qy zor reifn rechung'
    corrections = ((7, 12, ('Reifen', 'reifen', 'Reif')), (13, 20, ('Rechnung', 'Rechnungen', 'Rechnungs')))
    flow, bar, panel, events = search_words_flow()
    result = {}
    try:
        # Teil R7 (Entwurf 0452c): eine Zeile „Gesucht wird:“ mit allen Wörtern; Tippfehler mit
        # mehreren Vorschlägen wellig und mit ▾, im Feld unterstrichen; „Alle Korrekturen
        # übernehmen“ entfällt; der Knopf „Ähnliche Begriffe“ ist aus der Sicht genommen und an.
        bar.expand_check.setChecked(True)
        bar.search_input.setText(query)
        flow.spelling_result = (query, corrections)
        flow.show_spelling()
        links = word_links(bar)
        shown = [(link.text_value(), link.kind) for link in links]
        if shown != [('qy', 'plain'), ('zor', 'plain'), ('reifn', 'typo'), ('rechung', 'typo')]:
            raise AssertionError(f'Zeile „Gesucht wird:“ mit allen Wörtern und zwei Tippfehlern erwartet: {shown}')
        if bar.search_input.marks() != [(7, 12), (13, 20)]:
            raise AssertionError(f'Im Feld sind nur die Tippfehler unterstrichen: {bar.search_input.marks()}')
        result['zeile'] = shown
        from .search.expansion import SearchVariant as _Variant  # noqa: F401
        synonym = SuggestionMeaning('Rechnung', 'synonym', 0)
        other = SuggestionMeaning('Rechnung', 'synonym', 1)
        translation = SuggestionMeaning('Rechnung', 'translation', 2, language='en')
        planned = NasQuery(text='qy zor Reifen Rechnung', expand=True)
        variants = (SearchVariant(planned, ('Rechnung',)),
                    *(SearchVariant(planned, (term,), index, source_word='Rechnung', related_word=term, meaning=meaning)
                      for index, (term, meaning) in enumerate((('Beleg', synonym), ('Quittung', synonym),
                                                               ('Faktura', other), ('invoice', translation)), start=1)))
        flow.word_variants = (query, variants)
        flow.show_spelling()
        links = word_links(bar)
        # Auftrag 44 O3: Menügruppen aus ``term_groups``; das Wörterbuch nur, solange das Menü offen ist.
        flow.runtime.dictionary = StandInDictionary({'Rechnung': [['Beleg', 'Quittung'], ['Faktura']]},
                                                    {'Rechnung': [('en', ['invoice'])]})
        links[3].menu_requested.emit()  # Menü entsteht beim Öffnen (0460e, Punkt 5)
        menu = links[3].menu
        from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections
        # Entwurf 0452e B: unklar, „wie getippt“ gewählt – unter „Ähnliche Begriffe“ nur der Hinweis.
        sections, captions = menu_sections(menu), menu_captions(menu)
        meant = [str(key)[6:] for key in menu.state() if str(key).startswith('meant:')]
        if (menu_section_ids(menu) != ["word_search", "word_related"]
                or not {"did_you_mean", "choose_meaning"} <= {a.data() for a in menu.actions() if isinstance(a.data(), str)}
                or menu.choice('meant') != 'meant:rechung'
                or meant != ['Rechnung', 'Rechnungen', 'Rechnungs', 'rechung']
                or any(action.text() == 'Beleg' for action in menu.actions())):
            raise AssertionError(f'Offener Tippfehler: „Gemeint“ und Hinweis erwartet: {sections}, {captions}, {meant}')
        result['offen_hinweis'] = True
        # Entwurf 0452e D: Wahl unter „Gemeint“ ändert Feld und Zeile sofort; vor der ersten Suche keine Suche.
        menu.aboutToShow.emit()
        before = len(events)
        menu._select(menu._checks['meant:Rechnung'])
        if bar.search_input.text() != 'qy zor reifn Rechnung' or bar.search_input.changed_marks() != [(13, 21, 'rechung')]:
            raise AssertionError(f'Wahl „Rechnung“: Feld {bar.search_input.text()!r}, {bar.search_input.changed_marks()}')
        sections, captions = menu_sections(menu), menu_captions(menu)
        texts = [action.text() for action in menu.actions()] + captions
        if (menu_section_ids(menu) != ["word_search", "word_related"]
                or 'Beleg, Quittung' not in captions
                or not {'custom_term', 'more_terms', 'term:rechung', 'remember:rechung'} <= {
                    a.data() for a in menu.actions() if isinstance(a.data(), str)}
                or 'Faktura' in texts):
            raise AssertionError(f'Teil unter „Gemeint“ für „Rechnung“ (nur erste Bedeutung) erwartet: {sections}, {texts}')
        if any(key.startswith('term:Beleg, ') for key in menu.state()):
            raise AssertionError(f'Bedeutungsgruppen als Unterüberschrift erwartet (add_caption): {captions}')
        menu.aboutToHide.emit()
        if len(events) - before != 0:
            raise AssertionError('Korrektur wählen vor der ersten Suche: keine Suche erwartet.')
        result['vor_suche_keine_suche'] = True
        result['menue'] = sections
        result['unterueberschriften'] = captions
        text = bar.search_input.text().strip()
        flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text=text))
        # Ein Haken mehr, eine Suche beim Schließen (Suche mit diesem Text lief).
        link = next(link for link in word_links(bar) if link.text_value() == 'Rechnung')
        link.menu_requested.emit()
        menu = link.menu
        menu.aboutToShow.emit()
        before = len(events)
        menu.set_state({'term:rechung': True, 'term:Beleg': True})
        menu.aboutToHide.emit()
        if len(events) - before != 1:
            raise AssertionError('Genau eine Suche beim Schließen erwartet.')
        flow.runtime.dictionary = None
        link = next(link for link in word_links(bar) if link.text_value() == 'Rechnung')
        searched = NasQuery(text=text, word_terms=bar.word_terms[1])
        sentence = describe_query(searched)
        if (link.kind != 'choice' or '+2' not in link.accessibleName()
                or '(Rechnung OR rechung OR Beleg)' not in searched.search_text):
            raise AssertionError(f'„Rechnung +2“ in der Zeile: {link.text_value()}, {searched.search_text}, {sentence}')
        result.update(gesucht=searched.search_text, gesucht_wird=sentence)
        # Gespeicherte Suche mit Haken laden; ältere ohne Zusätze.
        saved = NasQuery.from_dict(searched.to_dict())
        older = searched.to_dict()
        older.pop('word_terms')
        if saved.word_terms != searched.word_terms or NasQuery.from_dict(older).word_terms:
            raise AssertionError('Gespeicherte Suchen müssen die Haken je Wort halten.')
        # Enter auf „Reifen“: wählt und schließt; nach einer Suche mit diesem Text sucht das Schließen neu.
        flow.spelling_result = (text, ((7, 12, ('Reifen', 'reifen', 'Reif')),))  # Prüfung zum neuen Text
        reifn = word_links(bar)[2]
        reifn.menu_requested.emit()
        reifn.menu.aboutToShow.emit()
        before = len(events)
        reifn.menu._select(reifn.menu._checks['meant:Reifen'])
        reifn.menu.close()
        reifn.menu.aboutToHide.emit()
        changed = word_links(bar)[2]
        text = bar.search_input.text().strip()
        searched = NasQuery(text=text, word_terms=bar.word_terms[1] if bar.word_terms[0] == text else ())
        if (text != 'qy zor Reifen Rechnung' or len(events) - before != 1
                or (changed.text_value(), changed.kind) != ('Reifen', 'choice')):
            raise AssertionError(f'Wahl „Reifen“: Feld {text}, Zeile {(changed.text_value(), changed.kind)}, '
                                 f'Suchen {len(events) - before}')
        result.update(nur_vorschlag=True, feld_ersetzt=True, gespeichert=True)
        # Wenige Treffer: kein Ereignis ``related_probe``, nur Text und Link (Punkt 4).
        bar.expand_check.setChecked(False)
        tasks = []
        flow.related_task = lambda kind, *_: tasks.append(kind)
        flow.universal_count = lambda: 2
        flow.offline = False
        flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text='Probe'))
        flow.maybe_probe_related()
        if tasks or bar.few_text.isHidden() or bar.few_notice.isHidden():
            raise AssertionError(f'Wenige Treffer ohne Probesuche erwartet: {tasks}, {bar.few_text.text()}')
        # Seitenleiste ohne Abschnitt „Ähnliche Begriffe“ (Punkt 5).
        from .ui.kit import Section
        from .ui.result_filter_panel import ResultFilterPanel
        sidebar = ResultFilterPanel(None)
        try:
            sidebar.show()
            visible = [section for section in sidebar.findChildren(Section) if section.isVisibleTo(sidebar)]
            if sidebar.related_section in visible:
                raise AssertionError('Die Seitenleiste zeigt noch „Ähnliche Begriffe“.')
        finally:
            sidebar.close()
            sidebar.deleteLater()
        result.update(wenige_treffer=bar.few_text.text(), probesuche=False, seitenleiste_ohne_gruppe=True)
        return result
    finally:
        panel.deleteLater()
        bar.deleteLater()
