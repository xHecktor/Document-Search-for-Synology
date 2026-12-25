"""Test-run steps for network shares, remembered terms, the typing list, the word menu and the map filters.

All steps work with generated accounts, services and Windows backends; no real names, no connections, nothing in the
user's settings.
"""
from .testlauf_wait import wait_ms  # instead of QTest.qWait
from .ui.main.search_words import word_links
from dataclasses import replace
from types import SimpleNamespace

DICTIONARIES_READY_S = 120  # the first word indexes on a new computer take long


class _Controller:
    """Storage controller with tasks in the next event loop pass (like the real one)."""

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
            except Exception as error:  # shown as in the real controller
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
    """"Sign in as" changes the tree, access check, password and address of the account."""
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
    # Settings page with the inventory and assignments of the first account (the user's list).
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
            raise AssertionError(f'Folder tree per account wrong: {first_tree} / {second_tree}')
        if '/projekte' not in services[second].access:
            raise AssertionError(f'The access check does not use the chosen account: {services[second].access}')
        if password != 'kennwort-b':
            raise AssertionError('Connecting must use the password of the chosen account.')
        # State without a path, the name is shown muted next to it. Expected texts in the interface language.
        from .ui.network_share_state import NetworkShareStateTexts
        from .ui.network_shares_dialog import NetworkSharesTexts
        from .ui.result_filter_labels import fill
        state = NetworkSharesTexts.tr("In Windows: %1")
        if first_address != '192.0.2.10' or first_state != (
                fill(state, NetworkSharesTexts.tr("not connected")), fill(NetworkShareStateTexts.tr("“Connect” uses %1"), '192.0.2.10')):
            raise AssertionError(f'Preselection under the first account: {first_address!r}, {first_state!r}')
        if second_address != 'nas.example.invalid' or second_state != (
                fill(state, fill(NetworkShareStateTexts.tr("connected through %1"), 'Z:')), fill(NetworkShareStateTexts.tr("to %1 as %2"), 'nas.example.invalid', 'Konto B')):
            raise AssertionError(f'Preselection under account B: {second_address!r}, {second_state!r}')
        index = dialog.address.findData('nas.example.invalid')
        dialog.account_choice.setCurrentIndex(dialog.account_choice.findData(first))
        wait_ms(500)
        if dialog.address.model().item(dialog.address.findData('nas.example.invalid')).isEnabled() or index < 0:
            raise AssertionError('The name of another account must be locked.')
        return {'baum_konto_a': first_tree, 'baum_konto_b': second_tree, 'adresse_a': first_address,
                'adresse_b': second_address, 'in_windows_a': first_state, 'in_windows_b': second_state}
    finally:
        dialog.reject()
        dialog.deleteLater()
        owner.deleteLater()


def connect_without_password_step():
    """Without a password no Windows prompt, a clear message; share_connect with password/interactive."""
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
            raise AssertionError('Without a password a clear message must follow.')
        without = list(calls)
        calls.clear()
        shares._mpr = lambda: Mpr(1326)
        try:
            shares.connect('\\\\nas.example.invalid\\home', 'Y:', username='synthetic-b', password='example-synthetisch')
        except MissingPassword:
            raise AssertionError('With a password the existing Windows error message applies.') from None
        except Exception:
            pass
        with_password = list(calls)
    finally:
        diagnostics.remove_listener(listen)
    if without != [(False, connect_flags('Y:', False))] or without[0][1] & 8:
        raise AssertionError(f'Without a password Windows must not ask: {without}')
    if not with_password or not with_password[0][1] & 8:
        raise AssertionError(f'With a password the Windows prompt stays allowed: {with_password}')
    events = [record for record in records if record.get('event') == 'share_connect']
    if not events or any('password' not in record or 'interactive' not in record for record in events):
        raise AssertionError(f'share_connect without the field password/interactive: {events}')
    from .drive.windows_shares import WindowsShareTexts
    from .ui.result_filter_labels import fill
    expected = fill(WindowsShareTexts.tr("The app has no saved password for “%1”, so Windows does not ask. Choose “Remember password” when signing in or connect the share once in Windows with this user."), 'synthetic-b')
    if message != expected:
        raise AssertionError(f'The message is unclear: {message}')
    return {'ohne_kennwort': message, 'versuche_ohne_kennwort': len(without), 'ereignisse': len(events)}


TERMS_FIELDS = ('own_words', 'entries', 'choices')


def terms_snapshot(window):
    """Keys of the user's store of terms (own words, edits, remembered selections)."""
    store = getattr(getattr(window, '_runtime', None), 'related', None)
    if store is None:
        return None
    return {field: set(getattr(store, field, {}) or {}) for field in TERMS_FIELDS}


def terms_unchanged_step(runner):
    """Test-run steps leave no own words, exceptions or remembered selections.

    What was added since the start of the test run is removed (only additions; nothing that was there before). The
    report holds only counts, no words.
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
        raise AssertionError(f'The test run left entries in the term store (removed): {counts}')
    return {'begriffsspeicher': True, 'hinzugefuegt': counts}


def typing_list_correction_step(runner):
    """"Did you mean" from the typing list with Enter; line and menu keep the typed word and the correction."""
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
        # Session, configuration and ``resolver`` from the real service as in ``StagedSearch``; otherwise
        # ``StorageRefresh.refresh`` (Windows, every 2 s) raised an error on access to ``service.resolver``.
        def search(self, keyword, mode, offset, event, **options):
            if not options.get('probe_only'):  # probes do not count as a search of the step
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
        wait(lambda: saved[0].sources_ready, lambda: 'Dictionaries are still loading.', DICTIONARIES_READY_S)
    with testlauf_work():
        runtime.dictionary = fixture(runner.directory / 'synthetische-tippliste')
    try:
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        # Without photo search and accounts (as in ``_stage_search``); otherwise the Photos task calls
        # ``photos_search`` of the placeholder (AttributeError ``photos_account_error``).
        _stage_search(runtime, EmptySearch(runtime.service))
        # The word with the cursor stays as typed while typing (wavy); Enter replaces the unambiguous correction in
        # the field and also searches for the typed word.
        flow.related.word_results().clear()
        window.search_input.clear()
        window.search_input.setFocus()
        QTest.keyClicks(window.search_input, 'Rechung')
        wait(lambda: flow.related.word_result('Rechung') is not None,
             lambda: f'The check of “Rechung” is missing: {[(l.text_value(), l.kind) for l in links()]}')
        if window.search_input.text() != 'Rechung':
            raise AssertionError(f'The word with the cursor is never replaced: {window.search_input.text()!r}')
        if window.completer.popup().isVisible():
            raise AssertionError('No list may open while typing.')
        QTest.keyClick(window.search_input, Qt.Key.Key_Return)
        wait(lambda: requests and not flow.search_running(),
             lambda: f'Search is missing: {requests}, {window.search_input.text()!r}')
        link = next(link for link in links() if link.property('wordMenu'))
        link.menu_requested.emit()
        menu = link.menu
        from .ui.main.search_words import menu_captions, menu_section_ids, menu_sections
        texts = menu_sections(menu)
        checks = {action.data(): action.isChecked() for action in menu.actions() if action.isCheckable()}
        if window.search_input.text() != 'Rechnung' or requests[-1] != '(Rechnung OR Rechung)':
            raise AssertionError('Enter replaces the word in the field and also searches for the typed one: '
                                 f'{requests}, {window.search_input.text()!r}')
        if menu_section_ids(menu)[:1] != ["word_search"] or not any(a.data() == "did_you_mean" for a in menu.actions()):
            raise AssertionError(f'The menu must show the typed word and “Did you mean”: {texts}')
        if checks.get('meant:Rechnung') is not True or checks.get('term:Rechung') is not True:
            raise AssertionError(f'“Rechnung” meant and “Rechung” also searched: {checks}')
        notes = [action.text() for action in menu.actions()]
        if not menu._meant['auto']:
            raise AssertionError(f'The hint “chosen automatically” is missing: {notes}')
        return {'gesucht': requests[-1], 'menue': [text for text in texts if text], 'haken': checks}
    finally:
        flow.related.clear_spelling()
        runtime.dictionary, runtime.config = saved[:2]
        _unstage_search(runtime, saved[2])
        bar.expand_check.setChecked(saved[3])
        window.search_input.setText(saved[4])


def search_words_limits_step():
    """Only the first meaning, at most 4 dictionary terms and 2 translations; "More terms and meanings …" opens the
    window (nothing expands in the menu)."""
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
        # Menu groups from ``term_groups``; the dictionary only while the menu is built.
        from .testlauf_nachtrag_l import StandInDictionary
        flow.runtime.dictionary = StandInDictionary({query: [list(terms) for terms in groups]},
                                                    {query: [('en', ['invoice', 'bill', 'facture'])]})
        try:
            link.menu_requested.emit()
        finally:
            flow.runtime.dictionary = None  # the menu is created when it is opened
        menu = link.menu
        menu.popup(bar.mapToGlobal(bar.rect().bottomLeft()))
        QApplication.processEvents()
        visible = [key[5:] for key in menu.state() if key.startswith('term:') and key[5:] != query]
        captions = menu_captions(menu)
        synonyms = [term for term in visible if term not in ('invoice', 'bill', 'facture')]
        translations = [term for term in visible if term in ('invoice', 'bill', 'facture')]
        if len(synonyms) > 4 or len(translations) > 2 or not set(synonyms) <= set(groups[0]):
            raise AssertionError(f'Only the first meaning, at most 4 dictionary terms and 2 translations: {visible}')
        if any(caption in captions for caption in ('Faktura, Liquidation', 'Formel, Gleichung', 'Kalkulation, Berechnung')):
            raise AssertionError(f'Further meanings belong in the window: {captions}')
        more = next((action for action in menu.actions() if action.data() == 'more_terms'), None)
        if more is None or more.isCheckable() or more.menu() is not None:
            raise AssertionError('“More terms and meanings …” is missing or is not a simple entry.')
        sections = menu_sections(menu)
        everything = visible
        if menu_section_ids(menu) != ['word_search', 'word_related']:
            raise AssertionError(f'The sections are not as designed: {sections}')
        menu.close()
        return {'gezeigt': visible, 'unterueberschriften': captions, 'nach_weitere': len(everything),
                'abschnitte': sections}
    finally:
        flow.preview_timer.stop()
        panel.deleteLater()
        bar.deleteLater()


def map_filters_step(runner):
    """Tag without a place and map group: the map stays visible and shows only photos of the other result filters."""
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
            raise AssertionError(f'Without a result filter the map shows all located photos: {everything}')
        if tagged != {'points': 0, 'without': 37, 'empty': True}:
            raise AssertionError('Tag without a location: expected no points, 37 without a location and a hint on the'
                                 f' map: {tagged}')
        if visible != 0 or page is not window.tiles.stack or window.tiles.stack.currentWidget() is not view:
            raise AssertionError('With zero results the map view must stay visible.')
        if view.empty_list.isHidden() and view.result_list().isVisible():
            raise AssertionError('With zero results the list next to the map needs a hint.')
        if not any(key == 'map_group' for key, _member in chips):
            raise AssertionError(f'Expected the map group as a chip: {chips}')
        if len(view.points) != 0 or view.without_location != 37:
            raise AssertionError('The map ignores its own filter (group) and follows the tag.')
        return {'alle_punkte': everything, 'tag_ohne_ort': tagged, 'karte_sichtbar': True, 'chips': chips}
    finally:
        model.clear()
        model.append_rows(saved_rows)
        proxy.set_nas_predicate(predicate)
        apply(saved_filters)
        view.set_position(position, save=False)
        window.set_result_view(initial, save=False)


def search_button_width_step():
    """"Update search" fits into the button with symbol and spacing (wide and narrow)."""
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
                    raise AssertionError(f'“{button.text()}” cut off: {button.width()} < {needed} px')
        finally:
            bar.close()
            bar.deleteLater()
    return {'breiten': results}
