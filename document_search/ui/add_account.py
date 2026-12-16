"""Guided addition of a NAS account without switching the active search."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ..api.transport import normalize_url
from ..config.nas_devices import groups
from ..config.settings import Config
from ..errors import SearchError
from .deferred import submit
from .kit import Button, ButtonRow, Choice, ColorChoice, Form, Heading, Hint, RadioGroup, ScrollPane, Section, StepList, TextField, tokens
from .login_fields import LoginFields
from .settings_nas import detect_portals
from .workspace_window import WorkspaceDialog


#: Example address in the empty NAS field; an address, not a text to translate.
ADDRESS_EXAMPLE = 'https://nas.example.invalid:5001'

class AddAccountTexts(QObject):
    pass


class AddAccountDialog(WorkspaceDialog):
    otp_requested = Signal(object)

    def __init__(self, controller, parent=None, *, new_nas=False):
        super().__init__(parent or controller.window)
        self.controller = controller
        self.window = controller.window
        self.identifier = ''
        self.pending = None
        self.detected = {}
        self.detected_address = None
        self.storage = None
        self.setWindowTitle(AddAccountTexts.tr("Add NAS account"))
        self.resize(860, 590)

        outer = self.create_layout()
        split = QHBoxLayout()
        outer.addLayout(split, 1)
        self.steps = StepList((AddAccountTexts.tr("Account"), AddAccountTexts.tr("Sign-in"), AddAccountTexts.tr("Storage locations")))
        split.addWidget(self.steps)
        self.stack = QStackedWidget()
        split.addWidget(self.stack, 1)

        config = controller.runtime.config.with_account_settings()
        self.devices = groups(config)
        body, form = self.page(AddAccountTexts.tr("Account"), AddAccountTexts.tr("Choose a NAS and enter the user name."))
        options = ([(AddAccountTexts.tr("Existing NAS"), 'existing'), (AddAccountTexts.tr("New NAS"), 'new')] if self.devices
                   else [(AddAccountTexts.tr("New NAS"), 'new')])
        self.mode = RadioGroup(options)
        self.existing = Choice(tuple(self.devices))
        self.address = TextField(placeholder=ADDRESS_EXAMPLE)
        if self.devices:
            self.mode.add_detail('existing', self.existing)
        self.mode.add_detail('new', self.address)
        form.add_row(AddAccountTexts.tr("NAS"), self.mode)
        self.user = TextField()
        self.name = TextField()
        self.user.textChanged.connect(self.suggest_name)
        self.name.textEdited.connect(lambda _: setattr(self, '_edited_name', True))
        self._edited_name = False
        self.color = ColorChoice()
        self.color.set_value(tokens.next_account_color(account.color for account in config.accounts))
        form.add_row(AddAccountTexts.tr("User"), self.user)
        form.add_row(AddAccountTexts.tr("Display name"), self.name)
        form.add_row(AddAccountTexts.tr("Account color"), self.color)
        self.detect = Button(AddAccountTexts.tr("Detect web addresses automatically"))
        self.detect.clicked.connect(self.detect_addresses)
        form.add_row('', self.detect)
        self.mode.changed.connect(lambda value: self.detect.setVisible(value == 'new'))
        self.mode.set_value('new' if new_nas or not self.devices else 'existing')
        self.detect.setVisible(self.mode.value() == 'new')

        body, _ = self.page(AddAccountTexts.tr("Sign-in"), AddAccountTexts.tr("A failed sign-in can be repeated later in the account."))
        self.credentials = LoginFields(Config())
        body.addWidget(self.credentials)
        body.addWidget(Hint(AddAccountTexts.tr("With “Remember password” this account can sign in in the background when the app starts.")))
        self.otp_requested.connect(self.window.connection.prompt_otp)

        self.storage_layout, _ = self.page(AddAccountTexts.tr("Storage locations"), AddAccountTexts.tr("Assign this account its own Windows paths."))
        self.storage_hint = Hint()
        self.storage_layout.addWidget(self.storage_hint)
        self.notice = Hint()
        outer.addWidget(self.notice)
        self.back = Button(AddAccountTexts.tr("Back"))
        self.back.clicked.connect(lambda: self.go(0))
        self.cancel_button = Button(AddAccountTexts.tr("Close"))
        self.cancel_button.clicked.connect(self.reject)
        self.skip = Button(AddAccountTexts.tr("Without sign-in"))
        self.skip.clicked.connect(lambda: self.start_login(False))
        self.next_button = Button(AddAccountTexts.tr("Next"), primary=True)
        self.next_button.clicked.connect(self.next)
        outer.addWidget(ButtonRow([self.cancel_button, self.back, self.skip, self.next_button]))
        self.steps.step_chosen.connect(self.go)
        self.go(0)

    def page(self, title, help_text):
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(Heading(title))
        layout.addWidget(Hint(help_text))
        section = Section(title, flat=True)
        form = section.add(Form())
        layout.addWidget(section)
        self.stack.addWidget(ScrollPane(body, surface='window'))
        return layout, form

    def suggest_name(self, username):
        if not self._edited_name:
            self.name.setText(username)

    def go(self, index):
        if self.pending is not None or index == 0 and self.identifier:
            return
        if index != 0 and not hasattr(self, 'draft'):
            return
        if index == 2 and not self.identifier:
            return
        self.stack.setCurrentIndex(index)
        self.steps.select(index)
        self.steps.set_step_enabled(0, not self.identifier)
        self.steps.set_step_enabled(1, hasattr(self, 'draft') and not self.identifier)
        self.steps.set_step_enabled(2, bool(self.identifier))
        self.back.setVisible(index == 1 and not self.identifier)
        self.skip.setVisible(index == 1 and not self.identifier)
        self.next_button.setText((AddAccountTexts.tr("Next"), AddAccountTexts.tr("Sign in"), AddAccountTexts.tr("Done"))[index])

    def detect_addresses(self):
        try:
            address = normalize_url(self.address.text())
        except SearchError as error:
            self.notice.setText(str(error))
            return
        self.detect.setEnabled(False)

        def present(values):
            self.detect.setEnabled(True)
            if self.address.text().strip().rstrip('/') != address:
                return
            self.detected_address = address
            self.detected = {key + suffix: value for key, pair in values.items()
                             for suffix, value in zip(('_web_access', '_web_url'), pair)}
            #: %1 lists the detected web addresses.
            self.notice.setText(AddAccountTexts.tr("Web addresses detected: %1").replace('%1', ', '.join(pair[1] for pair in values.values()))
                                if values else AddAccountTexts.tr("No separate web address detected. Continue through DSM."))

        def failed(message):
            self.detect.setEnabled(True)
            self.notice.setText(message)

        submit(self, 'account_portals', lambda cancelled: detect_portals(address, {}, cancelled=cancelled),
               present, failed)

    def next(self):
        index = self.stack.currentIndex()
        try:
            if index == 0:
                address = self.existing.currentText() if self.mode.value() == 'existing' else self.address.text()
                address = normalize_url(address)
                config = self.controller.runtime.config
                discovered = self.detected if self.mode.value() == 'new' and self.detected_address == address else {}
                self.draft = Config(dsm_url=address, username=self.user.text().strip(),
                                    keep_connection=config.keep_connection, logout_on_exit=config.logout_on_exit,
                                    **discovered)
                self.draft.require_connection()
                #: %1 is the user name, %2 the NAS address.
                self.credentials.identity.setText(AddAccountTexts.tr("%1 · %2").replace('%2', self.draft.dsm_url)
                                                  .replace('%1', self.draft.username))
                self.steps.set_state(0, 'fertig')
                self.notice.clear()
                self.go(1)
            elif index == 1:
                self.start_login(True)
            else:
                self.save_mappings()
                self.accept()
        except (SearchError, OSError) as error:
            self.notice.setText(str(error))

    def start_login(self, login):
        if self.pending is not None:
            return
        password, _ = self.credentials.take_credentials()
        if login and not password:
            self.notice.setText(AddAccountTexts.tr("Enter the password or continue without sign-in."))
            return
        try:
            self.identifier = self.controller.edit('', self.draft, self.name.text(), self.color.value())
            service = self.controller.runtime.service_for_account(self.identifier)
        except (SearchError, OSError) as error:
            self.notice.setText(str(error))
            return
        if not login:
            self.login_finished(False)
            return
        remember, trust = self.credentials.remember.isChecked(), self.credentials.trust.isChecked()
        self.notice.setText(AddAccountTexts.tr("Signing in …"))
        self.next_button.setEnabled(False)
        self.skip.setEnabled(False)
        self.back.setEnabled(False)
        self.pending = submit(self, 'account_add_login', lambda cancelled: self.window.connection.login_automatically(
            service, password, cancelled, trust, remember, otp_requested=self.otp_requested.emit),
            lambda result: self.login_finished(bool(result)),
            lambda _: self.login_finished(False))

    def login_finished(self, ok):
        self.pending = None
        if not self.isVisible() and self.result():
            return
        self.next_button.setEnabled(True)
        self.steps.set_state(1, 'fertig' if ok else 'warnung')
        self.notice.setText(AddAccountTexts.tr("Signed in.") if ok else AddAccountTexts.tr("Account saved. Sign-in required."))
        service = self.controller.runtime.service_for_account(self.identifier)
        if ok and service is self.controller.runtime.service:
            self.window.connection.confirm_success()
        config = self.controller.runtime.config.with_account_settings()
        account = next(item for item in config.accounts if item.id == self.identifier)
        peers = [item for item in config.accounts if item.id != self.identifier and item.dsm_url == account.dsm_url
                 and (item.local_mappings or item.smb_mappings)]
        if peers:
            self.storage_hint.setText(AddAccountTexts.tr(
                "Another account uses Drive Client or network shares on this NAS. This account opens results over HTTPS."))
        elif self.storage is None:
            from .storage_mappings import StoragePage

            self.storage = StoragePage(self.window, inspect_only=True)
            self.storage.config = config.for_account(self.identifier)
            self.storage.storage_account_id = self.identifier
            self.storage.url.setText(self.storage.config.dsm_url)
            self.storage.username.setText(self.storage.config.username)
            self.storage.mappings.setRowCount(0)
            self.storage_layout.addWidget(self.storage, 1)
        self.go(2)

    def save_mappings(self):
        if self.storage is None:
            return
        current = self.controller.runtime.config.for_account(self.identifier)
        account = next(item for item in current.accounts if item.id == self.identifier)
        values = current.to_settings()
        values.update(self.storage.storage_values())
        draft = Config.from_settings(values)
        self.controller.edit(self.identifier, draft, account.name, account.color)

    def done(self, result):
        if self.pending is not None:
            self.pending.cancelled.set()
            self.pending = None
        self.credentials.clear()
        if self.storage is not None:
            self.storage.stop()
        super().done(result)
