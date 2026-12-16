"""Testlauf-Schritte der Runde nach 0460g (Auftrag 42, Nachtrag; 01.12.2026).

Alle Schritte gehen den Weg wie ein Anwender (Klick, Tasten), bleiben lesend und stellen den
Zustand des Fensters danach wieder her.
"""
from .testlauf_wait import wait_ms  # Runde nach 0461b (7): statt QTest.qWait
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


# Runde nach 0461 (b): Aufrufe, mit denen der Suchdienst die NAS nach Treffern, Zahlen, Fotos oder
# Vorschauen fragt. Der gestellte Suchdienst reicht sie nie an den echten weiter.
NAS_REQUESTS = frozenset({'indicate', 'photos_search', 'photos_details', 'highlight', 'preview',
                          'preview_progressive', 'preview_full', 'prepare_full_preview', 'folders', 'locations',
                          'folder_access', 'storage'})
PREVIOUS_SEARCH_SECONDS = 300


class StagedSearch:
    """Gestellter Suchdienst für einen Schritt (Runde nach 0461/0461b).

    Zählt Suchaufträge; nur Sitzung und Konfiguration gehen an den echten Dienst. Was die NAS nach
    Treffern, Zahlen, Fotos oder Vorschauen fragt, fehlt (``hasattr`` ist falsch). ``hold`` lässt
    jede Suche laufen, bis sie freigegeben oder abgebrochen wird.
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
            # Teil S-c: Proben „Wie getippt nehmen“ zählen nicht als Suchauftrag des Schritts.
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
    """Suchdienst ersetzen; keine Suche über weitere Konten und keine Fotosuche (echte Dienste)."""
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
    """Punkt 1 (Baukasten a4928670): „Gesucht wird:“ und „noch nichts eingegeben“ auf einer Zeile.

    Gemessen im Hauptfenster: gleiche Oberkante, kein Umbruch, Leertext nicht abgeschnitten, die
    Zeile ist eine Textzeile hoch.
    """
    window = runner.window
    field = window.search_input
    line = window.search_bar.word_line
    saved = field.text()
    try:
        field.clear()
        field.setFocus()
        _wait(lambda: line.empty.isVisible() and not field.text(), 3,
              lambda: f'Leertext erscheint nicht: {line.empty.text()!r}, sichtbar {line.empty.isVisible()}.')
        label, empty = line.label.geometry(), line.empty.geometry()
        values = dict(beschriftung=line.label.text(), leertext=line.empty.text(),
                      oberkante=(label.top(), empty.top()), umbruch=(line.label.wordWrap(), line.empty.wordWrap()),
                      leertext_breite=(empty.width(), line.empty.sizeHint().width()),
                      zeile_hoehe=line.height(), zeile_eine_zeile=line.minimumSizeHint().height())
        problems = []
        if abs(label.top() - empty.top()) > 1:
            problems.append(f'Leertext versetzt (Oberkante {label.top()} ↔ {empty.top()})')
        if line.label.wordWrap() or line.empty.wordWrap():
            problems.append('Beschriftung oder Leertext bricht um')
        if empty.width() < line.empty.sizeHint().width():
            problems.append(f'Leertext abgeschnitten ({empty.width()} < {line.empty.sizeHint().width()} px)')
        if empty.left() <= label.right():
            problems.append('Leertext überdeckt die Beschriftung')
        if line.height() > line.minimumSizeHint().height():
            problems.append(f'Zeile höher als eine Textzeile ({line.height()} px)')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _restore_text(field, saved)


def history_typing_step(runner):
    """Punkt 2 (0452c G, R7): Feld leeren, hineinklicken, „rech“ tippen → Liste früherer Suchen zu.

    Ursache 0460g: Qt ruft nach jedem Tastendruck selbst ``completer.complete()`` auf (nach
    ``textEdited``); die beim Klick ins leere Feld gefüllte Liste ging dadurch wieder auf. Später
    öffnete das Ergebnis der Rechtschreibprüfung sie erneut. Der Schritt beobachtet die Liste
    deshalb auch 2,5 s nach dem letzten Buchstaben. Pfeil nach unten öffnet sie weiterhin.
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
            # Unter Windows gehen Tasten bei offener Liste an die Liste (QCompleter reicht sie weiter).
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
            problems.append(f'Getippt {typed!r} statt „rech“')
        if any(after_keys) or seen_open:
            problems.append('Liste früherer Suchen beim Tippen offen')
        if history and not opened_empty:
            problems.append('Klick ins leere Feld öffnet die Liste nicht')
        if history and not arrow_opens:
            problems.append('Pfeil nach unten öffnet die Liste nicht')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        popup.hide()
        _restore_text(field, saved)


def word_menu_before_search_step(runner):
    """Punkt 3: Wahl im Menü eines Wortes sucht erst, wenn mit dem Text schon gesucht wurde.

    Erzeugtes Wörterbuch (wie ``tippliste_korrektur``), Suchdienst zählt nur. Tippen „Rechung“,
    Menü per Klick öffnen, Korrektur „Rechnung“ mit Enter wählen (schließt) → kein Suchauftrag;
    dann Enter im Feld → eine Suche; danach Menü erneut, getipptes Wort mit Enter → eine Suche
    beim Schließen. Die zuletzt gelaufene Suche des Fensters wird für den Schritt beiseitegelegt
    und danach zurückgesetzt.

    Runde nach 0461 (b): Mit gestellter Suche geht keine Anfrage an die NAS, auch keine Zählung.
    0461 fragte die echte NAS: ``CountingSearch`` reichte über ``__getattr__`` jeden Namen an den
    echten Dienst weiter, also auch ``indicate``; ``request_native_counts`` prüft nur
    ``hasattr(service, 'indicate')`` und zählte dann an der NAS (60 s bis Timeout). Gewartet wurde
    auf ``search_running()``, das die Zählung einschließt. Jetzt sperrt der gestellte Dienst alle
    Such-, Zähl-, Foto- und Vorschauaufrufe, Mehrkonten- und Fotosuche sind für den Schritt aus,
    und der Schritt wartet nur auf den eigenen Suchauftrag.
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
        # Nur der eigene Suchauftrag: angekommen und nicht mehr am Laden (keine Zählung, keine Fotos).
        return len(requests) >= count and not progress.loading and progress.fetch_id is None

    def link():
        return next((item for item in word_links(bar) if item.property('wordMenu')), None)

    def choose(key):
        target = link()
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.rect().center())
        menu = target.menu
        _wait(lambda: menu is not None and menu.isVisible(), 3, 'Das Menü des Wortes geht nicht auf.')
        action = next(action for action in menu.actions() if action.data() == key)
        menu.setActiveAction(action)
        QTest.keyClick(menu, Qt.Key.Key_Return)
        _wait(lambda: not menu.isVisible(), 3, 'Das Menü schließt nicht.')
        wait_ms(300)

    if saved[0] is not None and getattr(saved[0], 'background', False):
        _wait(lambda: saved[0].sources_ready, 120, 'Wörterbücher laden noch.')
    with testlauf_work():
        runtime.dictionary = fixture(runner.directory / 'synthetisches-woertermenue')
    try:
        # Runde nach 0461 (a, b): eine Suche aus dem Schritt davor würde Enter zu „Abbrechen“ machen.
        _wait(lambda: not flow.search_running(), PREVIOUS_SEARCH_SECONDS,
              lambda: f'Suche aus dem Schritt davor läuft noch nach {PREVIOUS_SEARCH_SECONDS} s '
                      f'(Laden {progress.loading}, Zählung {progress.count_state}).')
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False, include_drive_shared=False)
        _stage_search(runtime, staged)
        state.active = None
        flow.related.word_results().clear()
        field.clear()
        field.setFocus()
        QTest.keyClicks(field, 'Rechung')
        # Teil S-b (0452e): das Wort mit dem Cursor bleibt beim Tippen wie getippt (wellig, „Gemeint“).
        _wait(lambda: link() is not None and link().kind == 'typo', 5,
              lambda: f'„Rechung“ fehlt wellig in der Zeile: {[(l.text_value(), l.kind) for l in word_links(bar)]}')
        choose('meant:Rechnung')
        before = dict(suchauftraege=len(requests), zeile=(link().text_value(), link().kind), feld=field.text(),
                      gelaufen=state.active is not None)
        QTest.keyClick(field, Qt.Key.Key_Return)
        _wait(lambda: own_search_done(1), 5,
              lambda: f'Enter: eigener Suchauftrag nach 5 s nicht fertig (gewartet auf einen Auftrag an den gestellten '
                      f'Suchdienst und Ende des Ladens; Aufträge {requests}, Laden {progress.loading}).')
        searched = len(requests)
        choose('meant:Rechung')  # „wie getippt“: nach der Suche mit diesem Text sucht das Schließen neu
        _wait(lambda: own_search_done(searched + 1), 5,
              lambda: f'Schließen des Menüs nach der Suche: kein neuer Suchauftrag nach 5 s (gewartet auf Auftrag '
                      f'{searched + 1} an den gestellten Suchdienst; Aufträge {requests}, Laden {progress.loading}).')
        values = dict(vor_suche=before, enter=requests[searched - 1], nach_suche_beim_schliessen=requests[searched:],
                      zaehlung=progress.count_state, gesperrte_nas_aufrufe=sorted(set(blocked)))
        if progress.count_state == 'pending':
            raise AssertionError(f'Mit gestellter Suche darf keine Zählung an die NAS gehen: {values}')
        if before['suchauftraege'] or before['gelaufen']:
            raise AssertionError(f'Menüwahl vor der ersten Suche startet eine Suche: {values}')
        if before['feld'] != 'Rechnung' or before['zeile'] != ('Rechnung', 'choice'):
            raise AssertionError(f'Wahl unter „Gemeint“ ersetzt im Feld, ohne zu suchen: {values}')
        if searched != 1 or len(requests) != 2:
            raise AssertionError(f'Genau eine Suche je Enter und je Schließen nach einer Suche: {values}')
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
    """Runde nach 0461b (1): Suchknopf, während eine Suche läuft (gestellter Suchdienst, keine NAS).

    Fall „unverändert“: Suche läuft, Text gleich → Knopf „Abbrechen“, Klick bricht ab, kein neuer
    Auftrag. Fall „geändert“: Suche läuft, anderer Text getippt → Knopf „Suchen“ bzw. „Suche
    aktualisieren“/„Neu suchen“, Klick startet die neue Suche wie Enter, die alte endet.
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
              lambda: f'„{text}“: kein laufender Suchauftrag nach 5 s (gewartet auf Auftrag {count + 1} und '
                      f'Laden; Aufträge {staged.requests}).')

    _wait(lambda: not flow.search_running(), PREVIOUS_SEARCH_SECONDS,
          lambda: f'Suche aus dem Schritt davor läuft noch nach {PREVIOUS_SEARCH_SECONDS} s.')
    try:
        _stage_search(runtime, staged)
        start('Synthetische Suche Eins')
        _wait(lambda: window.search_bar.search_button_mode() == 'cancel', 2, lambda: f'Knopf heißt „{button.text()}“ statt „Abbrechen“.')
        values['unveraendert_knopf'] = button.text()
        count = len(staged.requests)
        click()
        _wait(lambda: not progress.loading, 5, 'Klick auf „Abbrechen“ beendet das Laden nicht in 5 s.')
        values['unveraendert'] = dict(abgebrochen=bool(progress.search_aborted), neue_auftraege=len(staged.requests) - count,
                                      status=window.status.text()[:40])
        if not progress.search_aborted or len(staged.requests) != count:
            raise AssertionError(f'Text unverändert: Klick muss nur abbrechen: {values}')
        start('Synthetische Suche Zwei')
        field.selectAll()
        QTest.keyClicks(field, 'Synthetische Suche Drei')
        _wait(lambda: window.search_bar.search_button_mode() != 'cancel', 2,
              lambda: f'Text geändert, Knopf heißt nach 2 s noch „{button.text()}“.')
        values['geaendert_knopf'] = button.text()
        changed_mode = window.search_bar.search_button_mode()
        count = len(staged.requests)
        running = progress.loading
        click()
        _wait(lambda: len(staged.requests) > count, 5,
              lambda: f'Text geändert: Klick startet keine neue Suche (gewartet auf Auftrag {count + 1}; '
                      f'Aufträge {staged.requests}).')
        values['geaendert'] = dict(lief_beim_klick=running, gesucht=staged.requests[-1],
                                   aktiv=window.search_state.active.query.text if window.search_state.active else None)
        if (changed_mode not in {'search', 'update'}
                or staged.requests[-1] != 'Synthetische Suche Drei' or not running):
            raise AssertionError(f'Text geändert: Knopf muss neu suchen: {values}')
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


# Punkt 5: Netzwerk-Anmeldungen nach Windows-Neustart (Entwurf 0451e) ------------------------------

LONG_SHARE = 'Synthetische-Freigabe-mit-sechzig-Zeichen-ohne-Laufwerk-0460'  # 60 Zeichen


def _fake_shares(rows, failing=(), windows_saved=()):
    """Erzeugtes Windows-Backend: nichts wird in Windows verbunden oder entfernt.

    ``windows_saved``: Teile von Freigaben, für die Windows Anmeldedaten gespeichert hat. Ein Aufruf
    ohne Benutzer und Kennwort, nicht interaktiv (Weg ``windows``, Runde nach 0461b, 9), gelingt nur
    dort; sonst lehnt er ab wie ``WindowsShares.connect`` (``MissingPassword``).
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
            raise AssertionError('Der Testlauf entfernt keine Verbindung.')

    return Shares(rows)


def _clear_failures(rows):
    from .drive import share_autoconnect

    for row in rows:
        share_autoconnect.clear_failure(row.remote, row.local)


def network_restart_step(runner):
    """5a–5c, 5e im Fenster „Netzwerkfreigaben“ mit erzeugten Verbindungen (Entwurf 0451e A, B, C).

    „nicht verbunden (W:)“: Knopf „Verbinden“, keine gelbe Meldung, kein „Adresse ändern …“, Kästchen
    frei. Klick auf „Verbinden“ scheitert (erzeugt, Fehler 53): „nicht erreichbar (W:)“ mit Uhrzeit und
    Grund, gelbe Meldung, „Adresse ändern …“. Zugeordneter Ordner: Kästchen angehakt und gesperrt.
    Freigabe mit 60 Zeichen ohne Laufwerk: kein Pfad in Knöpfen und Zuständen, bei Mindestgröße kein
    Knopf abgeschnitten.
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
    _own_dialog(runner, dialog)  # Runde nach 0461b (11), Regel 7: wie speicherorte_anmeldungen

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
        _wait(lambda: dialog.checked and dialog.prefix() == path, 5, f'{path} wird nicht geprüft.')
        wait_ms(20)

    try:
        dialog.finish_contents()
        dialog.show()
        select('/docker')
        values['nicht_verbunden'] = before = state()
        # Task 43 D3: expected texts in the interface language.
        from .drive.share_autoconnect import ShareAutoconnectTexts, reason_text
        from .ui.network_share_state import NetworkShareStateTexts
        from .ui.network_shares_dialog import NetworkSharesTexts
        from .ui.result_filter_labels import fill

        def windows(word, *values):
            return fill(NetworkSharesTexts.tr("In Windows: %1"), fill(word, *values))
        if (before['zustand'] != windows(NetworkShareStateTexts.tr("not connected (%1)"), 'W:') or before['knopf'] != NetworkSharesTexts.tr("Connect")
                or before['meldung'] or before['adresse_aendern'] or before['entfernen'] != fill(NetworkSharesTexts.tr("Remove %1 …"), 'W:')
                or before['kaestchen'] != (True, False, True)):
            problems.append(f'A „nicht verbunden“: {before}')
        QTest.mouseClick(dialog.autostart, Qt.MouseButton.LeftButton, pos=dialog.autostart.rect().center())
        chosen = dialog.config.share_autoconnect
        QTest.mouseClick(dialog.autostart, Qt.MouseButton.LeftButton, pos=dialog.autostart.rect().center())
        values['kaestchen_gespeichert'] = [list(entry) for entry in chosen]
        if chosen != ((nas + 'docker', 'W:'),) or dialog.config.share_autoconnect:
            problems.append(f'Kästchen speichert Freigabe und Laufwerk je Konto nicht: {chosen}')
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
            problems.append(f'C „Verbinden gescheitert“: {after}')
        values['verbinden_aufrufe'] = [(call[2], call[3] != '', call[4]) for call in backend.calls]
        # Runde nach 0461b (6b): Anmeldefehler 1326 → „Anmeldung nötig“, keine gelbe Meldung, kein „Adresse ändern …“.
        select('/login')
        QTest.mouseClick(dialog.connect_button, Qt.MouseButton.LeftButton, pos=dialog.connect_button.rect().center())
        wait_ms(50)
        values['anmeldung_noetig'] = login = state()
        if (login['zustand'] != windows(NetworkShareStateTexts.tr("not connected (%1) · sign-in needed"), 'L:') or login['adresse_aendern']
                or login['meldung_art'] == 'warning'):
            problems.append(f'Anmeldefehler 1326: {login}')
        select('/music')
        values['zugeordnet'] = mapped = state()
        if (mapped['kaestchen'] != (True, True, False) or '(/music)' not in mapped['kaestchen_hinweis']
                or mapped['zustand'] != windows(NetworkShareStateTexts.tr("connected without drive")) or mapped['entfernen'] != NetworkSharesTexts.tr("Remove …")
                or mapped['in_der_app'] != fill(NetworkSharesTexts.tr("In the app: mapped (%1)"), '/music')):
            problems.append(f'B „zugeordnet“: {mapped}')
        select('/' + LONG_SHARE)
        values['lang'] = long = state()
        if long['zustand'] != windows(NetworkSharesTexts.tr("not connected")) or long['entfernen'] != NetworkSharesTexts.tr("Remove …"):
            problems.append(f'Lange Freigabe ohne Laufwerk: {long}')
        for name in ('nicht_verbunden', 'verbinden_gescheitert', 'zugeordnet', 'lang'):
            if values[name]['pfade_in_knoepfen'] or '\\' in values[name]['zustand']:
                problems.append(f'{name}: Pfad in Knopf oder Zustand')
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
            problems.append(f'Bei Mindestgröße abgeschnitten: {cut}')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _clear_failures(rows)
        values['geschlossen'] = _close_own_dialog(runner, dialog)
        owner.deleteLater()


def _clipped_cells(table, columns):
    """Zellen, deren Text samt Zustandspunkt nicht in die Spaltenbreite passt: [(Zeile, Spalte, Text, Breite, Bedarf)]."""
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
    """5d auf der Seite Speicherorte (Entwurf 0451e D) mit erzeugten Verbindungen.

    Zeilen wählen, Knöpfe darunter frei bzw. gesperrt; nicht verbundene Anmeldung: Konto „unbekannt“,
    Zustand zählt („1 von 2 beim Start“); ein Name mit vier Laufwerken; Zeilenhöhe unverändert.
    „Verbinden“ verbindet ohne Abfrage (erzeugtes Backend). Prüfstatus „Z: nicht verbunden“.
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
    saved_in_windows = []  # Freigaben mit in Windows gespeicherten Anmeldedaten (0461b, 9)
    backend = _fake_shares(rows, windows_saved=saved_in_windows)
    dialog = SettingsDialog(config)
    values, problems = {}, []
    # Runde nach 0461b (11): Die Einstellungen sind modal. Offen und nicht als eigenes Fenster des Schritts
    # eingetragen, meldete der Dialog-Wächter des Testlaufs (handle_dialog) sie als unerwartet.
    _own_dialog(runner, dialog)
    try:
        dialog.share_backend = backend
        dialog.share_passwords = lambda account: 'kennwort-synthetisch'  # Schlüsselbund (erzeugt)
        dialog.tabs.set_page('storage')
        accounts = dialog.storage_accounts
        # Wie in der App: Fenster offen, die Anmeldungen kommen danach aus der Windows-Abfrage (0461b, 10).
        dialog.show()
        wait_ms(50)
        dialog.windows_connections = rows
        accounts.set_windows_bindings(Bindings('synthetic-a', {}, known_servers=frozenset({'nas.example.invalid',
                                                                                           '192.0.2.20'})))
        table = accounts.access_table
        values['zeilen'] = shown = [tuple(table.item(row, column).text() for column in range(table.columnCount()))
                                    for row in range(table.rowCount())]
        # Task 43 D2a: texts in the interface language.
        from .ui.settings_storage_accounts import StorageAccountsTexts
        unknown = StorageAccountsTexts.tr("unknown")
        expected = [('\\\\nas.example.invalid', unknown, 'W:, Z:',
                     StorageAccountsTexts.tr("not connected · %1 of %2 at start").replace('%2', '2').replace('%1', '1')),
                    ('\\\\192.0.2.20', unknown, 'P:, Q:, X:, Y:', StorageAccountsTexts.tr("not connected · none at start"))]
        if shown[1:] != expected or table.columnCount() != 4:
            problems.append(f'Zeilen weichen von 0451e D ab: {shown}')
        # Runde nach 0461b (10): Konto und Zustand vollständig lesbar (Entwurf 0451e D), nach dem Neumessen.
        wait_ms(50)
        values['gekuerzt'] = clipped = _clipped_cells(table, (1, 3))
        if clipped:
            problems.append(f'Gekürzt in „Windows-Anmeldungen“: {clipped}')
        values['zeilenhoehe'] = heights = sorted({table.rowHeight(row) for row in range(table.rowCount())})
        if heights != [tokens.HEIGHT_ROW]:
            problems.append(f'Zeilenhöhe verändert: {heights}')
        values['knoepfe'] = buttons = [accounts.access_buttons_for(row) for row in range(table.rowCount())]
        # Task 43 D2a: buttons as keys, independent of the interface language.
        if (buttons[0] != {'connect': False, 'logout': False, 'manage': True}
                or buttons[1] != {'connect': True, 'logout': True, 'manage': True}):
            problems.append(f'Knöpfe unter der Liste: {buttons}')
        if any(button.isDefault() or button.property('primary') for button in
               (accounts.access_connect, accounts.access_logout, accounts.access_manage)):
            problems.append('Knöpfe der Anmeldungen sind hervorgehoben.')
        accounts.access_buttons_for(1)
        QTest.mouseClick(accounts.access_connect, Qt.MouseButton.LeftButton,
                         pos=accounts.access_connect.rect().center())
        _wait(lambda: len(backend.calls) >= 2, 5, lambda: f'„Verbinden“ ruft Windows nicht auf: {backend.calls}')
        values['verbinden'] = calls = [(call[2], bool(call[3]), call[4]) for call in backend.calls]
        if calls != [('W:', True, True), ('Z:', True, True)]:
            problems.append(f'„Verbinden“ mit Benutzer und Kennwort des Kontos, ohne Abfrage (0461b, 6a): {calls}')
        # Ohne Kennwort der App (0461b, 9): Windows ohne Benutzer und Kennwort fragen; lehnt es ab,
        # Meldung wie Teil P3.
        dialog.share_passwords = lambda account: None
        count = len(backend.calls)
        QTest.mouseClick(accounts.access_connect, Qt.MouseButton.LeftButton,
                         pos=accounts.access_connect.rect().center())
        # Task 43 D3: the message in the interface language.
        from .drive.windows_shares import missing_credentials_text, text_of
        expected = text_of(missing_credentials_text('nas.example.invalid', 'synthetic-a'))
        _wait(lambda: dialog.storage_error.text.text() == expected, 5,
              lambda: f'Lehnt Windows ab, fehlt die Meldung: {dialog.storage_error.text.text()!r}')
        tried = [(call[2], call[3], call[4]) for call in backend.calls[count:]]
        values['ohne_kennwort'] = dict(aufrufe=tried, meldung=dialog.storage_error.text.text())
        # Runde nach 0461b (12): Meldung nennt Server, Konto und beide Abhilfen (expected above).
        if tried != [('W:', '', False), ('Z:', '', False)] or values['ohne_kennwort']['meldung'] != expected:
            problems.append(f'Ohne Kennwort: erst Windows fragen, dann Meldung mit beiden Wegen: {values["ohne_kennwort"]}')
        # Windows hat Anmeldedaten gespeichert → verbunden, keine Meldung.
        saved_in_windows.append('nas.example.invalid')
        count = len(backend.calls)
        QTest.mouseClick(accounts.access_connect, Qt.MouseButton.LeftButton,
                         pos=accounts.access_connect.rect().center())
        _wait(lambda: len(backend.calls) >= count + 2 and dialog.storage_error.isHidden(), 5,
              lambda: f'Mit Windows-Anmeldedaten: {backend.calls[count:]}, {dialog.storage_error.text.text()!r}')
        values['windows_anmeldedaten'] = [(call[2], call[3], call[4]) for call in backend.calls[count:]]
        probe = probe_share('Z:\\Ordner', threading.Event(), backend=backend,
                            reader=lambda path, event: (_ for _ in ()).throw(OSError('nicht verbunden')))
        values['pruefstatus'] = probe.text
        if (probe.state, probe.route) != ('disconnected', 'Z:'):
            problems.append(f'Prüfstatus „{probe.text}“ statt „Z: nicht verbunden“')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _clear_failures(rows)
        values['geschlossen'] = _close_own_dialog(runner, dialog)


def _own_dialog(runner, dialog):
    """Fenster des Schritts beim Testlauf anmelden (``surface_dialogs``), damit der Dialog-Wächter es kennt."""
    owned = getattr(runner, 'surface_dialogs', None)
    if owned is not None:
        owned.add(dialog)


def _close_own_dialog(runner, dialog, seconds=5):
    """Fenster schließen, warten bis es weg ist, dann abmelden (Runde nach 0461b, 11). Gibt die Wartezeit in ms."""
    started = monotonic()
    dialog.reject()
    try:
        _wait(lambda: not dialog.isVisible(), seconds, f'„{dialog.windowTitle()}“ schließt nicht in {seconds} s.')
    finally:
        owned = getattr(runner, 'surface_dialogs', None)
        if owned is not None:
            owned.discard(dialog)
        dialog.deleteLater()
        wait_ms(0)
    return round((monotonic() - started) * 1000)


def autoconnect_step(runner):
    """5c: Ergebnis von „Beim Programmstart verbinden“ dieses Starts und Regeln mit erzeugten Verbindungen.

    Echt (nur unter Windows): Zusammenfassung des Starts (Anzahl, Ergebnis); keine Verbindung wird
    entfernt. Erzeugt: angehakte und zugeordnete nicht verbundene Verbindungen werden ohne Abfrage mit
    Benutzer und Kennwort des Kontos verbunden (0461b, 6a); zugeordnet heißt auch ein Drive-Ziel auf
    dem Laufwerk und ein UNC-Ziel über einen anderen Namen derselben NAS (0461b, 4). Verbundene und
    nicht gewählte bleiben unberührt, ohne Kennwort wird still übersprungen, 53 setzt „nicht
    erreichbar“, 1326 „Anmeldung nötig“ (0461b, 6b).
    """
    import os

    from .config.settings import Config
    from .drive import share_autoconnect
    from .drive.windows_shares import Connection

    started = monotonic()
    if runner is not None and os.name == 'nt':
        _wait(lambda: share_autoconnect.last_run() is not None, 30,
              '„Beim Programmstart verbinden“ ist 30 s nach dem Start nicht gelaufen.')
    real = share_autoconnect.last_run()
    values = dict(start=None if real is None else dict(
        anzahl=real['anzahl'], ergebnis=real['ergebnis'], verbunden=real.get('verbunden', 0),
        fehlgeschlagen=real.get('fehlgeschlagen', 0), ohne_kennwort=real.get('ohne_kennwort', 0),
        dauer_ms=real['elapsed_ms'], verbindungen=[dict(verbindung=share_autoconnect.connection_label(item['verbindung']),
                                                         ergebnis=item['ergebnis'],
                                                         code=item['code'], ms=item['elapsed_ms'])
                                                    for item in real['ergebnisse']]),
        wartezeit_ms=round((monotonic() - started) * 1000))
    nas = '\\\\nas.example.invalid\\'
    rows = (Connection(nas + 'docker', 'W:', remembered=True, connected=False),   # angehakt
            Connection(nas + 'music', 'M:', remembered=True, connected=False),    # zugeordnet (Laufwerk)
            Connection(nas + 'home', 'Q:', remembered=True, connected=False),     # 0461b (4): Drive-Ziel Q:\Drive
            Connection(nas + 'fotos', 'P:', remembered=True, connected=False),    # 0461b (4): UNC über die IP
            Connection(nas + 'photo', 'Y:', remembered=True, connected=False),    # nicht gewählt
            Connection(nas + 'archiv', 'Z:', 'synthetic'),                        # schon verbunden
            Connection(nas + 'backup', 'X:', remembered=True, connected=False),   # angehakt, 53
            Connection(nas + 'login', 'L:', remembered=True, connected=False),    # angehakt, 1326
            Connection(nas + 'keys', 'K:', remembered=True, connected=False),     # Konto B, Windows lehnt ab
            Connection(nas + 'saved', 'S:', remembered=True, connected=False))    # Konto B, Windows hat Anmeldedaten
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

    def passwords(account):  # Schlüsselbund: Konto A hat ein Kennwort, Konto B nicht
        asked.append(account.username)
        return 'kennwort-synthetisch' if account.username == 'synthetic-a' else None

    previous = share_autoconnect.last_run()
    try:
        summary = share_autoconnect.run(config, backend, record=lambda name, **data: events.append(dict(data)),
                                        passwords=passwords)
        results = {item['verbindung']: item['ergebnis'] for item in summary['ergebnisse']}
        unreachable = share_autoconnect.unreachable(nas + 'backup', 'X:')
        login = share_autoconnect.failure_for(nas + 'login', 'L:')
        values['erzeugt'] = dict(ergebnisse=results, aufrufe=[(call[2], call[3], call[4]) for call in backend.calls],
                                 wege={item['verbindung']: item['weg'] for item in summary['ergebnisse']},
                                 ereignisse=len(events), nicht_erreichbar=bool(unreachable),
                                 anmeldung=(login or {}).get('art'), ohne_kennwort_gemerkt=bool(
                                     share_autoconnect.failure_for(nas + 'keys', 'K:')),
                                 ende={key: events[-1].get(key) for key in ('geprueft', 'nicht_verbunden', 'zuordnungen')})
        expected = {'W:': 'verbunden', 'M:': 'verbunden', 'Q:': 'verbunden', 'P:': 'verbunden',
                    'X:': 'fehlgeschlagen', 'L:': 'fehlgeschlagen', 'K:': 'ohne_kennwort', 'S:': 'verbunden'}
        problems = []
        if results != expected:
            problems.append(f'Ziele: {results}')
        # Runde nach 0461b (9): mit Kennwort der App Weg „app“ (Benutzer und Kennwort des Kontos); ohne
        # Kennwort der App Weg „windows“ (ohne Benutzer, ohne Kennwort, nicht interaktiv).
        calls = {letter: (user, password) for letter, user, password in values['erzeugt']['aufrufe']}
        wege = values['erzeugt']['wege']
        if any(calls.get(letter) != ('synthetic-a', True) or wege.get(letter) != 'app'
               for letter in ('W:', 'M:', 'Q:', 'P:', 'X:', 'L:')):
            problems.append(f'Mit Kennwort der App: Benutzer und Kennwort des Kontos (Weg app): {calls}, {wege}')
        if any(calls.get(letter) != ('', False) or wege.get(letter) != 'windows' for letter in ('K:', 'S:')):
            problems.append(f'Ohne Kennwort der App: Windows-Anmeldedaten (Weg windows): {calls}, {wege}')
        if values['erzeugt']['ohne_kennwort_gemerkt']:
            problems.append('Lehnt Windows ab, beim Start still: keine Meldung, kein gemerkter Fehlschlag.')
        if not unreachable or values['erzeugt']['anmeldung'] != 'anmeldung' \
                or share_autoconnect.unreachable(nas + 'login', 'L:'):
            problems.append('53 heißt „nicht erreichbar“, 1326 „Anmeldung nötig“ (0461b, 6b).')
        if values['erzeugt']['ende'] != dict(geprueft=len(rows), nicht_verbunden=len(rows) - 1, zuordnungen=3) \
                or len(events) != len(expected) + 1 or events[-1].get('phase') != 'ende':
            problems.append(f'Ereignis: {events[-1]}')
        if problems:
            raise AssertionError('; '.join(problems) + f': {values}')
        return values
    finally:
        _clear_failures(rows)
        share_autoconnect._last_run = previous
