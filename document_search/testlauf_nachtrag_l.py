"""Test-run steps with generated data: spelling, photo sidebar, storage locations, network shares and search words."""
from .testlauf_wait import wait_ms  # instead of QTest.qWait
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
    """A check requested while the dictionaries are loading is made up for afterwards."""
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
        panel = RelatedTermsPanel(bar)  # with a parent, no foreign window
        state = SimpleNamespace(active=SimpleNamespace(query=NasQuery(text=query)))
        controls = RelatedControls(panel, bar, bar.few_notice, None, None, state, bar.search_input, bar.spelling_notice)
        # Check only with Hunspell and a finished suggestion search (small synthetic German).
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
                raise AssertionError('The check must be deferred while loading.')
            started = monotonic()
            dictionary.sources_ready = True
            flow.resume_spelling()
            if flow.spelling_task is None:
                raise AssertionError('The check was not made up for after the dictionaries were loaded.')
            # Results arrive per word; compare only when all words are checked.
            if not wait_events(lambda: flow.spelling_result is not None and flow.spelling_task.finished_event.is_set()):
                raise AssertionError('The line “Did you mean” does not appear after loading.')
            # Enter rule: after the search has started the results arrive late; they are only offered (wavy), not
            # used as a replacement.
            words = [link.text_value() for link in word_links(bar) if link.kind == 'typo']
            if [word.casefold() for word in words] != ['reifn', 'rechung'] or bar.search_input.text() != query:
                raise AssertionError(f'The line “Searching for:” shows {words} instead of two offers (field '
                                     f'{bar.search_input.text()!r}).')
            # Changed input: an old, postponed request lapses.
            dictionary.sources_ready = False
            flow.start_spelling(NasQuery(text='rechung alt'))
            bar.search_input.setText('etwas anderes')
            dictionary.sources_ready = True
            flow.resume_spelling()
            # ``spelling_task`` bundles the checks per word; "made up for" would mean that one is running.
            stale = flow.spelling_task is not None and not flow.spelling_task.finished_event.is_set()
            if stale:
                raise AssertionError('An outdated request must not be made up for.')
            return {'zurueckgestellt': True, 'nachgeholt_ms': round((monotonic() - started) * 1000, 1),
                    'markierungen': words, 'veraltet_verworfen': True}
        finally:
            if flow.spelling_task is not None:
                flow.spelling_task.cancelled.set()
                # In a full run the pool is busy (word lists, earlier steps); close the files only after the check
                # has ended, otherwise ``symspell-de.sqlite3`` stays open and Windows cannot delete the folder
                # (``WinError 32``).
                wait_events(flow.spelling_task.finished_event.is_set, 10.0)
            from .search.wordlists import release_engines

            release_engines(root)
            panel.deleteLater()
            bar.deleteLater()


def photo_sidebar_step():
    """The "Photos" part of the sidebar: groups, checkboxes and chips."""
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
                raise AssertionError('“Photos” must be an ordinary section like “File types”.')
            if any(isinstance(child, Section) and child.title_label.text() for child in section.body.findChildren(Section)):
                raise AssertionError('There must be no subsection headers within Photos.')
            if section.body.findChildren(Section) or panel.photo_groups.parentWidget() is not panel.photos_only.parentWidget():
                raise AssertionError('There must be no section frame between “Only results from Synology Photos” and “Places”.')
            if any(isinstance(field, TextField) and field.isVisibleTo(panel) for field in section.body.findChildren(TextField)):
                raise AssertionError('No search field may be visible before a group is expanded.')
            groups = panel.photo_groups
            shown_groups = [key for key in groups.entries if not groups.entries[key].isHidden()]
            captions = [group_row(groups, key).checkbox.text() for key in shown_groups]
            # Keys instead of German captions; the caption must belong to the group.
            labels = group_labels()
            if shown_groups != ['photo_places', 'photo_people', 'photo_tags', CAPTURE] \
                    or captions != [labels[key] for key in shown_groups]:
                raise AssertionError(f'Group rows wrong: {shown_groups} {captions}')
            person_row, person_choices = panel.photo_facets['photo_people']
            if person_row.count.text() != str(len(people)):
                raise AssertionError('The group “People” must show the number of entries.')
            person_row.set_expanded(True)
            if not settings.value('result_filters/photos/photo_people/expanded', False, type=bool):
                raise AssertionError('The expanded state of the group is not saved.')
            QApplication.processEvents()
            search = person_choices.search
            if search.isHidden() or not search.placeholderText():
                raise AssertionError('With more than eight entries the search field of the group is missing.')
            search.setText('mar')
            QApplication.processEvents()
            entry = person_choices.checkboxes['Mara Muster']
            indent = entry.mapTo(panel, QPoint()).x() - person_row.checkbox.mapTo(panel, QPoint()).x()
            arrows = {group_row(groups, key).arrow.mapTo(panel, QPoint()).x() for key in groups.entries
                      if not groups.entries[key].isHidden()}
            if indent < 16 or len(arrows) != 1:
                raise AssertionError(f'Entries must be indented by one level and arrows aligned on the right ({indent}, {sorted(arrows)}).')
            visible = [key for key, row in person_choices.entries.items() if not row.isHidden()]
            if sorted(visible) != ['Mara Muster', 'Marek Beispiel'] or not person_choices.more.isHidden():
                raise AssertionError(f'The search field does not shorten the list to two entries: {visible}')
            if not all(group_row(groups, key).checkbox.emphasis for key in groups.entries) or entry.emphasis:
                raise AssertionError('Group rows semibold, entries normal (CheckRow group=True).')
            matches = {key: person_choices.rows[key].checkbox.match for key in visible}
            if matches != {'Mara Muster': 'mar', 'Marek Beispiel': 'mar'}:
                raise AssertionError(f'Matches are not highlighted in the visible entries: {matches}')
            place_row, places = panel.photo_facets['photo_places']
            if place_row.checkbox.emphasis is not True:
                raise AssertionError('“Places” must be a semibold group row.')
            from .ui.photo_places import PhotoPlaceChoices
            tree = PhotoPlaceChoices()
            try:
                cities = {PLACE_SEPARATOR.join(('Beispielland', f'Region {index}', f'Ort {index}')): 1 for index in range(10)}
                tree.sync(cities, ())
                tree.search.setText('ort 3')
                shown = {key: row.checkbox.match for key, row in tree.rows.items() if not row.isHidden()}
                target = PLACE_SEPARATOR.join(('Beispielland', 'Region 3', 'Ort 3'))
                if tree.search.isHidden() or target not in shown or shown[target] != 'ort 3' or len(shown) != 1:
                    raise AssertionError('The search in Places does not show the path with a highlighted match: '
                                         f'{shown}')
            finally:
                tree.deleteLater()
            result.update(gruppen_halbfett=True, treffer_hervorgehoben=sorted(matches), orte_treffer=target)
            if panel.values().photo_people:
                raise AssertionError('The search field must not filter by itself.')
            entry.click()
            if panel.values().photo_people != ('Mara Muster',):
                raise AssertionError('The checkmark in the shortened list does not set the filter.')
            if person_row.checkbox.checkState() != Qt.CheckState.PartiallyChecked:
                raise AssertionError('The checkbox of the group must show the partial state.')
            person_row.checkbox.click()
            if set(panel.values().photo_people) != set(people):
                raise AssertionError('The checkbox of the group must select all people.')
            person_row.checkbox.click()
            search.clear()
            if any(row.checkbox.match for row in person_choices.rows.values()):
                raise AssertionError('Without a search word no entry may be highlighted.')
            shown = sum(not row.isHidden() for row in person_choices.entries.values())
            if shown != 6 or person_choices.hidden_count != 6 or person_choices.more.isChecked():
                raise AssertionError(f'Without a search word six entries and “6 more” apply again ({shown}, {person_choices.more.text()}).')
            result.update(kein_trennstrich=True, gruppen=shown_groups, einrueckung_px=indent, suchfeld='Personen durchsuchen',
                          gekuerzt_auf=len(visible), haken_setzt_filter=True)
            # Saved search words: matches become checkboxes, otherwise the chip stays.
            panel.restore(ResultFilters(photo_tag='urlaub', photo_person='Niemand Bekannt'))
            values = panel.values()
            if values.photo_tags != ('Urlaub',) or values.photo_tag or values.photo_person != 'Niemand Bekannt':
                raise AssertionError('Saved Photos search words are not translated into checkboxes.')
            from .ui.result_filter_chips import chip_keys
            if ('photo_person', 'Niemand Bekannt') not in chip_keys(panel):
                raise AssertionError('A search word without an entry must be kept as a chip.')
            panel.restore(ResultFilters(photo_place='Beispielstadt'))
            if panel.values().photo_places != (place,):
                raise AssertionError('A saved place must select the matching tree entry.')
            panel.restore(ResultFilters())
            if not ResultFilters(text='urlaub').matches(hits[1], None) or ResultFilters(text='urlaub').matches(hits[0], None):
                raise AssertionError('“Search loaded results” must search Photos tags.')
            if not ResultFilters(text='beispielstadt marek').matches(hits[2], None):
                raise AssertionError('“Search loaded results” must search places and people.')
            result.update(gespeichert_uebersetzt=True, chip_ohne_eintrag=True, textsuche_photos=True)
            return result
        finally:
            area.close()
            area.deleteLater()


class FakeShares:
    """Generated Windows backend: only records connecting and disconnecting."""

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
    """"Remove assignment" disconnects the drive letter, not only the UNC path."""
    from .drive.windows_shares import Connection, mapping_connection

    backend = FakeShares((Connection('\\\\nas.example.invalid\\home', 'Y:'),),
                         resolved={'X:': '\\\\nas.example.invalid\\home'})
    connection = mapping_connection(backend, 'X:\\Ordner')
    backend.disconnect(connection)
    if backend.calls != [('disconnect', 'X:')]:
        raise AssertionError(f'Expected disconnect(X:), got {backend.calls}.')
    backend.calls.clear()
    backend.disconnect(mapping_connection(backend, '\\\\nas.example.invalid\\home\\Unterordner'))
    if backend.calls != [('disconnect', 'Y:')]:
        raise AssertionError('A UNC storage location must disconnect the connected drive of the same share.')
    return {'getrennt': 'X:', 'unc_getrennt': 'Y:'}


def share_account_step():
    """Network share with the user of the account, alternative name on error 1219, foreign connection as "connected
    as <user>". Generated backend, no change to Windows."""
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
    # The note is translated when it is shown.
    note = text_of(note)
    if used != '\\\\192.0.2.10\\home\\Fotos' or not note or 'konto-a' not in note:
        raise AssertionError(f'The alternative name was not used: {used} / {note}')
    if any(call[0] == 'connect' and (call[3] != 'konto-b' or not call[4]) for call in backend.calls):
        raise AssertionError('The connection must be made with the user and password of the account.')
    try:
        connect_as_account(backend, remote, '', username='konto-b', password=None, alternatives=(),
                           bound={'nas.example.invalid': 'konto-a'})
    except ConfigurationError as error:
        message = str(error)
    else:
        raise AssertionError('Without a free name a message must appear.')
    expected = fill(WindowsShareTexts.tr("Windows allows only one sign-in per server name; “%1” is already connected as %2."),
                    'nas.example.invalid', 'konto-a')
    if message != expected:
        raise AssertionError(f'The message differs: {message}')
    tree = NasFolderTree(SimpleNamespace(), None, '/home')
    try:
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),),
                                 foreign={'nas.example.invalid': 'konto-a'})
        state = tree.find_path('/home').text(1)
        # A connection of another account does not appear at all (before: "X:" without a user).
        if state != '–' or 'konto-a' in state:
            raise AssertionError(f'The folder tree must not show a connection of another account: “{state}”.')
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),), foreign={})
        own = tree.find_path('/home').text(1)
        tree.add_path('/home/Fotos')
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),))
        child = tree.find_path('/home/Fotos').text(1)
        tree.add_path('/music')
        tree.present_connections((Connection('\\\\nas.example.invalid\\home', 'X:'),))
        if own != 'X:' or child != fill(NasFolderTreeTexts.tr("through %1"), 'X:') or tree.find_path('/music').text(1) != '–':
            raise AssertionError(f'Folder tree: {own}, {child}, {tree.find_path("/music").text(1)}')
    finally:
        tree.deleteLater()
    return {'ausweichname': '192.0.2.10', 'hinweis': note, 'meldung_ohne_namen': message,
            'fremd': state, 'eigen': own}


def suggestion_rows_step(window):
    """The list of earlier searches opens only on request and contains no corrections; typing opens no list and
    closes an open one."""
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
            raise AssertionError(f'No list while typing and no corrections in the list: open={opened_while_typing},'
                                 f' corrections={rows}')
        requested = []
        field.history_requested.connect(lambda: requested.append(True))
        QTest.keyClick(field, Qt.Key.Key_Down)
        QTest.keyClick(field, Qt.Key.Key_A)
        closed_by_typing = not window.completer.popup().isVisible()
        if not requested or not closed_by_typing:
            raise AssertionError(f'The down arrow requests earlier searches ({bool(requested)}), typing closes the'
                                 f' list ({closed_by_typing}).')
        return {'liste_beim_tippen': False, 'korrekturen_in_liste': 0, 'pfeil_nach_unten': True,
                'tippen_schliesst': True}
    finally:
        window.completer.popup().hide()
        window.query_bar_part.set_spelling_suggestions('', ())
        blocked = field.blockSignals(True)
        field.setText(saved_text)
        field.blockSignals(blocked)


def smb_owner_step():
    """Owner of an SMB sign-in through the home comparison, not through the Windows user."""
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
        raise AssertionError(f'Owner detected wrongly: {owners}')
    accounts = SimpleNamespace(
        smb_owners={'https://nas.example.invalid': owners},
        windows_bindings={'https://nas.example.invalid': Bindings(smb_users={'nas.example.invalid': 'MicrosoftAccount\\x'})},
        config=SimpleNamespace(accounts=(SimpleNamespace(id='konto-a', name='Erika'), SimpleNamespace(id='konto-b', name='sds-test'))))
    settings = SimpleNamespace(storage_accounts=accounts)
    own = foreign_users(settings, SimpleNamespace(dsm_url='https://nas.example.invalid', account_id='konto-a', username='example'))
    other = foreign_users(settings, SimpleNamespace(dsm_url='https://nas.example.invalid', account_id='konto-b', username='sds-test'))
    if own != {'192.0.2.10': 'sds-test'} or other != {'nas.example.invalid': 'Erika'}:
        raise AssertionError(f'Sign-ins of other accounts wrong: {own} / {other}')
    return {'besitzer': {'nas.example.invalid': 'konto-a', '192.0.2.10': 'konto-b', 'unbekannt': 1},
            'windows_benutzer_ignoriert': True}


def storage_switch_step():
    """Unsaved assignments are kept when the account changes and after a reload."""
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
            raise AssertionError(f'The mapping of account B was lost during the change: {rows}')
        accounts.select_account(primary.account_id)
        dialog.add_mapping('/music', '\\\\nas.example.invalid\\music', 'SMB')
        dialog.update_dirty()
        footer = dialog.changed_notice.text()
        from .ui.dialogs import DialogTexts
        entry = DialogTexts.tr('%1 (%n assignment(s))', '', 1).replace('%1', 'Konto B')
        prefix = DialogTexts.tr('Unsaved: %1').split('%1')[0]
        if entry not in footer or not footer.startswith(prefix):
            raise AssertionError(f'The footer does not name the unsaved mappings per account: {footer}')
        values = dialog.collect_values()
        written = {row.get('account_storage_id'): sorted(item['share_prefix'] for item in row.get('smb_mappings', ()))
                   for row in values['accounts']}
        if written.get(peer.id) != ['/home'] or written.get(primary.account_id) != ['/music']:
            raise AssertionError(f'Saving does not write both accounts: {written}')
        dialog.reject()
        if accounts.drafts:
            raise AssertionError('Cancel must discard all drafts.')
        return {'nach_wechsel_erhalten': True, 'fusszeile': footer, 'beide_konten_gespeichert': True}
    finally:
        dialog.close()
        dialog.deleteLater()


def storage_page_step():
    """Settings › Storage locations: list, buttons and texts."""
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
        # Choose a row, buttons below the list (no button column).
        rows = [tuple(table.item(row, column).text() for column in range(4)) for row in range(table.rowCount())]
        buttons = [accounts.access_buttons_for(row) for row in range(table.rowCount())]
        # Texts in the interface language, buttons as keys.
        from .ui.settings_storage_accounts import StorageAccountsTexts
        expected = [('Synology Drive Client', primary.accounts[0].name, '–',
                     StorageAccountsTexts.tr("Folder: %1").replace('%1', 'C:\\Users\\…\\SynologyDrive')),
                    ('\\\\nas.example.invalid', 'Konto B', 'Z:', StorageAccountsTexts.tr("connected")),
                    ('\\\\192.0.2.20', StorageAccountsTexts.tr("free"), '–', StorageAccountsTexts.tr("home network only"))]
        expected_buttons = [{'connect': False, 'logout': False, 'manage': True},
                            {'connect': False, 'logout': True, 'manage': True},
                            {'connect_for': True, 'logout': False, 'manage': True}]
        if rows != expected or buttons != expected_buttons or table.columnCount() != 4:
            raise AssertionError(f'The Windows sign-ins are not as designed: {rows}, {buttons}')
        if accounts.access.title_label.text() != StorageAccountsTexts.tr("Windows sign-ins at %1").replace('%1', 'nas.example.invalid'):
            raise AssertionError('The heading must name the NAS.')
        banners = [banner for banner in dialog.findChildren(Banner) if banner.isVisibleTo(dialog) and banner.text.text()]
        empties = [state for state in dialog.findChildren(EmptyState) if state.isVisibleTo(dialog)]
        if banners or hasattr(accounts, 'peers') or empties:
            raise AssertionError('The hint box, “Andere Konten” (other accounts) and the empty state must not appear.')
        if accounts.mappings_card.title_label.text() != StorageAccountsTexts.tr("Assignments of %1").replace('%1', primary.accounts[0].name):
            raise AssertionError('The mappings do not name the account.')
        from .ui.storage_mappings import StorageMappingsTexts, hint_text
        if dialog.suggestions_status.text() != hint_text():
            raise AssertionError('The HTTPS hint is missing below the mappings.')
        dialog.add_mapping('/home/Photos', '', '—')
        dialog.refresh_mapping_columns()
        row = dialog.mappings.rowCount() - 1
        if dialog.mappings.item(row, 2).text() != StorageMappingsTexts.tr("via %1").replace('%1', '/home') or dialog.mapping_root(row):
            raise AssertionError('A subfolder of a mapping must show “via /home”.')
        accounts.select_account(peer.id)
        QApplication.processEvents()
        accounts.select_account(primary.account_id)
        dialog.set_account_loading('Konto B')
        reading = StorageMappingsTexts.tr("Reading storage locations for %1 …").replace('%1', 'Konto B')
        if dialog.mappings.isEnabled() or dialog.storage_loading.word.text() != reading:
            raise AssertionError('When the account changes the table must be gray with “Reading storage locations for'
                                 ' <account> …”.')
        if dialog.storage_empty.isVisibleTo(dialog):
            raise AssertionError('Never “Reading storage locations” and an empty state at the same time.')
        dialog.set_storage_loading(0)
        if not dialog.mappings.isEnabled():
            raise AssertionError('After reading, the table must be usable again.')
        return {'windows_zugang': [row[0] for row in rows], 'konten': [row[1] for row in rows],
                'aktionen': [', '.join(text for text, free in row.items() if free) for row in buttons], 'ladezeile': True, 'ueber_home': True}
    finally:
        dialog.reject()
        dialog.deleteLater()


def mapping_dialog_step():
    """"Add storage location": fixed account, tree as the only way, connect directly."""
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
            raise AssertionError('The account must be shown as fixed text “Konto B · nas.example.invalid”, without a'
                                 ' choice.')
        texts = {item.data(0, 256): item.text(1) for item in wizard.tree.items()}
        # Z: belongs to the sign-in of account A (foreign) and does not count for account B.
        if texts.get('/home') != '–' or texts.get('/music') != '–':
            raise AssertionError(f'The column “In Windows” does not show a connection of another account: {texts}')
        wizard.kind.setCurrentIndex(wizard.kind.findData('SMB'))
        from .ui.mapping_dialog import MappingDialogTexts
        from .ui.result_filter_labels import fill
        connect = fill(MappingDialogTexts.tr("Connect (drive %1) …"), 'Y:')
        if wizard.connect_button.text() != connect:
            raise AssertionError(f'Button: {wizard.connect_button.text()}')
        if wizard.derived_note.text() != fill(MappingDialogTexts.tr("signed in as %1"), 'Konto B'):
            raise AssertionError('The Windows path does not name the sign-in of the account.')
        if not wizard.derived_path.path().endswith('\\music'):
            raise AssertionError('The Windows path is missing.')
        before = len(tasks)
        wizard.connect_button.click()
        receiver, identifier, kind, value = tasks[before]
        receiver.completed(identifier, kind, value)
        for receiver, identifier, kind, value in tasks[before + 1:]:
            receiver.completed(identifier, kind, value)
        connects = [call for call in backend.calls if call[0] == 'connect']
        if not connects or connects[0][2] != 'Y:' or connects[0][3] != 'synthetic-b' or not connects[0][4]:
            raise AssertionError(f'Connecting must happen directly with the account and Y:: {backend.calls}')
        if 'nas.example.invalid' in connects[0][1].casefold():
            raise AssertionError('The name of another account must not be used.')
        return {'konto': wizard.account_tag.text(), 'knopf': connect,
                'verbunden_mit': connects[0][1], 'baum': texts}
    finally:
        if wizard is not None:
            wizard.reject()
            wizard.deleteLater()
        dialog.reject()
        dialog.deleteLater()


def shares_tool_step(window=None):
    """Network shares as a tool (generated accounts and connections)."""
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
        raise AssertionError(f'Tools: “Network shares …” is missing before the separator: {entries}')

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
            raise AssertionError('“Sign in as” must open with the account passed to it.')
        labels = [dialog.address.itemText(index) for index in range(dialog.address.count())]
        locked = dialog.address.model().item(dialog.address.findData('nas.example.invalid'))
        from .ui.network_shares_dialog import NetworkSharesTexts
        from .ui.result_filter_labels import fill
        if (fill(NetworkSharesTexts.tr("%1 · signed in as %2"), 'nas.example.invalid', primary.accounts[0].name) not in labels
                or fill(NetworkSharesTexts.tr("%1 · free"), '192.0.2.10') not in labels or locked.isEnabled()):
            raise AssertionError(f'Address of the NAS: {labels}')
        if not dialog.use_app.isHidden() or dialog.assign_link.isHidden():
            raise AssertionError('There must be no checkbox; “not mapped” shows the link “Map as storage location …”.')
        if not isinstance(dialog.right_scroll, ScrollPane):
            raise AssertionError('The right side needs a scroll area.')
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(primary.account_id))
        if owner.config is not config:
            raise AssertionError('“Sign in as” must not change any settings of the app.')
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(peer.id))
        # After the change the tree belongs to account B; the folder comes from that account's list.
        dialog.tree.add_path('/music')
        dialog.tree.select_path('/music')
        dialog.assign_mapping()
        QApplication.processEvents()
        if (not requests or requests[0][0] != peer.id or requests[0][1] != '/music'
                or requests[0][2] != '\\\\192.0.2.10\\music'):
            raise AssertionError('“Map as storage location …” does not open the storage locations prefilled: '
                                 f'{requests}')
        return {'werkzeug': True, 'adressen': labels, 'zuordnen': requests[0][1:3]}
    finally:
        dialog.reject()
        dialog.deleteLater()
        owner.deleteLater()


def photos_accounts_step():
    """Photos search over two accounts; an internal error of one account does not stop the search."""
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
        raise AssertionError(f'Both accounts must return Photos results: {accounts}, {outcome.errors}')
    broken = services[1][1]
    broken.photos_api = lambda cancelled: None
    partial = photos_across_accounts(tuple(services), query, Event())
    errors = [getattr(error, 'internal', None) for error in partial.errors]
    if (partial.complete or {hit.account_id for hit, _ in partial.rows} != {primary.account_id}
            or not errors or errors[0] is None or errors[0][0] != 'AttributeError' or not errors[0][1]):
        raise AssertionError(f'An internal error of one account must be reported without aborting the search: {errors}')
    return {'konten': 2, 'treffer': len(outcome.rows), 'fehler_ort': errors[0][1], 'fehler_attribut': errors[0][2]}


class _Sense(list):
    description = ''


class StandInDictionary:
    """Staged dictionary: the menu at the word reads ``term_groups``, not the variants.

    ``senses``: ``{word: [[term, …], …]}`` meanings; ``translations``: ``{word: [(language, [term, …]), …]}``."""

    spelling = ()  # no spelling dictionaries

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
    panel = RelatedTermsPanel(bar)  # with a parent, no foreign window
    controls = RelatedControls(panel, bar, bar.few_notice, None, None, SimpleNamespace(active=None),
                               bar.search_input, bar.spelling_notice)
    # Own task bus instead of ``None``; ``pause_warm_up`` reads ``tasks.closing`` as soon as a choice in the menu
    # replaces the word in the field (``textEdited``).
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
    """Line "Searching for:" with a menu per word."""
    from types import SimpleNamespace

    from .search.condition_text import describe_query
    from .search.expansion import SearchVariant, SuggestionMeaning
    from .search.nas_query import NasQuery

    query = 'qy zor reifn rechung'
    corrections = ((7, 12, ('Reifen', 'reifen', 'Reif')), (13, 20, ('Rechnung', 'Rechnungen', 'Rechnungs')))
    flow, bar, panel, events = search_words_flow()
    result = {}
    try:
        # One line "Searching for:" with all words; typing errors with several suggestions are wavy and marked with
        # ▾, underlined in the field; there is no "accept all corrections"; the button "Similar terms" is taken out
        # of view and is on.
        bar.expand_check.setChecked(True)
        bar.search_input.setText(query)
        flow.spelling_result = (query, corrections)
        flow.show_spelling()
        links = word_links(bar)
        shown = [(link.text_value(), link.kind) for link in links]
        if shown != [('qy', 'plain'), ('zor', 'plain'), ('reifn', 'typo'), ('rechung', 'typo')]:
            raise AssertionError(f'Expected the line “Searching for:” with all words and two typing errors: {shown}')
        if bar.search_input.marks() != [(7, 12), (13, 20)]:
            raise AssertionError(f'Only the typing errors are underlined in the field: {bar.search_input.marks()}')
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
        # Menu groups from ``term_groups``; the dictionary only while the menu is open.
        flow.runtime.dictionary = StandInDictionary({'Rechnung': [['Beleg', 'Quittung'], ['Faktura']]},
                                                    {'Rechnung': [('en', ['invoice'])]})
        links[3].menu_requested.emit()  # the menu is created when it is opened
        menu = links[3].menu
        from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections
        # Unclear, "as typed" chosen: under "Similar terms" only the hint.
        sections, captions = menu_sections(menu), menu_captions(menu)
        meant = [str(key)[6:] for key in menu.state() if str(key).startswith('meant:')]
        if (menu_section_ids(menu) != ["word_search", "word_related"]
                or not {"did_you_mean", "choose_meaning"} <= {a.data() for a in menu.actions() if isinstance(a.data(), str)}
                or menu.choice('meant') != 'meant:rechung'
                or meant != ['Rechnung', 'Rechnungen', 'Rechnungs', 'rechung']
                or any(action.text() == 'Beleg' for action in menu.actions())):
            raise AssertionError(f'Open typing error: expected “Did you mean” and a hint: {sections}, {captions}, '
                                 f'{meant}')
        result['offen_hinweis'] = True
        # A choice under "Did you mean" changes field and line at once; before the first search it starts no search.
        menu.aboutToShow.emit()
        before = len(events)
        menu._select(menu._checks['meant:Rechnung'])
        if bar.search_input.text() != 'qy zor reifn Rechnung' or bar.search_input.changed_marks() != [(13, 21, 'rechung')]:
            raise AssertionError(f'Choice “Rechnung”: field {bar.search_input.text()!r}, {bar.search_input.changed_marks()}')
        sections, captions = menu_sections(menu), menu_captions(menu)
        texts = [action.text() for action in menu.actions()] + captions
        if (menu_section_ids(menu) != ["word_search", "word_related"]
                or 'Beleg, Quittung' not in captions
                or not {'custom_term', 'more_terms', 'term:rechung', 'remember:rechung'} <= {
                    a.data() for a in menu.actions() if isinstance(a.data(), str)}
                or 'Faktura' in texts):
            raise AssertionError(f'Expected a part under “Did you mean” for “Rechnung” (only the first meaning): {sections}, {texts}')
        if any(key.startswith('term:Beleg, ') for key in menu.state()):
            raise AssertionError(f'Expected meaning groups as subheadings (add_caption): {captions}')
        menu.aboutToHide.emit()
        if len(events) - before != 0:
            raise AssertionError('Choosing a correction before the first search: expected no search.')
        result['vor_suche_keine_suche'] = True
        result['menue'] = sections
        result['unterueberschriften'] = captions
        text = bar.search_input.text().strip()
        flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text=text))
        # One more check mark, one search on closing (a search with this text had run).
        link = next(link for link in word_links(bar) if link.text_value() == 'Rechnung')
        link.menu_requested.emit()
        menu = link.menu
        menu.aboutToShow.emit()
        before = len(events)
        menu.set_state({'term:rechung': True, 'term:Beleg': True})
        menu.aboutToHide.emit()
        if len(events) - before != 1:
            raise AssertionError('Expected exactly one search on closing.')
        flow.runtime.dictionary = None
        link = next(link for link in word_links(bar) if link.text_value() == 'Rechnung')
        searched = NasQuery(text=text, word_terms=bar.word_terms[1])
        sentence = describe_query(searched)
        if (link.kind != 'choice' or '+2' not in link.accessibleName()
                or '(Rechnung OR rechung OR Beleg)' not in searched.search_text):
            raise AssertionError(f'“Rechnung +2” in the line: {link.text_value()}, {searched.search_text}, {sentence}')
        result.update(gesucht=searched.search_text, gesucht_wird=sentence)
        # Load a saved search with check marks; an older one without additions.
        saved = NasQuery.from_dict(searched.to_dict())
        older = searched.to_dict()
        older.pop('word_terms')
        if saved.word_terms != searched.word_terms or NasQuery.from_dict(older).word_terms:
            raise AssertionError('Saved searches must keep the checkmarks per word.')
        # Enter on "Reifen": chooses and closes; after a search with this text, closing searches again.
        flow.spelling_result = (text, ((7, 12, ('Reifen', 'reifen', 'Reif')),))  # check of the new text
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
            raise AssertionError(f'Choice “Reifen”: field {text}, line {(changed.text_value(), changed.kind)},'
                                 f' searches {len(events) - before}')
        result.update(nur_vorschlag=True, feld_ersetzt=True, gespeichert=True)
        # Few results: no event ``related_probe``, only text and link.
        bar.expand_check.setChecked(False)
        tasks = []
        flow.related_task = lambda kind, *_: tasks.append(kind)
        flow.universal_count = lambda: 2
        flow.offline = False
        flow.controls.search_state.active = SimpleNamespace(query=NasQuery(text='Probe'))
        flow.maybe_probe_related()
        if tasks or bar.few_text.isHidden() or bar.few_notice.isHidden():
            raise AssertionError(f'Expected few results without a probe search: {tasks}, {bar.few_text.text()}')
        # Sidebar without a section "Similar terms".
        from .ui.kit import Section
        from .ui.result_filter_panel import ResultFilterPanel
        sidebar = ResultFilterPanel(None)
        try:
            sidebar.show()
            visible = [section for section in sidebar.findChildren(Section) if section.isVisibleTo(sidebar)]
            if sidebar.related_section in visible:
                raise AssertionError('The sidebar still shows “Related terms”.')
        finally:
            sidebar.close()
            sidebar.deleteLater()
        result.update(wenige_treffer=bar.few_text.text(), probesuche=False, seitenleiste_ohne_gruppe=True)
        return result
    finally:
        panel.deleteLater()
        bar.deleteLater()
