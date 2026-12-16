"""NAS list and editable portal addresses in the connection settings."""
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPSHandler, Request, build_opener
import ssl

from PySide6.QtCore import QObject, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import QAbstractItemView, QTableWidgetItem

from ..api.transport import normalize_url
from ..config.accounts import NAS_FIELDS
from ..config.nas_devices import groups
from ..errors import ConfigurationError, SearchError
from .deferred import submit
from .kit import Button, ButtonRow, Chip, ChipDelegate, Choice, Form, Heading, Hint, MatrixForm, Section, StatusLine, TableWidget, TextField
from .settings_structure import fit_table_rows
from .theme import set_enabled
from .kit.table import CHIPS_ROLE


class NasSettingsTexts(QObject):
    pass


APPLICATIONS = {'drive': ('Synology Drive', 'drive'), 'photos': ('Synology Photos', 'photo'),
                'file_station': ('File Station', 'file')}


def portals():
    return ((NasSettingsTexts.tr("Through DSM"), 'dsm'), (NasSettingsTexts.tr("Alias"), 'alias'),
            (NasSettingsTexts.tr("Own port"), 'port'), (NasSettingsTexts.tr("Own domain"), 'domain'))


# Reachability of a NAS as the list and the status line show it.
REACHABILITY = {
    'reachable': lambda: NasSettingsTexts.tr("Reachable"),
    'unreachable': lambda: NasSettingsTexts.tr("Not reachable"),
    'unchecked': lambda: NasSettingsTexts.tr("Not checked"),
}


def detect_portals(address, current, *, ca_bundle='', timeout=8, cancelled, opener=None):
    dsm = urlsplit(normalize_url(address))
    if opener is None:
        context = ssl.create_default_context(cafile=ca_bundle or None)
        opener = build_opener(HTTPSHandler(context=context)).open
    origin = dsm.netloc
    host = '[' + dsm.hostname + ']' if ':' in dsm.hostname else dsm.hostname
    found = {}
    for key, (application, alias) in APPLICATIONS.items():
        typed = current.get(key)
        candidates = ([typed] if typed and typed[1] else []) + [
            ('alias', urlunsplit(('https', endpoint, '/' + alias, '', '')))
            for endpoint in dict.fromkeys((host, origin))
        ]
        for mode, candidate in dict.fromkeys(candidates):
            if cancelled.is_set():
                return found
            try:
                candidate = normalize_url(candidate)
                with opener(Request(candidate, headers={'Accept': 'text/html'}), timeout=min(timeout, 4)) as reply:
                    if urlsplit(reply.geturl()).hostname != urlsplit(candidate).hostname:
                        continue
                    body = reply.read(64 * 1024).decode('utf-8', errors='replace').casefold()
                    signature = (application.casefold(), 'synology ' + alias, '/webman/3rdparty/' + alias)
                    if any(marker in body for marker in signature):
                        found[key] = mode, candidate
                        break
            except (SearchError, OSError):
                continue
    return found


class NasSettings:
    def __init__(self, dialog, layout, advanced):
        self.dialog = dialog
        self.config = dialog.config
        self.devices = {}
        self.drafts = {}
        self.current = ''
        self.loading = False
        self.reachability = {}
        self.auto_probed = set()
        self.detected = {}
        section = Section(NasSettingsTexts.tr("NAS"))
        layout.insertWidget(0, section)
        self.table = TableWidget(0, 4, fill=1, key='settings-nas')
        self.table.setHorizontalHeaderLabels((NasSettingsTexts.tr("NAS"), NasSettingsTexts.tr("DSM address"), NasSettingsTexts.tr("Accounts"), NasSettingsTexts.tr("Status")))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setItemDelegateForColumn(3, ChipDelegate(self.table))
        section.add(self.table)
        self.controller = getattr(dialog.parentWidget(), 'account_controls', None)
        self.add_button = Button(NasSettingsTexts.tr("+ Add NAS …"))
        self.remove_button = Button(NasSettingsTexts.tr("Remove NAS …"), danger=True)
        self.add_button.clicked.connect(self.add_nas)
        self.remove_button.clicked.connect(self.remove_nas)
        set_enabled(self.add_button, self.controller is not None, NasSettingsTexts.tr("Account management is not available."))
        section.add(ButtonRow([self.add_button, self.remove_button]))
        self.table.currentCellChanged.connect(self.select_row)
        self.table.horizontalScrollBar().rangeChanged.connect(lambda *_: fit_table_rows(self.table, 4))
        details = Section(NasSettingsTexts.tr("NAS"))
        layout.insertWidget(1, details)
        self.details = details
        form = details.add(Form())
        self.status = StatusLine(state='neutral', word=NasSettingsTexts.tr("Not checked yet"))
        form.add_row(NasSettingsTexts.tr("DSM address (HTTPS)"), dialog.url, self.status)
        details.add(dialog.connection_status)
        details.add(Heading(NasSettingsTexts.tr("Web addresses of the applications"), level=2))
        matrix = MatrixForm((NasSettingsTexts.tr("Reachable via"), NasSettingsTexts.tr("Address"), NasSettingsTexts.tr("State")))
        matrix.grid.addWidget(Hint(NasSettingsTexts.tr("Application")), 0, 0, Qt.AlignmentFlag.AlignBottom)
        self.web = {}
        for key, (label, _) in APPLICATIONS.items():
            choice = Choice(portals())
            url = dialog.drive_web_url if key == 'drive' else TextField()
            url.setMinimumWidth(300)
            status = Chip(NasSettingsTexts.tr("Default"), removable=False)
            self.web[key] = choice, url, status
            choices = (choice, url, status)
            matrix.add_row(label, choices)
            choice.currentIndexChanged.connect(
                lambda _, select=choice, entry=url: self.show_dsm_address(select, entry))
            choice.currentIndexChanged.connect(dialog.update_dirty)
            url.textChanged.connect(dialog.update_dirty)
        details.add(matrix)
        self.detect = Button(NasSettingsTexts.tr("Detect automatically"))
        self.detect.clicked.connect(self.probe)
        detection = Form()
        detection.add_row(NasSettingsTexts.tr("Check web addresses"), Hint(NasSettingsTexts.tr("Checks the entered and the usual alias addresses.")),
                          self.detect,
                          help_text=NasSettingsTexts.tr("Own ports and domains are checked when they are entered."))
        details.add(detection)
        details.add(advanced)
        self.reload(dialog.config)
        dialog.url.textChanged.connect(self.update_derived_addresses)
        dialog.opened.connect(self.schedule_probe)
        dialog.tabs.page_changed.connect(lambda key: self.schedule_probe() if key == 'connection' else None)
        self.schedule_probe()

    def action_ready(self):
        if self.controller is None:
            return False
        if self.dialog.save_button.isEnabled():
            self.status.set_state('warning', NasSettingsTexts.tr("Save or discard other settings first."))
            return False
        return True

    def add_nas(self):
        if not self.action_ready():
            return
        from .add_account import AddAccountDialog
        from .settings_session import reload_values

        wizard = AddAccountDialog(self.controller, self.dialog, new_nas=True)
        wizard.exec()
        if wizard.identifier:
            config = self.controller.runtime.config
            reload_values(self.dialog, config)
            self.select_address(config.for_account(wizard.identifier).dsm_url)
        wizard.deleteLater()

    def remove_nas(self):
        if not self.action_ready():
            return
        try:
            removed = self.controller.remove_nas(self.current, self.dialog)
        except (SearchError, OSError) as error:
            self.status.set_state('error', str(error))
            return
        if removed:
            from .settings_session import reload_values
            reload_values(self.dialog, self.controller.runtime.config)

    def reload(self, config):
        self.config = config
        self.devices = groups(config)
        self.drafts = {}
        selected = self.current if self.current in self.devices else config.dsm_url
        self.loading = True
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.devices))
            for index, (address, accounts) in enumerate(self.devices.items()):
                self.table.setItem(index, 0, QTableWidgetItem(self.name(address)))
                self.table.setItem(index, 1, QTableWidgetItem(address))
                self.table.setItem(index, 2, QTableWidgetItem(', '.join(account.name for account in accounts)))
                status = QTableWidgetItem('')
                status.setData(CHIPS_ROLE, [self.reachability_chip(address)])
                self.table.setItem(index, 3, status)
            if selected in self.devices:
                self.table.setCurrentCell(tuple(self.devices).index(selected), 0)
        fit_table_rows(self.table, 4)
        self.load(selected)
        self.loading = False

    def read(self):
        address = self.dialog.url.text().strip()
        result = {'dsm_url': address, 'ca_bundle': self.dialog.ca.text().strip(),
                  'timeout_seconds': self.dialog.timeout.value()}
        for key, (choice, entry, _) in self.web.items():
            result[key + '_web_access'] = choice.currentData()
            url = entry.text().strip()
            result[key + '_web_url'] = '' if choice.currentData() == 'dsm' and url == address else url
        return result

    @staticmethod
    def name(address):
        return urlsplit(address).hostname or address

    @staticmethod
    def portal_status(chip, recognized):
        text = NasSettingsTexts.tr("detected") if recognized else NasSettingsTexts.tr("Default")
        chip.label.setText(text)
        chip.setAccessibleName(text)
        chip.set_selected(recognized)

    def load(self, address):
        self.current = address
        set_enabled(self.remove_button, self.controller is not None and len(self.devices) > 1 and address in self.devices,
                    NasSettingsTexts.tr("The last NAS cannot be removed.") if len(self.devices) <= 1 else NasSettingsTexts.tr("Select a NAS first."))
        #: %1 is the NAS host name.
        self.details.set_title(NasSettingsTexts.tr("NAS “%1”").replace('%1', self.name(address)) if address else NasSettingsTexts.tr("NAS"))
        values = self.drafts.get(address) or self.baseline(address)
        for widget, value in ((self.dialog.url, values['dsm_url']), (self.dialog.ca, values['ca_bundle']),
                              (self.dialog.timeout, values['timeout_seconds'])):
            with QSignalBlocker(widget):
                if widget is self.dialog.timeout:
                    widget.setValue(value)
                else:
                    widget.setText(value)
        self.displayed_address = values['dsm_url']
        for key, (choice, entry, status) in self.web.items():
            with QSignalBlocker(choice), QSignalBlocker(entry):
                choice.setCurrentIndex(choice.findData(values[key + '_web_access']))
                stored = values[key + '_web_url']
                entry.setText(stored or (values['dsm_url'] if address in self.devices and choice.currentData() == 'dsm' else ''))
            recognized = (address, key) in self.detected
            self.portal_status(status, recognized)
        state = self.reachability_state(address)
        text, tone = self.reachability_chip(address)
        self.status.set_state('ready' if state == 'reachable' else 'error' if state == 'unreachable' else 'neutral', text)

    def update_derived_addresses(self, address):
        previous = self.displayed_address
        self.displayed_address = address
        if not self.loading:
            for choice, entry, _ in self.web.values():
                if choice.currentData() == 'dsm' and entry.text() == previous:
                    entry.setText(address)

    def show_dsm_address(self, choice, entry):
        if choice.currentData() == 'dsm' and not self.loading:
            entry.setText(self.dialog.url.text().strip())

    def reachability_state(self, address):
        """``reachable``, ``unreachable`` or ``unchecked``."""
        if address not in self.reachability:
            controls = getattr(self.dialog.parentWidget(), 'account_controls', None)
            if controls is not None and any(controls.account_connection(account).connected
                                            for account in self.devices.get(address, ())):
                return 'reachable'
            return 'unchecked'
        return 'reachable' if self.reachability[address] else 'unreachable'

    def reachability_chip(self, address):
        state = self.reachability_state(address)
        return REACHABILITY[state](), 'warning' if state == 'unreachable' else 'default'

    def schedule_probe(self):
        address = self.current
        if (address in self.devices and address not in self.auto_probed and
                not any(self.read()[key + '_web_url'] for key in APPLICATIONS)):
            def probe_current():
                owner = self.dialog.parentWidget()
                if (self.current == address and address not in self.auto_probed and self.dialog.isVisible()
                        and self.dialog.tabs.stack.currentWidget() is self.dialog._page_hosts['connection']
                        and owner is not None and not getattr(owner, 'demo', False)):
                    self.auto_probed.add(address)
                    self.probe()
            QTimer.singleShot(0, self.dialog, probe_current)

    def select_row(self, row, *_):
        if self.loading or row < 0:
            return
        address = self.table.item(row, 1).text()
        if address == self.current:
            return
        self.drafts[self.current] = self.read()
        self.loading = True
        self.load(address)
        self.loading = False
        self.dialog.update_dirty()
        self.schedule_probe()

    def baseline(self, address):
        accounts = self.devices.get(address)
        account = next((item for item in (accounts or ()) if item.id == self.config.account_id),
                       accounts[0] if accounts else self.config)
        return {key: getattr(account, key) for key in NAS_FIELDS}

    def changes(self):
        if not self.devices:
            return {}
        values = self.drafts.copy()
        values[self.current] = self.read()
        return {key: self.validated(settings) for key, settings in values.items()
                if key in self.devices and settings != self.baseline(key)}

    @staticmethod
    def validated(values):
        settings = values.copy()
        settings['dsm_url'] = normalize_url(settings['dsm_url'])
        for key in APPLICATIONS:
            url = key + '_web_url'
            if settings[url]:
                settings[url] = normalize_url(settings[url])
        return settings

    def select_address(self, address):
        if address in self.devices:
            self.table.setCurrentCell(tuple(self.devices).index(address), 0)

    def check(self):
        if self.loading:
            return
        owner = self.dialog.parentWidget()
        account = next(iter(self.devices.get(self.current, ())), None)
        try:
            draft = self.validated(self.read())
        except ConfigurationError:
            return
        if owner is None or account is None:
            self.dialog.test_connection()
            return
        expected = self.current, self.read()
        config = self.config.for_account(account.id)
        from dataclasses import replace

        candidate = replace(config, **draft)

        def present(ok):
            if (self.current, self.read()) != expected:
                return
            if draft['dsm_url'] == self.current:
                self.reachability[self.current] = ok
            state, text = ('ready', REACHABILITY['reachable']()) if ok else ('error', REACHABILITY['unreachable']())
            self.status.set_state(state, text)
            status = self.table.item(self.table.currentRow(), 3)
            if status is not None:
                status.setData(CHIPS_ROLE, [(text, 'default' if ok else 'warning')])

        def probe(cancelled):
            service = owner._runtime.service_factory(candidate)
            try:
                if not cancelled.is_set():
                    service.check_connection()
                return True
            finally:
                closer = getattr(service, 'close', None)
                if closer is not None:
                    closer()

        self.status.set_state('checking', NasSettingsTexts.tr("Checking"))
        submit(self.dialog, 'nas_address_check', probe, present, lambda _: present(False))

    def probe(self):
        address = self.current
        try:
            draft = self.validated(self.read())
        except ConfigurationError as error:
            self.status.set_state('error', NasSettingsTexts.tr("Check the address"), str(error))
            return
        self.detect.setEnabled(False)
        expected = self.read()
        configured = {key: (draft[key + '_web_access'], draft[key + '_web_url']) for key in APPLICATIONS}

        def measure(cancelled):
            return detect_portals(draft['dsm_url'], configured, ca_bundle=draft['ca_bundle'],
                                  timeout=draft['timeout_seconds'], cancelled=cancelled)

        def present(found):
            self.detect.setEnabled(True)
            if address != self.current or self.read() != expected:
                return
            for key, (choice, entry, status) in self.web.items():
                if key in found:
                    mode, value = found[key]
                    choice.setCurrentIndex(choice.findData(mode))
                    entry.setText(value)
                    self.detected[address, key] = mode, value
                self.portal_status(status, key in found)

        def failed(_):
            self.detect.setEnabled(True)
            self.status.set_state('error', NasSettingsTexts.tr("Check failed"))

        submit(self.dialog, 'nas_portals', measure, present, failed)
