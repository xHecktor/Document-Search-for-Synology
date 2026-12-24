"""Synthetic acceptance exercises for the reorganised NAS settings."""
from .ui.main.search_words import word_links
from dataclasses import replace
from io import BytesIO
from threading import Event

from .config.accounts import Account, NAS_FIELDS
from .config.nas_devices import apply_device_settings, groups
from .config.settings import Config


def nas_settings_step():
    from .ui.settings_nas import detect_portals
    from .ui.kit import tokens

    first = Config(dsm_url='https://nas.example.invalid:5001', username='synthetic-a').with_account_settings()
    second = Account.from_config(replace(first, username='synthetic-b'))
    third = Account.from_config(replace(first, dsm_url='https://other.example.invalid', username='synthetic-c'))
    config = replace(first, accounts=(*first.accounts, second, third))

    def opener(request, timeout):
        response = BytesIO(b'<title>Synology Drive</title>' if request.full_url.endswith('/drive') else b'<title>DSM</title>')
        response.geturl = lambda: request.full_url
        return response

    detected = detect_portals(first.dsm_url, {}, cancelled=Event(), opener=opener)
    if detected != {'drive': ('alias', 'https://nas.example.invalid/drive')}:
        raise AssertionError('Die Erkennung muss die Anwendung am Alias bestätigen.')
    values = {key: getattr(first, key) for key in NAS_FIELDS}
    values.update(drive_web_url='https://drive.example.invalid', drive_web_access='domain',
                  ca_bundle='synthetisch.pem', dsm_url='https://nas.example.invalid:5443')
    changed = apply_device_settings(config, {first.dsm_url: values})
    loaded = Config.from_settings(changed.to_settings())
    peers = groups(loaded)[values['dsm_url']]
    if {peer.id for peer in peers} != {first.account_id, second.id} or any(
            peer.drive_web_url != values['drive_web_url'] or peer.ca_bundle != values['ca_bundle'] for peer in peers):
        raise AssertionError('Gemeinsame NAS-Einstellungen müssen alle Konten erreichen und ihre Ablage erhalten.')
    if loaded.for_account(third.id).drive_web_url or len(groups(loaded)) != 2:
        raise AssertionError('Die zweite NAS darf die Adressen der ersten nicht übernehmen.')
    from .ui.dialogs import SettingsDialog
    dialog = SettingsDialog(config)
    try:
        dialog.tabs.set_page('accounts')
        table = dialog.account_settings.table
        expected_height = (max(tokens.HEIGHT_ROW, table.horizontalHeader().sizeHint().height())
                           + table.rowCount() * table.verticalHeader().defaultSectionSize()
                           + 2 * table.frameWidth())
        if table.horizontalScrollBar().maximum() > 0:
            expected_height += table.horizontalScrollBar().sizeHint().height()
        if table.height() != expected_height:
            raise AssertionError('Die NAS-Kontentabelle muss so hoch wie ihre Zeilen sein.')
    finally:
        dialog.close()
        dialog.deleteLater()
    return {'nas': 2, 'geteilte_konten': len(peers), 'alias_erkannt': True,
            'ueberschreiben_erhalten': True, 'kontentabelle_hoehe': expected_height}


def storage_accounts_step():
    from threading import Event
    from types import SimpleNamespace
    from unittest.mock import Mock

    from .drive.account_bindings import Bindings
    from .drive.paths import PathMapping
    from .ui.dialogs import SettingsDialog

    primary = Config(dsm_url='https://nas.example.invalid', username='synthetic-a',
                     local_mappings=(PathMapping('/Docs', 'C:/Synthetic'),)).with_account_settings()
    peer = Account.from_config(replace(primary, username='synthetic-b', local_mappings=()))
    config = replace(primary, accounts=(*primary.accounts, peer))
    dialog = SettingsDialog(config)
    try:
        dialog.tabs.set_page('storage')
        controls = dialog.storage_accounts
        if controls.identifier != primary.account_id or dialog.mappings.rowCount() != 1:
            raise AssertionError('Speicherorte müssen beim aktiven Konto öffnen.')
        layout = controls.access.parentWidget().layout()
        if layout.indexOf(controls.access) >= layout.indexOf(controls.mappings_card):
            raise AssertionError('„Windows-Anmeldungen“ müssen über den Zuordnungen stehen (0451d).')
        if ' · nas.example.invalid' not in controls.choice.currentText() or controls.choice.itemIcon(0).isNull():
            raise AssertionError('Die Kontoauswahl muss Name, NAS und Kontofarbe anzeigen.')
        table = controls.access_table
        if table.item(0, 0).text() != 'Synology Drive Client' or table.item(0, 1).text() != '–':
            raise AssertionError('Ohne Erkennung gibt es keine Drive-Bindung.')
        bound = replace(primary.accounts[0], smb_mappings=(PathMapping('/Docs', '//nas/docs'),))
        controls.reload(replace(config, accounts=(bound, peer), smb_mappings=bound.smb_mappings))
        controls.select_account(peer.id)
        if controls.mappings_card.isHidden() or dialog.mappings.rowCount():
            raise AssertionError('Gespeicherte Zuordnungen eines anderen Kontos dürfen den Zugriff nicht belegen.')
        from .drive.windows_shares import Connection
        dialog.windows_connections = (Connection('\\\\nas.example\\docs', 'X:'), Connection('\\\\192.0.2.5\\home', 'Y:'))
        controls.set_smb_owners({'nas.example': primary.account_id, '192.0.2.5': peer.id})
        controls.set_windows_bindings(Bindings('synthetic-a', {'nas.example': 'MicrosoftAccount\\x'},
                                               known_servers=frozenset({'nas.example', '192.0.2.5', 'nas-alias'})))
        # Runde nach 0460g (5d): „Abmelden …“ unter der Liste, frei bei gewählter Anmeldung.
        # Task 43 D2a: the button as key, "free" in the interface language.
        from .ui.settings_storage_accounts import StorageAccountsTexts
        rows = {table.item(row, 0).text(): (table.item(row, 1).text(), table.item(row, 2).text(),
                                            'logout' if controls.access_buttons_for(row).get('logout') else '')
                for row in range(table.rowCount())}
        if (rows.get('\\\\nas.example') != (primary.accounts[0].name, 'X:', 'logout')
                or rows.get('\\\\192.0.2.5') != (peer.name, 'Y:', 'logout')
                or rows.get('\\\\nas-alias', ('',))[0] != StorageAccountsTexts.tr("free")
                or rows.get('Synology Drive Client', ('',))[0] != primary.accounts[0].name):
            raise AssertionError(f'Windows-Anmeldungen zeigen Wege und Konten falsch: {rows}')
        from PySide6.QtCore import Qt
        from .ui.mapping_dialog import MappingDialog

        controller = Mock()
        for account, share in ((peer, '/Peer'), (primary.accounts[0], '/Docs')):
            controls.select_account(account.id)
            controller.config = config.for_account(account.id)
            controller.window.service.locations.return_value = [{'path': '/Wrong account'}]
            controller.service = SimpleNamespace(
                locations=lambda event: [{'path': share}],
                folders=lambda path, event, offset: {'folders': [{'path': path + '/Child'}]})
            tasks = []

            def queue(kind, operation, receiver):
                identifier = len(tasks) + 1
                tasks.append((receiver, identifier, kind, operation(Event())))
                return identifier

            controller.run.side_effect = queue
            dialog.storage_controller = controller
            wizard = MappingDialog(dialog)
            try:
                tree = wizard.tree
                tree.load_roots()
                receiver, *result = tasks[-1]
                receiver.completed(*result)
                item = tree.find_path(share)
                if item is None or tree.find_path('/Wrong account') is not None:
                    raise AssertionError('Der NAS-Ordnerbaum muss dem gewählten Konto folgen.')
                tree.expand(item)
                receiver, *result = tasks[-1]
                receiver.completed(*result)
                if tree.find_path(share + '/Child') is None:
                    raise AssertionError('Unterordner müssen ebenfalls vom gewählten Konto stammen.')
                option = wizard.kind.model().item(wizard.kind.findData('Lokal'))
                if account.id == peer.id and (option.isEnabled() or wizard.kind.currentData() != 'SMB'
                                             or 'synthetic-a' not in option.data(Qt.ItemDataRole.ToolTipRole)):
                    raise AssertionError('Fremde Drive-Bindung muss SMB vorauswählen und Drive sperren.')
                if account.id != peer.id and not option.isEnabled():
                    raise AssertionError('Das gebundene Konto muss Synology Drive weiter wählen können.')
            finally:
                wizard.reject()
                wizard.deleteLater()
        controls.select_account(primary.account_id)
        names = [controls.access_table.item(row, 1).text() for row in range(controls.access_table.rowCount())]
        if peer.name not in names or controls.mappings_card.title_label.text() != StorageAccountsTexts.tr("Assignments of %1").replace(
                '%1', primary.accounts[0].name):
            raise AssertionError('Der zweite Servername muss dem zweiten Konto zugeordnet sein.')
        controls.reload(config)
        controls.select_account(peer.id)
        dialog.add_mapping('/Peer', 'C:/Synthetic-peer', 'Lokal')
        draft = dialog.collect()
        if draft.account_id != primary.account_id or draft.local_mappings != primary.local_mappings:
            raise AssertionError('Die Speicherauswahl darf das aktive Suchkonto nicht ändern.')
        if draft.for_account(peer.id).local_mappings != (PathMapping('/Peer', 'C:/Synthetic-peer'),):
            raise AssertionError('Die neue Zuordnung wurde nicht beim gewählten Konto gespeichert.')
    finally:
        dialog.close()
        dialog.deleteLater()
    return {'konten': 2, 'getrennte_zuordnungen': True, 'https_hinweis': True,
            'konto_ordnerbaum': True, 'fremde_drive_bindung': True, 'windows_zugang': True}


def startup_accounts_step():
    from threading import Event
    from unittest.mock import Mock

    from .errors import AuthenticationError, SessionExpired
    from .search.service import DocumentService
    from .testlauf_0440 import _SyntheticCredentials

    def service(user, *, disabled=False, password=None):
        application = DocumentService(Config(dsm_url='https://nas.example.invalid', username=user,
                                             account_disabled=disabled), store=_SyntheticCredentials())
        application.vault().remember_password(password)
        application.check_session = Mock(side_effect=SessionExpired())
        application.login = Mock(return_value=True)
        return application

    cancelled = Event()
    ready = service('synthetic-a', password='example-password')
    rejected = service('synthetic-b', password='example-password')
    rejected.login.side_effect = AuthenticationError(400)
    unset = service('synthetic-c')
    disabled = service('synthetic-d', disabled=True, password='example-password')
    if not ready.startup_session(cancelled) or ready.login.call_count != 1:
        raise AssertionError('Ein aktives Konto mit Kennwort muss sich im Hintergrund anmelden.')
    rejected.startup_session(cancelled)
    rejected.startup_session(cancelled)
    if rejected.login.call_count != 1 or rejected.sessions().state != 'password_rejected':
        raise AssertionError('Ein abgelehntes Kennwort muss ohne automatischen Wiederholversuch sichtbar sein.')
    if unset.startup_session(cancelled) or unset.login.called or unset.sessions().state != 'signed_out':
        raise AssertionError('Ohne Kennwort soll kein automatischer Anmeldeversuch stattfinden.')
    if disabled.startup_session(cancelled) or disabled.check_session.called:
        raise AssertionError('Deaktivierte Konten müssen beim Start ruhen.')
    return {'konten': 4, 'keine_wiederholung': True, 'deaktiviert_ohne_abruf': True}


class UnsavedStore:
    """Einstellungsspeicher des Fensters, der nicht schreibt (``konto_hinzufuegen``).

    Runde A, Punkt 4: früher ``Mock(wraps=store)``. Dessen ``path`` war ein Mock; lief während des
    Schritts der Vorbau des PDF-Prüfdialogs (``main_window.py``, 11 s nach dem ersten Bild), warf
    ``tools.prepare_pdf_audit`` bei ``path.parent / 'pdf-audit.sqlite'`` einen ``TypeError``. Alles außer
    ``save`` geht unverändert an den echten Speicher."""

    def __init__(self, store):
        self.store = store
        self.saved = []

    def save(self, *args, **kwargs):
        self.saved.append(args)

    def __getattr__(self, name):
        return getattr(self.store, name)


def add_account_step(runner):
    from .errors import AuthenticationError
    from .search.service import DocumentService
    from .testlauf_0440 import _SyntheticCredentials
    from .ui.add_account import AddAccountDialog

    window = runner.window
    runtime = window._runtime
    previous_config, factory, store = runtime.config, runtime.service_factory, runtime.settings_store
    previous_service = runtime.service
    previous_accounts = runtime.account_services.copy()
    if not previous_config.account_id:
        runner.active['uebersprungen'] = True
        runner.extra['grund'] = 'Aktives NAS-Konto für den synthetischen Zusatzdialog erforderlich.'
        return
    state = {'calls': 0}

    def rejecting(config):
        service = DocumentService(config, store=_SyntheticCredentials())

        def login(*args, **kwargs):
            state['calls'] += 1
            raise AuthenticationError(400)

        service.login = login
        return service

    runtime.service_factory = rejecting
    runtime.settings_store = UnsavedStore(store)
    wizard = AddAccountDialog(window.account_controls)
    wizard.mode.set_value('existing')
    wizard.user.setText('synthetic-0441')
    wizard.next()
    wizard.credentials.password.setText('synthetic-password')
    wizard.start_login(True)

    def ready():
        if wizard.pending is not None:
            return False
        try:
            account = next((item for item in runtime.config.accounts if item.id == wizard.identifier), None)
            if account is None or wizard.steps.state(1) != 'warnung' or state['calls'] != 1:
                raise AssertionError('Das Konto muss nach abgelehnter Anmeldung erhalten bleiben.')
            if runtime.config.account_id != previous_config.account_id:
                raise AssertionError('Das aktive Suchkonto wurde durch den Assistenten gewechselt.')
            runner.extra.update(konto_gespeichert=True, anmeldung='fehlgeschlagen', suchkonto_erhalten=True)
        finally:
            wizard.reject()
            wizard.deleteLater()
            runtime.settings_store, runtime.service_factory = store, factory
            runtime.config, runtime.service = previous_config, previous_service
            runtime.service.config = previous_config
            runtime.account_services = previous_accounts
            window.account_controls.refresh()
        return True

    runner.wait_for(ready, 20)


def setup_overview_step(runner):
    from .ui.setup_overview import SetupOverview

    window = runner.window
    key = 'setup/completed'
    saved = window.layout_settings.value(key)
    config = window.config
    if not config.account_id:
        runner.active['uebersprungen'] = True
        runner.extra['grund'] = 'Ein eingerichtetes NAS-Konto ist erforderlich.'
        return
    window.layout_settings.setValue(key, True)
    dialog = None
    try:
        dialog = window.open_setup_assistant()
        if not isinstance(dialog, SetupOverview):
            raise AssertionError('Eine fertige Einrichtung muss die schreibgeschützte Übersicht öffnen.')
        dialog.select(0)
        dialog.select(4)
        if hasattr(dialog, 'username') or hasattr(dialog, 'url') or not dialog.check_button.isEnabled():
            raise AssertionError('Die Übersicht bietet eine Prüfung, aber keine Eingaben für bestehende Konten.')
        dialog.close()
        if window.config != config:
            raise AssertionError('Die Übersicht hat die Kontoeinstellungen überschrieben.')
        runner.extra.update(uebersicht=True, kontoeinstellungen_erhalten=True)
    finally:
        if dialog is not None:
            dialog.close()
        if saved is None:
            window.layout_settings.remove(key)
        else:
            window.layout_settings.setValue(key, saved)


def account_layout_step(runner):
    from PySide6.QtWidgets import QApplication

    from .ui.settings_pages import PAGE_KEYS

    window = runner.window
    if list(PAGE_KEYS[:4]) != ['general', 'connection', 'accounts', 'storage']:
        raise AssertionError('Die ersten Einstellungen müssen Verbindung, Konten und Speicherorte sein.')
    previous_size = window.size()
    try:
        window.resize(760, max(560, window.height()))
        QApplication.processEvents()
        widgets = (window.transfers.button, window.network_location.button, window.account_controls.button)
        rects = [widget.geometry() for widget in widgets]
        if window.connection_button.isVisible() or any(not widget.isVisible() for widget in widgets):
            raise AssertionError('In der Statuszeile muss ein einziger Kontoknopf neben Downloads stehen.')
        if any(first.right() >= second.left() for first, second in zip(rects, rects[1:])) or not all(widget.parentWidget().rect().contains(rect)
                                                    for widget, rect in zip(widgets, rects)):
            raise AssertionError('Bei 760 Pixeln überlappen oder fehlen Bedienelemente.')
        location = window.network_location
        location.populate_menu()
        if [action.text() for action in location.menu.actions() if action.text()] != [
                'Netzlage neu messen', 'Größengrenzen …', 'Verbindung konfigurieren …']:
            raise AssertionError('Im Netzlage-Menü fehlen Aktionen.')
        menu = window.account_controls.menu
        window.account_controls.populate(menu)
        from PySide6.QtWidgets import QWidgetAction
        from .ui.kit import CheckBox, StatusLine, tokens

        actions = menu.actions()
        widgets_in_menu = [action.defaultWidget() for action in actions if isinstance(action, QWidgetAction)]
        headings = [line for widget in widgets_in_menu for line in widget.findChildren(StatusLine)]
        widths = [candidate.sizeHint().width() for candidate in (menu, location.menu)]
        net_headings = [line for action in location.menu.actions() if isinstance(action, QWidgetAction)
                        for line in action.defaultWidget().findChildren(StatusLine)]
        if min(widths) < tokens.MENU_INFO_WIDTH or any(
                title.detail.minimumWidth() < title.detail.fontMetrics().horizontalAdvance(title.detail.text())
                for title in (*headings, *net_headings)):
            raise AssertionError('Beide Menüs müssen die Kopfangabe vollständig anzeigen.')
        if any(action.menu() for action in actions) or len(headings) != len(window.config.with_account_settings().accounts):
            raise AssertionError('Das Kontomenü benötigt eine Überschrift je Konto ohne Untermenüs.')
        if any(not heading.detail.text().startswith('· ') or '<span' in heading.detail.text()
               or heading.detail_tone != heading.state for heading in headings):
            raise AssertionError('Das Kontomenü muss den Zustand als schlichten Text in Zustandsfarbe anzeigen.')
        if not any(isinstance(widget, CheckBox) for widget in widgets_in_menu):
            raise AssertionError('Im Kontomenü fehlt das sichtbare Kästchen für die Kontensuche.')
        runner.extra.update(seiten=['Verbindung', 'Konten', 'Speicherorte'], breite_px=window.width(),
                            statusleiste_ohne_ueberlappung=True, konto_ueberschriften=len(headings), menuebreiten=widths)
    finally:
        window.resize(previous_size)


#: Sections of the result filter sidebar by attribute name; the order check needs no captions.
SIDEBAR_SECTIONS = ('related_section', 'types_section', 'storage_section', 'source_section', 'spelling_section',
                    'account_section', 'photos_section', 'availability_section', 'extra')


def section_key(panel, section):
    """The attribute name of a sidebar section, or its caption for an unknown section."""
    return next((name for name in SIDEBAR_SECTIONS if getattr(panel, name, None) is section),
                section.title_label.text())


def sidebar_headings(panel):
    from PySide6.QtCore import QPoint
    from .ui.kit import Section

    layout = panel.body_widget.layout()
    sections = [panel.related_section, *(layout.itemAt(i).widget() for i in range(layout.count()))]
    return [{'titel': section.title_label.text(), 'abschnitt': section_key(panel, section),
             'oben_px': section.mapTo(panel, QPoint()).y()}
            for section in sections if isinstance(section, Section) and section.isVisibleTo(panel)]


class SidebarPages:
    def __init__(self, window):
        self.window = window
        self.generation = None
        self.pages = []

    def appended(self):
        from PySide6.QtCore import QTimer

        window = self.window
        if window.search_state.active is None:
            return
        generation = window.query_generation
        if self.generation is None:
            self.generation = generation
        if self.generation == generation:
            batch = len(window.model.rows)
            QTimer.singleShot(0, window.filters, lambda: self.record(generation, batch))

    def record(self, generation, batch):
        window = self.window
        if generation != window.query_generation or not getattr(window, 'testlauf_active', False):
            return
        self.pages.append({'zeilen': batch, 'kopfzeilen': sidebar_headings(window.filters)})


def filtered_preview_batch_step(runner):
    from unittest.mock import patch

    from .search.models import SearchHit
    from .search.result_filters import ResultFilters
    from .ui.batch_actions import BatchActions

    window = runner.window
    pdf = SearchHit('Test.pdf', '/Test.pdf', '', False, 'pdf')
    jpg = SearchHit('Test.jpg', '/Test.jpg', '', False, 'jpg')
    model, panel = window.model, window.filters
    saved_rows, saved_filters, predicate = model.rows[:], panel.values(), window.proxy.nas_predicate
    batch = window.batch
    if batch.active:
        raise AssertionError('Es läuft bereits eine Vorschau-Stapelaktion.')
    try:
        window.proxy.set_nas_predicate(None)
        model.clear()
        model.append_rows(((pdf, None), (jpg, None)))
        panel.restore(ResultFilters(extensions='pdf'))
        window.commit_filters()
        with (patch.object(BatchActions, 'complete_search', return_value=False),
              patch.object(batch, 'run') as submit,
              patch('document_search.ui.message_dialog.MessageDialog') as dialog,
              patch('document_search.ui.batch_actions.prepare') as prepare):
            batch.start('preview', all_results=True)
            dialog.assert_not_called()
            submit.assert_called_once()
            kind, operation = submit.call_args.args
            if kind != 'batch_prepare':
                raise AssertionError('Die sichtbaren Treffer müssen sofort zur Vorschau vorbereitet werden.')
            operation(None, None)
            prepare.assert_called_once_with(window.service, (pdf,), 'preview', None, None)
    finally:
        batch.invalidate()
        model.clear()
        model.append_rows(saved_rows)
        window.proxy.set_nas_predicate(predicate)
        panel.restore(saved_filters)
        window.commit_filters()
    runner.extra.update(sichtbare_treffer=1, rueckfrage=False)


def result_filter_sidebar_step():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from PySide6.QtCore import QPoint, QSettings
    from PySide6.QtWidgets import QApplication

    from .search.facets import counts
    from .search.models import SearchHit
    from .search.result_filters import ResultFilters
    from .ui.kit import ScrollPane, Section, tokens
    from .ui.result_filter_panel import ResultFilterPanel

    first = Account.from_config(Config(dsm_url='https://one.invalid', username='example-a'))
    second = Account.from_config(Config(dsm_url='https://two.invalid', username='example-b'))
    with TemporaryDirectory() as directory:
        settings = QSettings(str(Path(directory) / 'layout.ini'), QSettings.Format.IniFormat)
        panel = ResultFilterPanel(None, layout_settings=settings)
        area = ScrollPane()
        area.setWidgetResizable(True)
        area.setWidget(panel)
        area.resize(350, 260)
        area.show()
        try:
            QApplication.processEvents()
            if sidebar_headings(panel) or panel.empty_hint.isHidden():
                raise AssertionError('Vor der ersten Suche müssen die leeren Abschnitte ausgeblendet sein.')
            if panel.text.mapTo(panel, QPoint()).y() != panel.pane_header.height() + tokens.SPACE_M:
                raise AssertionError('Das Suchfeld muss direkt unter dem oberen Abstand stehen.')
            if panel.empty_hint.mapTo(panel, QPoint()).y() > panel.text.geometry().bottom() + 3 * tokens.SPACE_L:
                raise AssertionError('Der Start-Hinweis muss direkt unter dem Suchfeld stehen.')
            sections = [panel.body_widget.layout().itemAt(i).widget()
                        for i in range(panel.body_widget.layout().count())]
            order = [section_key(panel, widget) for widget in sections if isinstance(widget, Section)]
            # Abnahme S-e, Punkt 7: ein Abschnitt „Schreibweise“ für Dateiname und Inhalt.
            if order != ['types_section', 'storage_section', 'source_section', 'spelling_section', 'account_section',
                         'photos_section', 'availability_section', 'extra']:
                raise AssertionError('Die Trefferfilter stehen in der falschen Reihenfolge.')
            order.remove('spelling_section')  # nur bei einer Suche nach Schreibweisen sichtbar (S-d, S-e)
            if not panel.types_section.expanded or not panel.storage_section.expanded or panel.source_section.expanded:
                raise AssertionError('Die Einklappvorgaben der Trefferfilter stimmen nicht.')
            panel.types_section.set_expanded(False)
            if settings.value('result_filters/types/expanded', True, type=bool):
                raise AssertionError('Der Einklappzustand wurde nicht gespeichert.')
            panel.set_accounts((first, second))
            panel.set_search_accounts((first.id,))
            if not panel.account_section.isHidden():
                raise AssertionError('Konten dürfen bei einer Einzelkontensuche nicht erscheinen.')
            panel.set_search_accounts((first.id, second.id))
            if panel.account_section.isHidden():
                raise AssertionError('Die Mehrkontensuche muss Kontenfilter anbieten.')
            panel.restore(ResultFilters.from_dict({'match_source': 'content'}))
            panel.match_source.checkboxes['name'].click()
            panel.account_choice.checkboxes[first.id].click()
            expected = {'content', 'name'}
            if set(panel.values().match_source) != expected or panel.values().account_id != first.id:
                raise AssertionError('Trefferquellen oder Konten wurden nicht angewählt.')
            if panel.reset_button.isHidden() or panel.chips.count() != 3:
                raise AssertionError('Der Kopf muss die Anzahl aktiver Filter anzeigen.')
            panel.reset_button.click()
            if not panel.reset_button.isHidden() or panel.values().match_source != 'all' or panel.values().account_id:
                raise AssertionError('Zurücksetzen muss alle sichtbaren Filter löschen.')
            outer = panel.layout()
            if outer.itemAt(1).spacerItem().sizeHint().height() != tokens.SPACE_M or not panel.search_divider.flat:
                raise AssertionError('Abstand oder Trennlinie am Suchfeld fehlt.')
            first_hit = SearchHit('Foto.jpg', '/Fotos/Album/Foto.jpg', '', False, 'jpg',
                                  from_photos=True, photo_tags=('Erstes Tag',), photo_people=('Mara', 'Tom'))
            later_hit = SearchHit('Text.pdf', '/Dokumente/Text.pdf', '', False, 'pdf')
            panel.types_section.set_expanded(True)
            panel.set_photos_present(True, 1)
            snapshots = []
            for batch, hits in enumerate(((first_hit,), (first_hit, later_hit), (later_hit,)), 1):
                panel.set_facets(counts(tuple((hit, None) for hit in hits), panel.current))
                panel.present_empty(len(hits), searched=True)
                QApplication.processEvents()
                snapshots.append({'batch': batch, 'kopfzeilen': sidebar_headings(panel)})
                if batch == 1:
                    from PySide6.QtCore import Qt
                    # Runde A (7a): Gruppen entstehen beim ersten Aufklappen von „Photos“.
                    panel.photos_section.set_expanded(True)
                    QApplication.processEvents()
                    group, choices = panel.photo_facets['photo_people']
                    if group.parentWidget().parentWidget() is not panel.photo_groups:
                        raise AssertionError('Personen müssen als Gruppenzeile im Photos-Abschnitt liegen.')
                    group.set_expanded(True)
                    if group.count.text() != '2' or panel.photos_section.summary_label.isHidden():
                        raise AssertionError('Photos-Zähler müssen auch aufgeklappt sichtbar bleiben.')
                    choices.checkboxes['Mara'].click()
                    if group.checkbox.checkState() != Qt.CheckState.PartiallyChecked:
                        raise AssertionError('Eine ausgewählte Person muss als Teilzustand erscheinen.')
                    group.checkbox.click()
                    if set(panel.values().photo_people) != {'Mara', 'Tom'}:
                        raise AssertionError('Der Teilzustand muss alle Personen auswählen.')
                    group.checkbox.click()
                    if panel.values().photo_people:
                        raise AssertionError('Erneuter Klick muss die Auswahl leeren.')
                    panel.restore(ResultFilters())
                    panel.photos_section.set_expanded(False)
                if batch == 1:
                    area.verticalScrollBar().setValue(50)
                    position = area.verticalScrollBar().value()
                else:
                    if area.verticalScrollBar().value() != position:
                        raise AssertionError('Nachladen verändert die Bildlaufposition.')
            for snapshot in snapshots:
                headings = snapshot['kopfzeilen']
                captions = [heading['abschnitt'] for heading in headings]
                positions = [heading['oben_px'] for heading in headings]
                if captions != order or positions != sorted(set(positions)):
                    raise AssertionError('Ein Filterabschnitt ist nach dem ersten Batch verschwunden oder gesprungen.')
            categories = panel.categories
            plain = [key for key, row in categories.rows.items() if not row.checkbox.emphasis]
            subtypes = [key for group in panel.extension_groups.values() for key, row in group.rows.items()
                        if row.checkbox.emphasis]
            if plain or subtypes or not categories.rows or not any(group.rows for group in panel.extension_groups.values()):
                raise AssertionError(f'Dateityp-Gruppen halbfett, Untertypen normal (normal: {plain}, halbfett: {subtypes}).')
            if categories.layout.indexOf(categories.entries['images']) >= categories.layout.indexOf(categories.entries['documents']):
                raise AssertionError('Neue Filterzeilen müssen unter den bestehenden Zeilen erscheinen.')
            if categories.numbers['images'].text() != '0':
                raise AssertionError('Eine vorhandene Filterzeile muss bei null Treffern sichtbar bleiben.')
            from .drive.api import to_hit
            universal = replace(later_hit, metadata=(('Besitzer', 'example-a'),))
            drive = to_hit({'type': 'file', 'name': 'Drive.pdf', 'file_id': 'probe',
                            'display_path': '/Team/Drive.pdf', 'team_folder_id': 5,
                            'owner': {'name': 'example-a', 'display_name': 'Beispiel A'}})
            other = replace(universal, metadata=(('Besitzer', 'example-b'),))
            owner_rows = tuple((hit, None) for hit in (universal, drive, other, first_hit))
            panel.set_facets(counts(owner_rows, panel.current))
            if panel.owner_choices.isHidden() or panel.owner_choices.numbers['example-a'].text() != '2':
                raise AssertionError('Drive und Universal Search müssen denselben Besitzer zusammenfassen.')
            panel.owner_choices.checkboxes['example-a'].click()
            if (sum(panel.current.matches(hit, route) for hit, route in owner_rows) != 2
                    or panel.owner_choices.checkboxes['example-a'].toolTip() != 'Beispiel A'):
                raise AssertionError('Die Besitzer-Auswahl muss nach Benutzername filtern und den Anzeigenamen nennen.')
            panel.restore(ResultFilters())
            labelled = replace(drive, labels=('probe',))
            unknown = replace(drive, labels=('unbekannt',))
            label_rows = ((labelled, None), (unknown, None), (universal, None))
            panel.set_drive_label_catalog({'probe': {'name': 'Probe', 'color': 'navy'}})
            panel.set_facets(counts(label_rows, panel.current))
            choices = panel.drive_label_choices
            from .ui.result_facet_view import ResultFacetTexts
            from .ui.result_filter_labels import fill
            if choices.isHidden() or choices.checkboxes['unbekannt'].text() != fill(ResultFacetTexts.tr('Label %1'), 'unbekannt'):
                raise AssertionError('Nicht aufgelöste Kennzeichnungen müssen auswählbar und benannt sein.')
            if choices.checkboxes['probe'].text() != 'Probe' or choices.checkboxes['probe'].icon().isNull():
                raise AssertionError('Die Kennzeichnung muss Namen und Farbpunkt anzeigen.')
            choices.checkboxes['probe'].click()
            if sum(panel.current.matches(hit, route) for hit, route in label_rows) != 1:
                raise AssertionError('Eine Kennzeichnung muss die Trefferliste einschränken.')
            choices.checkboxes['unbekannt'].click()
            if sum(panel.current.matches(hit, route) for hit, route in label_rows) != 2:
                raise AssertionError('Mehrere Kennzeichnungen sind als ODER verknüpft.')


        finally:
            area.close()
            area.deleteLater()
    return {'reihenfolge': order, 'einklappen_gespeichert': True, 'quellen_und_konten': True,
            'dateityp_gruppen_halbfett': True,
            'zuruecksetzen_im_kopf': True, 'abstand_px': tokens.SPACE_M,
            'seitenleisten_seiten': snapshots, 'besitzer_zusammengefasst': True, 'kennzeichnungen_oder': True}


def spelling_notice_step():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace

    from .search.nas_query import NasQuery
    from .search.related_terms import TermsStore
    from .search.spelling_correction import word_check
    from .ui.kit import ChoiceLink
    from .ui.main.related_flow import RelatedControls, RelatedFlow
    from .ui.main.state import SearchProgress
    from .ui.related_terms_panel import RelatedTermsPanel
    from .ui.search_bar import SearchBar

    with TemporaryDirectory() as folder:
        store = TermsStore(Path(folder) / 'begriffe.json')
        bar = SearchBar(Config(), window_width=1024)
        bar.layout().addWidget(bar.spelling_notice)
        panel = RelatedTermsPanel(bar)  # Teil M3: mit Elternteil, kein fremdes Fenster
        # Runde nach 0460g (3): Menüwahl sucht nur nach einer Suche mit gleichem Text; die lief hier schon.
        searched = SimpleNamespace(active=SimpleNamespace(query=SimpleNamespace(text='qy zor reifn rechung')))
        controls = RelatedControls(panel, bar, bar.few_notice, None, None, searched,
                                   bar.search_input, bar.spelling_notice)
        # Runde K: eigener Aufgabenbus statt ``None`` (``pause_warm_up`` liest ``tasks.closing``).
        from PySide6.QtCore import QThreadPool

        from .ui.main.tasks import TaskBus

        flow = RelatedFlow(SimpleNamespace(related=store), TaskBus(QThreadPool(panel)), controls, SearchProgress())
        flow.preview_timer.timeout.disconnect()
        events = []
        flow.spelling_search_requested.connect(lambda: events.append(bar.search_input.text()))

        query = 'qy zor reifn rechung'
        rows = ((7, 12, ('Reifen', 'reifen', 'Reif')), (13, 20, ('Rechnung',)))

        def links():
            bar.search_input.setText(query)
            flow.spelling_result = (query, rows)
            flow.show_spelling()
            return word_links(bar)

        def choose(link, state):
            # Teil M2 (Entwurf suchwoerter-0452): Haken im Menü je Wort, Suche beim Schließen.
            link.menu_requested.emit()
            link.menu.aboutToShow.emit()
            link.menu.set_state(state)
            link.menu.aboutToHide.emit()

        try:
            # Teil R7 (Entwurf 0452c): alle Wörter in der Zeile, Tippfehler mit Wahl als „typo“.
            words = links()
            typos = [word for word in words if word.kind == 'typo']
            if [word.text_value() for word in typos] != ['reifn', 'rechung']:
                raise AssertionError(f'Die Zeile muss beide Tippfehler markieren: '
                                     f'{[(word.text_value(), word.kind) for word in words]}')
            # Teil S-b (0452e D): Wahl unter „Gemeint“ ersetzt im Feld, „reifn“ wird mitgesucht (an).
            link = typos[0]
            link.menu_requested.emit()
            link.menu.aboutToShow.emit()
            link.menu._select(link.menu._checks['meant:Reifen'])
            link.menu.aboutToHide.emit()
            text = bar.search_input.text().strip()
            if text != 'qy zor Reifen rechung':
                raise AssertionError(f'Wahl „Reifen“ ersetzt im Feld: {text!r}')
            searched = NasQuery(text=text, word_terms=bar.word_terms[1] if bar.word_terms[0] == text else ()).search_text
            flow.meant_state()['as_typed'].clear()
            flow.meant_state()['replaced'].clear()  # neue Eingabe: nichts gilt mehr als entschieden
            bar.word_terms, bar.word_info = ('', ()), ('', {})
            words = [word for word in links() if word.kind == 'typo']
            choose(words[0], {'own:reifn': True})  # „… als richtig merken“ ist ein Kästchen
            ignored = word_check('reifn', None, Event(), own_words=store.own_words)['candidates']
            if events[:1] != ['qy zor Reifen rechung'] or searched != 'qy zor (Reifen OR reifn) rechung':
                raise AssertionError(f'Auswahl muss die Suche auslösen und das Wort mitsuchen: {events}, {searched}')
            if ignored or 'reifn' not in store.own_words:
                raise AssertionError('Ein eigenes Suchwort darf nicht markiert werden.')
            words = links()
            if any(word.kind == 'typo' and word.text_value() == 'reifn' for word in words):
                raise AssertionError('Ein als richtig gemerktes Wort wird nicht mehr markiert.')
            return {'markierungen': 2, 'nur_vorschlag': 'Reifen', 'beide_suchen': searched,
                    'eigenes_suchwort': True, 'menue_je_wort': True}
        finally:
            flow.preview_timer.stop()
            panel.deleteLater()
            bar.deleteLater()


def spelling_settings_step():
    from types import SimpleNamespace

    from . import external
    from .ui.dialogs import SettingsDialog
    from .ui.kit import Link
    from .ui.photo_map import show_on_map
    from .ui.preview.details import PreviewDetails

    dialog = SettingsDialog(Config(dsm_url='https://nas.example.invalid', username='synthetic'))
    dialog.tabs.set_page('search')
    dialog.spelling_enabled.setChecked(False)
    config = dialog.collect()
    if config.spelling_enabled:
        raise AssertionError('Das Kontrollkästchen muss die Rechtschreibprüfung abschalten.')
    dialog.close()
    dialog.deleteLater()

    from PySide6.QtWidgets import QLabel
    details = PreviewDetails(QLabel())
    called = []
    view = SimpleNamespace(detached=None, focus_coordinates=lambda coordinates: called.append(coordinates))
    window = SimpleNamespace(tiles=SimpleNamespace(photo_map=view),
                             set_result_view=lambda value: called.append(value))
    coordinates = (51.5, 9.5)
    details.show_photos_details((), coordinates=coordinates, map_provider='google',
                                show_on_map=lambda: show_on_map(window, coordinates))
    links = {link.text_value(): link for link in details.widget.findChildren(Link)}
    links['Auf Karte zeigen'].clicked.emit()
    if called != ['map', coordinates]:
        raise AssertionError('„Auf Karte zeigen“ muss auf die Kartenansicht umschalten.')
    from unittest.mock import patch
    with patch.object(external, 'open_url', side_effect=lambda url: called.append(url.toString())):
        links['Im Browser öffnen'].clicked.emit()
    if called[-1] != 'https://www.google.com/maps?q=51.5,9.5':
        raise AssertionError('„Im Browser öffnen“ muss den gewählten Kartendienst verwenden.')
    details.widget.deleteLater()
    return {'rechtschreibung_aus': True, 'kartenansicht': True, 'kartendienst': 'Google Maps'}


def nas_management_step():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import Mock, patch

    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QDialog, QMainWindow

    from .config.settings import SettingsStore
    from .ui.add_account import AddAccountDialog
    from .ui.dialogs import SettingsDialog
    from .ui.kit import DecisionDialog
    from .ui.main.accounts import AccountControls
    from .ui.main.connection import connection_presentation
    from .ui.main.runtime import Runtime

    first = Config(dsm_url='https://first.example.invalid', username='first',
                   network_servers=('first-alias',)).with_account_settings()
    second = Config(dsm_url='https://second.example.invalid', username='second',
                    network_servers=('second-alias',), network_not_this_nas=('rejected-alias',))
    third = replace(second, username='third')
    config = replace(first, accounts=(*first.accounts, Account.from_config(second), Account.from_config(third)))
    with TemporaryDirectory() as folder:
        store = SettingsStore(Path(folder) / 'config.json')
        store.save(config)
        config = store.load()
        if config.for_account(second.account_id).network_servers != ('second-alias',):
            raise AssertionError('Bestätigte Servernamen müssen dem jeweiligen Gerät gehören.')
        window = QMainWindow()
        window._dialogs = SimpleNamespace(pdf_audit_dialog=None)
        window._tasks = SimpleNamespace(action_id=None)
        window.connection = SimpleNamespace(prompt_otp=lambda *_: None,
                                            presentation=connection_presentation('signed_out'))
        window.transfers = SimpleNamespace(busy=False, source_lock=__import__('threading').Lock(),
                                           source_hits={}, manager=Mock())
        window.transfers.manager.snapshots.return_value = ()
        window.search_flow_part = SimpleNamespace(search_running=lambda: False)
        window.tiles = Mock()
        window.network_location = SimpleNamespace(measurements={second.dsm_url: ('probe', 1, None)},
                                                  refresh_button=lambda: None)
        def service_for(item):
            return SimpleNamespace(config=item, vault=lambda: Mock())
        runtime = Runtime(config, store, service_for(config), service_for)
        for identifier in (second.account_id, third.account_id):
            path = store.account_data(config.for_account(identifier))
            path.mkdir(parents=True)
            (path / 'search-history.json').write_text('[]', encoding='utf-8')
        controller = AccountControls.__new__(AccountControls)
        QObject.__init__(controller, window)
        controller.window, controller.runtime = window, runtime
        controller.refresh = lambda: None
        controller.state = lambda account: "Nicht angemeldet"
        window.account_controls = controller
        dialog = SettingsDialog(config, parent=window)
        devices = dialog.nas_devices
        inspected = []
        with patch.object(AddAccountDialog, 'exec', lambda wizard: inspected.append(wizard.mode.value())):
            devices.add_button.click()
        if inspected != ['new']:
            raise AssertionError('Der Assistent muss auf „Neue NAS“ öffnen.')
        devices.select_address(second.dsm_url)
        with patch.object(DecisionDialog, 'exec', return_value=QDialog.DialogCode.Accepted):
            if not controller.remove_nas(second.dsm_url, dialog):
                raise AssertionError('Die zweite NAS konnte nicht entfernt werden.')
        after = store.load()
        if any((Path(folder) / 'accounts' / identifier).exists()
               for identifier in (second.account_id, third.account_id)):
            raise AssertionError('Die Ablagen beider NAS-Konten müssen entfernt werden.')
        if (len(after.accounts) != 1 or after.network_servers != ('first-alias',)
                or 'second-alias' in repr(after.to_settings()) or second.dsm_url in window.network_location.measurements):
            raise AssertionError('Nur Konten, Namen und Messungen der entfernten NAS müssen entfallen.')
        devices.reload(after)
        if devices.remove_button.isEnabled() or 'letzte NAS' not in devices.remove_button.toolTip():
            raise AssertionError('Die letzte NAS darf nicht entfernt werden können.')
        dialog.close()
        window.close()
        dialog.deleteLater()
        window.deleteLater()
    return {'assistent_neue_nas': True, 'entfernte_konten': 2, 'server_je_nas': True,
            'letzte_nas_geschuetzt': True}
