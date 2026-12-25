"""Test-run steps for the search line, the search button and the network sign-ins.

All steps go the way of a user (click, keys), stay read-only and restore the state of the window afterwards.
"""
from .testlauf_wait import wait_ms  # instead of QTest.qWait
from dataclasses import replace
from time import monotonic

from .ui.main.search_words import word_links


def _wait(predicate, seconds, message):
    from PySide6.QtTest import QTest

    deadline = monotonic() + seconds
    while not predicate():
        if monotonic() >= deadline:
            raise AssertionError(message() if callable(message) else message)
        wait_ms(10)


# Calls with which the search service asks the NAS for results, counts, photos or previews. The staged search
# service never passes them on to the real one.
NAS_REQUESTS = frozenset({'indicate', 'photos_search', 'photos_details', 'highlight', 'preview',
                          'preview_progressive', 'preview_full', 'prepare_full_preview', 'folders', 'locations',
                          'folder_access', 'storage'})
PREVIOUS_SEARCH_SECONDS = 300


class StagedSearch:
    """Staged search service for one step.

    Counts search requests; only session and configuration go to the real service. Whatever asks the NAS for results,
    counts, photos or previews is missing (``hasattr`` is false). ``hold`` keeps every search running until it is
    released or canceled.
    """

    def __init__(self, real, *, hold=False):
        import threading

        self.real = real
        self.requests = []
        self.blocked = []
        self.cancelled = []
        self.release = threading.Event()
        if not hold:
            self.release.set()

    def __getattr__(self, name):
        if name in NAS_REQUESTS:
            self.blocked.append(name)
            raise AttributeError(name)
        return getattr(self.real, name)

    def search(self, keyword, mode, offset, event, **options):
        from .errors import UserCancelled
        from .search.models import SearchPage
        from .search.service import SearchResults

        if options.get('probe_only'):
            # Probes of "Use as typed" do not count as a search request of the step.
            self.__dict__.setdefault('probes', []).append(keyword)
            return SearchResults(SearchPage((), 0, offset, 1), (), keyword, mode)
        self.requests.append(keyword)
        while not self.release.is_set():
            if event is not None and event.is_set():
                self.cancelled.append(keyword)
                raise UserCancelled()
            self.release.wait(.02)
        return SearchResults(SearchPage((), 0, offset, 20), (), keyword, mode)


SHADOWED = ('prepare_account_search', 'photos_accounts')


def _stage_search(runtime, staged):
    """Replace the search service; no search over further accounts and no photo search (real services)."""
    runtime.service = staged
    runtime.prepare_account_search = lambda **_: setattr(runtime, 'account_search', None)
    runtime.photos_accounts = lambda: ()
    runtime.account_search = None


def _unstage_search(runtime, service):
    for name in SHADOWED:
        runtime.__dict__.pop(name, None)
    runtime.service = service


def _restore_text(field, text):
    blocked = field.blockSignals(True)
    field.setText(text)
    field.blockSignals(blocked)


def word_line_empty_step(runner):
    """"Searching for:" and "nothing entered yet" on one line.

    Measured in the main window: same top edge, no line break, empty text not clipped, the line is one text line
    high.
    """
    window = runner.window
    field = window.search_input
    line = window.search_bar.word_line
    saved = field.text()
    try:
        field.clear()
        field.setFocus()
        _wait(lambda: line.empty.isVisible() and not field.text(), 3,
              lambda: f'The placeholder text does not appear: {line.empty.text()!r}, visible {line.empty.isVisible()}.')
        label, empty = line.label.geometry(), line.empty.geometry()
        values = dict(beschriftung=line.label.text(), leertext=line.empty.text(),
                      oberkante=(label.top(), empty.top()), umbruch=(line.label.wordWrap(), line.empty.wordWrap()),
                      leertext_breite=(empty.width(), line.empty.sizeHint().width()),
                      zeile_hoehe=line.height(), zeile_eine_zeile=line.minimumSizeHint().height())
        problems = []
        if abs(label.top() - empty.top()) > 1:
            problems.append(f'Placeholder text shifted (top edge {label.top()} ↔ {empty.top()})')
        if line.label.wordWrap() or line.empty.wordWrap():
            problems.append('Label or placeholder text wraps')
        if empty.width() < line.empty.sizeHint().width():
            problems.append(f'Placeholder text cut off ({empty.width()} < {line.empty.sizeHint().width()} px)')
        if empty.left() <= label.right():
            problems.append('The placeholder text covers the label')
        if line.height() > line.minimumSizeHint().height():
            problems.append(f'The line is higher than one text line ({line.height()} px)')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _restore_text(field, saved)


def history_typing_step(runner):
    """Clear the field, click into it, type "rech" → the list of earlier searches is closed.

    Cause of the earlier error: Qt itself calls ``completer.complete()`` after every key press (after
    ``textEdited``), so the list filled by the click into the empty field opened again. Later the result of the
    spelling check opened it once more. The step therefore also watches the list for 2.5 s after the last letter. The
    down arrow still opens it.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = runner.window
    field = window.search_input
    popup = window.completer.popup()
    saved = field.text()
    history = bool(window.search_flow_part.runtime.config.history_enabled)
    try:
        popup.hide()
        field.clear()
        field.setFocus()
        QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=field.rect().center())
        wait_ms(50)
        opened_empty = popup.isVisible()
        after_keys = []
        for char in 'rech':
            # On Windows keys go to the list while it is open (QCompleter passes them on).
            QTest.keyClick(popup if popup.isVisible() else field, char)
            wait_ms(20)
            after_keys.append(popup.isVisible())
        seen_open = []
        deadline = monotonic() + 2.5
        while monotonic() < deadline:
            if popup.isVisible():
                seen_open.append(round(2500 - (deadline - monotonic()) * 1000))
            wait_ms(20)
        typed = field.text()
        QTest.keyClick(field, Qt.Key.Key_Down)
        wait_ms(50)
        arrow_opens = popup.isVisible()
        values = dict(verlauf_an=history, leer_geklickt_offen=opened_empty, offen_nach_taste=after_keys,
                      offen_beim_warten_ms=seen_open[:5], getippt=typed, pfeil_oeffnet=arrow_opens)
        problems = []
        if typed != 'rech':
            problems.append(f'Typed {typed!r} instead of “rech”')
        if any(after_keys) or seen_open:
            problems.append('List of earlier searches open while typing')
        if history and not opened_empty:
            problems.append('A click in the empty field does not open the list')
        if history and not arrow_opens:
            problems.append('The down arrow does not open the list')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        popup.hide()
        _restore_text(field, saved)


def word_menu_before_search_step(runner):
    """A choice in the menu of a word searches only if the text was already searched for.

    Generated dictionary (as in ``tippliste_korrektur``), the search service only counts. Type "Rechung", open the
    menu by click, choose the correction "Rechnung" with Enter (closes) → no search request; then Enter in the field
    → one search; then the menu again, the typed word with Enter → one search on closing. The last search of the
    window is put aside for the step and restored afterwards.

    With the staged search no request goes to the NAS, not even a count. Version 0461 of the plan asked the real NAS:
    ``CountingSearch`` passed every name on to the real service through ``__getattr__``, also ``indicate``;
    ``request_native_counts`` only checks ``hasattr(service, 'indicate')`` and then counted on the NAS (60 s until
    the timeout). The step waited for ``search_running()``, which includes the count. Now the staged service blocks
    all search, count, photo and preview calls, multi-account and photo search are off for the step, and the step
    waits only for its own search request.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .testlauf_vocabulary import fixture
    from .ui.latency import testlauf_work

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    bar = window.search_bar
    field = window.search_input
    state = window.search_state
    saved = (runtime.dictionary, runtime.config, runtime.service, bar.expand_check.isChecked(), field.text(),
             state.active)
    progress = flow.search_progress
    staged = StagedSearch(saved[2])
    requests, blocked = staged.requests, staged.blocked

    def own_search_done(count):
        # Only the own search request: arrived and no longer loading (no count, no photos).
        return len(requests) >= count and not progress.loading and progress.fetch_id is None

    def link():
        return next((item for item in word_links(bar) if item.property('wordMenu')), None)

    def choose(key):
        target = link()
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.rect().center())
        menu = target.menu
        _wait(lambda: menu is not None and menu.isVisible(), 3, 'The menu of the word does not open.')
        action = next(action for action in menu.actions() if action.data() == key)
        menu.setActiveAction(action)
        QTest.keyClick(menu, Qt.Key.Key_Return)
        _wait(lambda: not menu.isVisible(), 3, 'The menu does not close.')
        wait_ms(300)

    if saved[0] is not None and getattr(saved[0], 'background', False):
        _wait(lambda: saved[0].sources_ready, 120, 'Dictionaries are still loading.')
    with testlauf_work():
        runtime.dictionary = fixture(runner.directory / 'synthetisches-woertermenue')
    try:
        # A search from the previous step would turn Enter into "Cancel".
        _wait(lambda: not flow.search_running(), PREVIOUS_SEARCH_SECONDS,
              lambda: f'The search from the previous step is still running after {PREVIOUS_SEARCH_SECONDS} s (loading'
                      f' {progress.loading}, count {progress.count_state}).')
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        _stage_search(runtime, staged)
        state.active = None
        flow.related.word_results().clear()
        field.clear()
        field.setFocus()
        QTest.keyClicks(field, 'Rechung')
        # The word with the cursor stays as typed while typing (wavy, "Did you mean").
        _wait(lambda: link() is not None and link().kind == 'typo', 5,
              lambda: '“Rechung” with a wavy underline is missing in the line: '
                      f'{[(l.text_value(), l.kind) for l in word_links(bar)]}')
        choose('meant:Rechnung')
        before = dict(suchauftraege=len(requests), zeile=(link().text_value(), link().kind), feld=field.text(),
                      gelaufen=state.active is not None)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: own_search_done(1), 5,
              lambda: 'Enter: its own search job is not finished after 5 s (waited for a job to the staged search'
                      f' service and the end of loading; jobs {requests}, loading {progress.loading}).')
        searched = len(requests)
        choose('meant:Rechung')  # "as typed": after the search with this text, closing searches again
        _wait(lambda: own_search_done(searched + 1), 5,
              lambda: f'Closing the menu after the search: no new search job after 5 s (waited for job {searched + 1}'
                      f' to the staged search service; jobs {requests}, loading {progress.loading}).')
        values = dict(vor_suche=before, enter=requests[searched - 1], nach_suche_beim_schliessen=requests[searched:],
                      zaehlung=progress.count_state, gesperrte_nas_aufrufe=sorted(set(blocked)))
        if progress.count_state == 'pending':
            raise AssertionError(f'With a staged search no count may go to the NAS: {values}')
        if before['suchauftraege'] or before['gelaufen']:
            raise AssertionError(f'A menu choice before the first search starts a search: {values}')
        if before['feld'] != 'Rechnung' or before['zeile'] != ('Rechnung', 'choice'):
            raise AssertionError('A choice under “Did you mean” replaces the word in the field without searching: '
                                 f'{values}')
        if searched != 1 or len(requests) != 2:
            raise AssertionError(f'Exactly one search per Enter and per closing after a search: {values}')
        return values
    finally:
        flow.related.clear_spelling()
        _unstage_search(runtime, saved[2])
        if runtime.dictionary is not saved[0]:
            runtime.dictionary.spelling_engines = {}
        runtime.dictionary, runtime.config = saved[:2]
        bar.expand_check.setChecked(saved[3])
        _restore_text(field, saved[4])
        state.active = saved[5]


def search_button_running_step(runner):
    """Search button while a search is running (staged search service, no NAS).

    Case "unchanged": search running, same text → button "Cancel", a click cancels, no new request. Case "changed":
    search running, other text typed → button "Search" or "Update search"/"Search again", a click starts the new
    search like Enter, the old one ends.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    window = runner.window
    flow = window.search_flow_part
    runtime = flow.runtime
    progress = flow.search_progress
    field, button = window.search_input, window.search_button
    saved = (runtime.service, field.text(), window.search_state.active)
    staged = StagedSearch(saved[0], hold=True)
    values = {}

    def click():
        QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())

    def start(text):
        field.clear()
        field.setFocus()
        QTest.keyClicks(field, text)
        count = len(staged.requests)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: len(staged.requests) > count and progress.loading, 5,
              lambda: f'“{text}”: no running search job after 5 s (waited for job {count + 1} and loading; jobs '
                      f'{staged.requests}).')

    _wait(lambda: not flow.search_running(), PREVIOUS_SEARCH_SECONDS,
          lambda: f'The search from the previous step is still running after {PREVIOUS_SEARCH_SECONDS} s.')
    try:
        _stage_search(runtime, staged)
        start('Synthetische Suche Eins')
        _wait(lambda: window.search_bar.search_button_mode() == 'cancel', 2, lambda: f'The button is named “{button.text()}” instead of “Cancel”.')
        values['unveraendert_knopf'] = button.text()
        count = len(staged.requests)
        click()
        _wait(lambda: not progress.loading, 5, 'A click on “Cancel” does not end loading within 5 s.')
        values['unveraendert'] = dict(abgebrochen=bool(progress.search_aborted), neue_auftraege=len(staged.requests) - count,
                                      status=window.status.text()[:40])
        if not progress.search_aborted or len(staged.requests) != count:
            raise AssertionError(f'Text unchanged: a click must only cancel: {values}')
        start('Synthetische Suche Zwei')
        field.selectAll()
        QTest.keyClicks(field, 'Synthetische Suche Drei')
        _wait(lambda: window.search_bar.search_button_mode() != 'cancel', 2,
              lambda: f'Text changed, but the button is still named “{button.text()}” after 2 s.')
        values['geaendert_knopf'] = button.text()
        changed_mode = window.search_bar.search_button_mode()
        count = len(staged.requests)
        running = progress.loading
        click()
        _wait(lambda: len(staged.requests) > count, 5,
              lambda: f'Text changed: a click starts no new search (waited for job {count + 1}; jobs '
                      f'{staged.requests}).')
        values['geaendert'] = dict(lief_beim_klick=running, gesucht=staged.requests[-1],
                                   aktiv=window.search_state.active.query.text if window.search_state.active else None)
        if (changed_mode not in {'search', 'update'}
                or staged.requests[-1] != 'Synthetische Suche Drei' or not running):
            raise AssertionError(f'Text changed: the button must search again: {values}')
        values['gesperrte_nas_aufrufe'] = sorted(set(staged.blocked))
        return values
    finally:
        staged.release.set()
        try:
            _wait(lambda: not progress.loading, 5, '')
        except AssertionError:
            pass
        _unstage_search(runtime, saved[0])
        _restore_text(field, saved[1])
        window.search_state.active = saved[2]


# Network sign-ins after a Windows restart ---------------------------------------------------------

LONG_SHARE = 'Synthetische-Freigabe-mit-sechzig-Zeichen-ohne-Laufwerk-0460'  # 60 characters


def _fake_shares(rows, failing=(), windows_saved=()):
    """Generated Windows backend: nothing is connected or removed in Windows.

    ``windows_saved``: parts of shares for which Windows has saved credentials. A call without user and password, not
    interactive (way ``windows``), succeeds only there; otherwise it refuses like ``WindowsShares.connect``
    (``MissingPassword``).
    """
    from .drive.windows_shares import MissingPassword, WindowsShareError
    from .testlauf_nachtrag_l import FakeShares

    class Shares(FakeShares):
        def connect(self, remote, local='', *, owner=0, username='', password=None, interactive=None):
            self.calls.append(('connect', remote, local, username, password is not None))
            if password is None and interactive is False and not any(part in remote for part in windows_saved):
                raise MissingPassword(username)
            codes = failing if isinstance(failing, dict) else dict.fromkeys(failing, 53)
            for part, code in codes.items():
                if part in remote:
                    raise WindowsShareError(code)

        def disconnect(self, connection, *, force=False):
            raise AssertionError('The test run removes no connection.')

    return Shares(rows)


def _clear_failures(rows):
    from .drive import share_autoconnect

    for row in rows:
        share_autoconnect.clear_failure(row.remote, row.local)


def network_restart_step(runner):
    """The window "Network shares" with generated connections.

    "not connected (W:)": button "Connect", no yellow message, no "Change address …", checkbox enabled. The click on
    "Connect" fails (generated, error 53): "not reachable (W:)" with time and reason, yellow message, "Change address
    …". Assigned folder: checkbox checked and locked. Share with 60 characters without a drive: no path in buttons
    and states, no button clipped at the minimum size.
    """
    from types import SimpleNamespace

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractButton, QWidget

    from .config.settings import Config
    from .drive.paths import PathMapping
    from .drive.windows_shares import Connection
    from .ui.network_shares_dialog import NetworkSharesDialog

    nas = '\\\\nas.example.invalid\\'
    rows = (Connection(nas + 'docker', 'W:', remembered=True, connected=False),
            Connection(nas + 'music', '', 'synthetic'),
            Connection(nas + LONG_SHARE, '', remembered=True, connected=False),
            Connection(nas + 'login', 'L:', remembered=True, connected=False))
    config = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                    smb_mappings=(PathMapping('/music', nas + 'music'),)).with_account_settings()

    class Owner(QWidget):
        settings_store = None
        storage = None

    owner = Owner()
    owner.config = config
    owner.service = SimpleNamespace(folder_access=lambda path, event: {'readable': True, 'writable': False})
    owner._runtime = SimpleNamespace(service_for_account=lambda identifier: owner.service)
    backend = _fake_shares(rows, failing={'docker': 53, 'login': 1326})
    _clear_failures(rows)
    dialog = NetworkSharesDialog(owner, prefix='/docker', backend=backend, account_id=config.account_id)
    values, problems = {}, []
    _own_dialog(runner, dialog)  # as in speicherorte_anmeldungen

    def state():
        buttons = [button for button in dialog.findChildren(QAbstractButton) if button.isVisible()]
        return dict(zustand=dialog.status.word.text(), detail=dialog.status.detail.text(),
                    knopf=dialog.connect_button.text(), entfernen=dialog.disconnect_button.text(),
                    meldung=dialog.notice.text.text() if dialog.notice.isVisible() else '',
                    meldung_art=dialog.notice.kind if dialog.notice.isVisible() else '',
                    adresse_aendern=dialog.change_button.isVisible(),
                    kaestchen=(dialog.autostart.isVisible(), dialog.autostart.isChecked(), dialog.autostart.isEnabled()),
                    kaestchen_hinweis=dialog.autostart_note.text() if dialog.autostart_note.isVisible() else '',
                    in_der_app=dialog.app_state.word.text(),
                    pfade_in_knoepfen=[button.text() for button in buttons if '\\' in button.text()])

    def select(path):
        dialog.tree.add_path(path)
        dialog.tree.select_path(path)
        _wait(lambda: dialog.checked and dialog.prefix() == path, 5, f'{path} is not checked.')
        wait_ms(20)

    try:
        dialog.finish_contents()
        dialog.show()
        select('/docker')
        values['nicht_verbunden'] = before = state()
        # Expected texts in the interface language.
        from .drive.share_autoconnect import ShareAutoconnectTexts, reason_text
        from .ui.network_share_state import NetworkShareStateTexts
        from .ui.network_shares_dialog import NetworkSharesTexts
        from .ui.result_filter_labels import fill

        def windows(word, *values):
            return fill(NetworkSharesTexts.tr("In Windows: %1"), fill(word, *values))
        if (before['zustand'] != windows(NetworkShareStateTexts.tr("not connected (%1)"), 'W:') or before['knopf'] != NetworkSharesTexts.tr("Connect")
                or before['meldung'] or before['adresse_aendern'] or before['entfernen'] != fill(NetworkSharesTexts.tr("Remove %1 …"), 'W:')
                or before['kaestchen'] != (True, False, True)):
            problems.append(f'A “not connected”: {before}')
        QTest.mouseClick(dialog.autostart, Qt.MouseButton.LeftButton, pos=dialog.autostart.rect().center())
        chosen = dialog.config.share_autoconnect
        QTest.mouseClick(dialog.autostart, Qt.MouseButton.LeftButton, pos=dialog.autostart.rect().center())
        values['kaestchen_gespeichert'] = [list(entry) for entry in chosen]
        if chosen != ((nas + 'docker', 'W:'),) or dialog.config.share_autoconnect:
            problems.append(f'The checkbox does not save share and drive per account: {chosen}')
        QTest.mouseClick(dialog.connect_button, Qt.MouseButton.LeftButton, pos=dialog.connect_button.rect().center())
        wait_ms(50)
        values['verbinden_gescheitert'] = after = state()
        unreachable = fill(NetworkSharesTexts.tr("Windows cannot reach %1. If the NAS now has another address, “Change address …” reconnects %2; the storage location follows."),
                           'nas.example.invalid', 'W:')
        if (not after['zustand'].startswith(windows(NetworkShareStateTexts.tr("not reachable (%1)"), 'W:'))
                or not after['detail'].startswith(ShareAutoconnectTexts.tr("Connecting at %1 failed: %2").split('%1')[0])
                or reason_text(53) not in after['detail']
                or after['meldung_art'] != 'warning' or after['meldung'] != unreachable
                or not after['adresse_aendern']):
            problems.append(f'C “Connecting failed”: {after}')
        values['verbinden_aufrufe'] = [(call[2], call[3] != '', call[4]) for call in backend.calls]
        # Sign-in error 1326 → "sign-in needed", no yellow message, no "Change address …".
        select('/login')
        QTest.mouseClick(dialog.connect_button, Qt.MouseButton.LeftButton, pos=dialog.connect_button.rect().center())
        wait_ms(50)
        values['anmeldung_noetig'] = login = state()
        if (login['zustand'] != windows(NetworkShareStateTexts.tr("not connected (%1) · sign-in needed"), 'L:') or login['adresse_aendern']
                or login['meldung_art'] == 'warning'):
            problems.append(f'Sign-in error 1326: {login}')
        select('/music')
        values['zugeordnet'] = mapped = state()
        if (mapped['kaestchen'] != (True, True, False) or '(/music)' not in mapped['kaestchen_hinweis']
                or mapped['zustand'] != windows(NetworkShareStateTexts.tr("connected without drive")) or mapped['entfernen'] != NetworkSharesTexts.tr("Remove …")
                or mapped['in_der_app'] != fill(NetworkSharesTexts.tr("In the app: mapped (%1)"), '/music')):
            problems.append(f'B “assigned”: {mapped}')
        select('/' + LONG_SHARE)
        values['lang'] = long = state()
        if long['zustand'] != windows(NetworkSharesTexts.tr("not connected")) or long['entfernen'] != NetworkSharesTexts.tr("Remove …"):
            problems.append(f'Long share without a drive: {long}')
        for name in ('nicht_verbunden', 'verbinden_gescheitert', 'zugeordnet', 'lang'):
            if values[name]['pfade_in_knoepfen'] or '\\' in values[name]['zustand']:
                problems.append(f'{name}: path in button or state')
        minimum = dialog.minimumSizeHint()
        dialog.resize(minimum)
        wait_ms(50)
        footer = [dialog.retry, dialog.disconnect_button, dialog.connect_button]
        cut = [button.text() for button in footer if button.isVisible() and (
            button.width() < button.sizeHint().width() or not dialog.rect().contains(
                button.geometry().translated(button.parentWidget().mapTo(dialog, button.geometry().topLeft())
                                             - button.geometry().topLeft())))]
        values['mindestgroesse'] = dict(breite=dialog.width(), hoehe=dialog.height(), abgeschnitten=cut)
        if cut:
            problems.append(f'Cut off at the minimum size: {cut}')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _clear_failures(rows)
        values['geschlossen'] = _close_own_dialog(runner, dialog)
        owner.deleteLater()


def _clipped_cells(table, columns):
    """Cells whose text and state dot do not fit into the column width: [(row, column, text, width, needed)]."""
    from PySide6.QtWidgets import QStyleOptionViewItem

    clipped = []
    for row in range(table.rowCount()):
        for column in columns:
            index = table.model().index(row, column)
            option = QStyleOptionViewItem()
            table.initViewItemOption(option)
            option.rect = table.visualRect(index)
            delegate = table.itemDelegateForIndex(index)
            needed = delegate.sizeHint(option, index).width()
            if needed > table.columnWidth(column):
                clipped.append((row, column, index.data(), table.columnWidth(column), needed))
    return clipped


def storage_logins_step(runner):
    """The Windows sign-ins on the storage locations page with generated connections.

    Choose rows, buttons below enabled or disabled; sign-in that is not connected: account "unknown", the state
    counts ("1 of 2 at start"); one name with four drives; row height unchanged. "Connect" connects without asking
    (generated backend). Check state "Z: not connected".
    """
    import threading

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from .config.settings import Config
    from .drive.account_bindings import Bindings
    from .drive.share_probe import probe_share
    from .drive.windows_shares import Connection
    from .ui.dialogs import SettingsDialog
    from .ui.kit import tokens

    nas, ip = '\\\\nas.example.invalid\\', '\\\\192.0.2.20\\'
    rows = (Connection(nas + 'docker', 'W:', remembered=True, connected=False),
            Connection(nas + 'home', 'Z:', remembered=True, connected=False),
            *(Connection(ip + share, letter, remembered=True, connected=False)
              for share, letter in (('a', 'P:'), ('b', 'Q:'), ('c', 'X:'), ('d', 'Y:'))))
    config = Config.from_settings({'dsm_url': 'https://nas.example.invalid', 'username': 'synthetic-a',
                                   'share_autoconnect': [{'remote': nas + 'docker', 'local': 'W:'}]}).with_account_settings()
    saved_in_windows = []  # shares with credentials saved in Windows
    backend = _fake_shares(rows, windows_saved=saved_in_windows)
    dialog = SettingsDialog(config)
    values, problems = {}, []
    # The settings are modal. When they were open and not registered as a window of the step, the dialog watcher of
    # the test run (handle_dialog) reported them as unexpected.
    _own_dialog(runner, dialog)
    try:
        dialog.share_backend = backend
        dialog.share_passwords = lambda account: 'kennwort-synthetisch'  # keyring (generated)
        dialog.tabs.set_page('storage')
        accounts = dialog.storage_accounts
        # As in the app: the window is open, the sign-ins arrive afterwards from the Windows query.
        dialog.show()
        wait_ms(50)
        dialog.windows_connections = rows
        accounts.set_windows_bindings(Bindings('synthetic-a', {}, known_servers=frozenset({'nas.example.invalid',
                                                                                           '192.0.2.20'})))
        table = accounts.access_table
        values['zeilen'] = shown = [tuple(table.item(row, column).text() for column in range(table.columnCount()))
                                    for row in range(table.rowCount())]
        # Texts in the interface language.
        from .ui.settings_storage_accounts import StorageAccountsTexts
        unknown = StorageAccountsTexts.tr("unknown")
        expected = [('\\\\nas.example.invalid', unknown, 'W:, Z:',
                     StorageAccountsTexts.tr("not connected · %1 of %2 at start").replace('%2', '2').replace('%1', '1')),
                    ('\\\\192.0.2.20', unknown, 'P:, Q:, X:, Y:', StorageAccountsTexts.tr("not connected · none at start"))]
        if shown[1:] != expected or table.columnCount() != 4:
            problems.append(f'The rows are not as designed: {shown}')
        # Account and state fully readable after measuring again.
        wait_ms(50)
        values['gekuerzt'] = clipped = _clipped_cells(table, (1, 3))
        if clipped:
            problems.append(f'Shortened in “Windows sign-ins”: {clipped}')
        values['zeilenhoehe'] = heights = sorted({table.rowHeight(row) for row in range(table.rowCount())})
        if heights != [tokens.HEIGHT_ROW]:
            problems.append(f'Row height changed: {heights}')
        values['knoepfe'] = buttons = [accounts.access_buttons_for(row) for row in range(table.rowCount())]
        # Buttons as keys, independent of the interface language.
        if (buttons[0] != {'connect': False, 'logout': False, 'manage': True}
                or buttons[1] != {'connect': True, 'logout': True, 'manage': True}):
            problems.append(f'Buttons below the list: {buttons}')
        if any(button.isDefault() or button.property('primary') for button in
               (accounts.access_connect, accounts.access_logout, accounts.access_manage)):
            problems.append('The buttons of the sign-ins are highlighted.')
        accounts.access_buttons_for(1)
        QTest.mouseClick(accounts.access_connect, Qt.MouseButton.LeftButton,
                         pos=accounts.access_connect.rect().center())
        _wait(lambda: len(backend.calls) >= 2, 5, lambda: f'“Connect” does not call Windows: {backend.calls}')
        values['verbinden'] = calls = [(call[2], bool(call[3]), call[4]) for call in backend.calls]
        if calls != [('W:', True, True), ('Z:', True, True)]:
            problems.append(f'“Connect” with user and password of the account, without a prompt: {calls}')
        # Without a password in the app: ask Windows without user and password; if it refuses, a message.
        dialog.share_passwords = lambda account: None
        count = len(backend.calls)
        QTest.mouseClick(accounts.access_connect, Qt.MouseButton.LeftButton,
                         pos=accounts.access_connect.rect().center())
        # The message in the interface language.
        from .drive.windows_shares import missing_credentials_text, text_of
        expected = text_of(missing_credentials_text('nas.example.invalid', 'synthetic-a'))
        _wait(lambda: dialog.storage_error.text.text() == expected, 5,
              lambda: f'If Windows rejects the sign-in, the message is missing: {dialog.storage_error.text.text()!r}')
        tried = [(call[2], call[3], call[4]) for call in backend.calls[count:]]
        values['ohne_kennwort'] = dict(aufrufe=tried, meldung=dialog.storage_error.text.text())
        # The message names server, account and both remedies (expected above).
        if tried != [('W:', '', False), ('Z:', '', False)] or values['ohne_kennwort']['meldung'] != expected:
            problems.append(f'Without a password: ask Windows first, then a message with both ways: {values["ohne_kennwort"]}')
        # Windows has saved credentials → connected, no message.
        saved_in_windows.append('nas.example.invalid')
        count = len(backend.calls)
        QTest.mouseClick(accounts.access_connect, Qt.MouseButton.LeftButton,
                         pos=accounts.access_connect.rect().center())
        _wait(lambda: len(backend.calls) >= count + 2 and dialog.storage_error.isHidden(), 5,
              lambda: f'With Windows sign-in data: {backend.calls[count:]}, {dialog.storage_error.text.text()!r}')
        values['windows_anmeldedaten'] = [(call[2], call[3], call[4]) for call in backend.calls[count:]]
        probe = probe_share('Z:\\Ordner', threading.Event(), backend=backend,
                            reader=lambda path, event: (_ for _ in ()).throw(OSError('nicht verbunden')))
        values['pruefstatus'] = probe.text
        if (probe.state, probe.route) != ('disconnected', 'Z:'):
            problems.append(f'Check state “{probe.text}” instead of “Z: not connected”')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _clear_failures(rows)
        values['geschlossen'] = _close_own_dialog(runner, dialog)


def _own_dialog(runner, dialog):
    """Register a window of the step with the test run (``surface_dialogs``), so that the dialog watcher knows it."""
    owned = getattr(runner, 'surface_dialogs', None)
    if owned is not None:
        owned.add(dialog)


def _close_own_dialog(runner, dialog, seconds=5):
    """Close the window, wait until it is gone, then unregister it. Returns the waiting time in ms."""
    started = monotonic()
    dialog.reject()
    try:
        _wait(lambda: not dialog.isVisible(), seconds, f'“{dialog.windowTitle()}” does not close within {seconds} s.')
    finally:
        owned = getattr(runner, 'surface_dialogs', None)
        if owned is not None:
            owned.discard(dialog)
        dialog.deleteLater()
        wait_ms(0)
    return round((monotonic() - started) * 1000)


def autoconnect_step(runner):
    """Result of "Connect when the app starts" for this start, and the rules with generated connections.

    Real (Windows only): summary of the start (count, result); no connection is removed. Generated: checked and
    assigned connections that are not connected are connected without asking, with user and password of the account;
    a Drive target on the drive and a UNC target through another name of the same NAS also count as assigned.
    Connected ones and ones that are not chosen stay untouched, without a password they are skipped silently, 53 sets
    "not reachable", 1326 "sign-in needed".
    """
    import os

    from .config.settings import Config
    from .drive import share_autoconnect
    from .drive.windows_shares import Connection

    started = monotonic()
    if runner is not None and os.name == 'nt':
        _wait(lambda: share_autoconnect.last_run() is not None, 30,
              '“Connect when the app starts” did not run within 30 s after the start.')
    real = share_autoconnect.last_run()
    values = dict(start=None if real is None else dict(
        anzahl=real['count'], ergebnis=real['result'], verbunden=real.get('connected', 0),
        fehlgeschlagen=real.get('failed', 0), ohne_kennwort=real.get('without_password', 0),
        dauer_ms=real['elapsed_ms'], verbindungen=[dict(verbindung=share_autoconnect.connection_label(item['connection']),
                                                         ergebnis=item['result'],
                                                         code=item['code'], ms=item['elapsed_ms'])
                                                    for item in real['results']]),
        wartezeit_ms=round((monotonic() - started) * 1000))
    nas = '\\\\nas.example.invalid\\'
    rows = (Connection(nas + 'docker', 'W:', remembered=True, connected=False),   # checked
            Connection(nas + 'music', 'M:', remembered=True, connected=False),    # assigned (drive)
            Connection(nas + 'home', 'Q:', remembered=True, connected=False),     # Drive target Q:\Drive
            Connection(nas + 'fotos', 'P:', remembered=True, connected=False),    # UNC through the IP address
            Connection(nas + 'photo', 'Y:', remembered=True, connected=False),    # not chosen
            Connection(nas + 'archiv', 'Z:', 'synthetic'),                        # already connected
            Connection(nas + 'backup', 'X:', remembered=True, connected=False),   # checked, 53
            Connection(nas + 'login', 'L:', remembered=True, connected=False),    # checked, 1326
            Connection(nas + 'keys', 'K:', remembered=True, connected=False),     # account B, Windows refuses
            Connection(nas + 'saved', 'S:', remembered=True, connected=False))    # account B, Windows has credentials
    from dataclasses import replace as _replace
    from .config.accounts import Account

    primary = Config.from_settings({
        'dsm_url': 'https://nas.example.invalid', 'username': 'synthetic-a',
        'network_shares': {'servers': ['192.0.2.10'], 'not_this_nas': []},
        'smb_mappings': [{'share_prefix': '/music', 'windows_root': 'M:\\'},
                         {'share_prefix': '/fotos/Urlaub', 'windows_root': '\\\\192.0.2.10\\fotos\\Urlaub'}],
        'local_mappings': [{'share_prefix': '/home/Drive', 'windows_root': 'Q:\\Drive'}],
        'share_autoconnect': [{'remote': nas + name, 'local': letter}
                              for name, letter in (('docker', 'W:'), ('backup', 'X:'), ('login', 'L:'), ('archiv', 'Z:'))],
    }).with_account_settings()
    peer = Account.from_config(_replace(primary, username='synthetic-b', smb_mappings=(), local_mappings=(),
                                        share_autoconnect=((nas + 'keys', 'K:'), (nas + 'saved', 'S:'))),
                                name='Konto B')
    config = _replace(primary, accounts=(*primary.accounts, peer))
    backend = _fake_shares(rows, failing={'backup': 53, 'login': 1326}, windows_saved=('saved',))
    events = []
    asked = []

    def passwords(account):  # keyring: account A has a password, account B has none
        asked.append(account.username)
        return 'kennwort-synthetisch' if account.username == 'synthetic-a' else None

    previous = share_autoconnect.last_run()
    try:
        summary = share_autoconnect.run(config, backend, record=lambda name, **data: events.append(dict(data)),
                                        passwords=passwords)
        results = {item['connection']: item['result'] for item in summary['results']}
        unreachable = share_autoconnect.unreachable(nas + 'backup', 'X:')
        login = share_autoconnect.failure_for(nas + 'login', 'L:')
        values['erzeugt'] = dict(ergebnisse=results, aufrufe=[(call[2], call[3], call[4]) for call in backend.calls],
                                 wege={item['connection']: item['route'] for item in summary['results']},
                                 ereignisse=len(events), nicht_erreichbar=bool(unreachable),
                                 anmeldung=(login or {}).get('kind'), ohne_kennwort_gemerkt=bool(
                                     share_autoconnect.failure_for(nas + 'keys', 'K:')),
                                 ende={key: events[-1].get(name) for key, name in (
                                     ('geprueft', 'checked'), ('nicht_verbunden', 'not_connected'),
                                     ('zuordnungen', 'mappings'))})
        expected = {'W:': 'connected', 'M:': 'connected', 'Q:': 'connected', 'P:': 'connected',
                    'X:': 'failed', 'L:': 'failed', 'K:': 'without_password', 'S:': 'connected'}
        problems = []
        if results != expected:
            problems.append(f'Targets: {results}')
        # With a password in the app the way is "app" (user and password of the account); without one it is
        # "windows" (without user, without password, not interactive).
        calls = {letter: (user, password) for letter, user, password in values['erzeugt']['aufrufe']}
        wege = values['erzeugt']['wege']
        if any(calls.get(letter) != ('synthetic-a', True) or wege.get(letter) != 'app'
               for letter in ('W:', 'M:', 'Q:', 'P:', 'X:', 'L:')):
            problems.append(f'With the password of the app: user and password of the account (way app): {calls}, '
                            f'{wege}')
        if any(calls.get(letter) != ('', False) or wege.get(letter) != 'windows' for letter in ('K:', 'S:')):
            problems.append(f'Without the password of the app: Windows sign-in data (way windows): {calls}, {wege}')
        if values['erzeugt']['ohne_kennwort_gemerkt']:
            problems.append('If Windows rejects the sign-in, the start stays silent: no message, no remembered'
                            ' failure.')
        if not unreachable or values['erzeugt']['anmeldung'] != 'sign_in' \
                or share_autoconnect.unreachable(nas + 'login', 'L:'):
            problems.append('53 means “not reachable”, 1326 “sign-in needed”.')
        if values['erzeugt']['ende'] != dict(geprueft=len(rows), nicht_verbunden=len(rows) - 1, zuordnungen=3) \
                or len(events) != len(expected) + 1 or events[-1].get('phase') != 'end':
            problems.append(f'Event: {events[-1]}')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _clear_failures(rows)
        share_autoconnect._last_run = previous
