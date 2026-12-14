"""Read-only overview after initial setup has been completed."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..errors import SearchError, UserCancelled
from .deferred import submit
from .kit import Button, ButtonRow, Form, Heading, Hint, Section, StatusLine, StepList
from .workspace_window import WorkspaceDialog


class SetupOverview(WorkspaceDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.closed = False
        self.pending = None
        self.setWindowTitle('Einrichtungshilfe · Document Search for Synology')
        self.resize(900, 560)
        outer = self.create_layout()
        row = QHBoxLayout()
        outer.addLayout(row, 1)
        self.navigation = StepList(('Verbindung', 'Konten', 'Speicherorte', 'Programme', 'Übersicht'))
        row.addWidget(self.navigation)
        self.navigation.step_chosen.connect(self.select)
        self.navigation.select(4)
        content = QWidget()
        column = QVBoxLayout(content)
        row.addWidget(content, 1)
        column.addWidget(Heading('Einrichtung ist fertig'))
        self.section = Section('Stand')
        column.addWidget(self.section)
        form = self.section.add(Form())
        self.lines = [StatusLine() for _ in range(4)]
        for label, line in zip(('Verbindung', 'Konten', 'Speicherorte', 'Programme'), self.lines):
            form.add_row(label, line)
        self.notice = Hint()
        column.addWidget(self.notice)
        self.check_button = Button('Einrichtung prüfen')
        self.check_button.clicked.connect(self.check)
        self.add_button = Button('Konto hinzufügen …')
        self.add_button.clicked.connect(self.add_account)
        self.programs = Button('Programme einrichten …')
        self.programs.clicked.connect(self.open_programs)
        actions = Section('Was möchtest du tun?')
        actions.add(ButtonRow([self.check_button, self.add_button, self.programs]))
        column.addWidget(actions)
        column.addStretch(1)
        close = Button('Schließen', primary=True)
        close.clicked.connect(self.close)
        outer.addWidget(ButtonRow([close]))
        self.refresh()

    def select(self, index):
        labels = ('Verbindung', 'Konten und Anmeldung', 'Speicherorte je Konto', 'Programme', 'Stand')
        self.section.title_label.setText(labels[index])
        for row, line in enumerate(self.lines):
            line.setVisible(index == 4 or row == index)

    def refresh(self, measured=None):
        config = self.window.config.with_account_settings()
        accounts = config.accounts
        mappings = sum(len(account.local_mappings) + len(account.smb_mappings) for account in accounts)
        connected = self.window.connection.presentation.state == 'connected'
        session_text = ', '.join(f'{account.name}: {self.window.account_controls.account_connection(account).text}' for account in accounts)
        programs = self.window.tool_updates.states
        installed = sum(bool(info.installed) for info in programs.values())
        self.lines[0].set_state('ready' if connected else 'neutral',
                                'Erreichbar' if connected else 'Gespeichert', config.dsm_url)
        self.lines[1].set_state('ready' if connected else 'neutral', f'{len(accounts)} Konten', session_text)
        self.lines[2].set_state('ready' if mappings else 'neutral', f'{mappings} Zuordnungen')
        self.lines[3].set_state('ready' if installed else 'neutral', f'{installed} Programme vorhanden')
        for index, available in enumerate((bool(config.dsm_url), bool(accounts), bool(mappings), bool(installed), True)):
            self.navigation.set_state(index, 'fertig' if available else 'offen')
        self.navigation.set_optional(2, True)
        self.navigation.set_optional(3, True)
        if measured is not None:
            count, sessions, paths = measured
            self.notice.setText(f'Geprüft: {count} NAS erreichbar, {sessions} Sitzungen bestätigt, {paths} Pfade erreichbar.')

    def check(self):
        if self.pending is not None:
            return
        from ..drive.share_probe import probe_share

        runtime = self.window._runtime
        config = runtime.config.with_account_settings()
        services = tuple((account, runtime.service_for_account(account.id)) for account in config.accounts
                         if not account.account_disabled)
        self.check_button.setEnabled(False)
        self.notice.setText('Einrichtung wird geprüft …')

        def work(cancelled):
            devices, sessions, paths = set(), 0, 0
            for account, service in services:
                if cancelled.is_set():
                    raise UserCancelled()
                try:
                    if account.dsm_url not in devices:
                        service.check_connection()
                        devices.add(account.dsm_url)
                    session = service.vault().inspect_session()
                    if session:
                        service.client(session).probe_session()
                        sessions += 1
                except UserCancelled:
                    raise
                except SearchError:
                    pass
                for mapping in (*account.local_mappings, *account.smb_mappings):
                    probe = probe_share(mapping.windows_root, cancelled)
                    paths += probe.state == 'ready'
            return len(devices), sessions, paths

        def finish(value):
            self.pending = None
            self.check_button.setEnabled(True)
            if value is None:
                self.notice.setText('Die Einrichtung konnte nicht vollständig geprüft werden.')
            else:
                self.refresh(value)

        self.pending = submit(self, 'setup_overview_check', work, finish, lambda _: finish(None))

    def add_account(self):
        from .add_account import AddAccountDialog

        dialog = AddAccountDialog(self.window.account_controls, self)
        dialog.exec()
        dialog.deleteLater()
        self.refresh()

    def open_programs(self):
        self.close()
        QTimer.singleShot(0, self.window, lambda: self.window.open_setup_assistant(step=3))

    def closeEvent(self, event):
        self.closed = True
        if self.pending is not None:
            self.pending.cancelled.set()
        event.accept()
