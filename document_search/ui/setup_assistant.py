"""Modeless, persistent setup assistant using the production connection and storage flows."""
from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QStackedWidget
from .workspace_window import WorkspaceDialog
from .kit import (StepList,Heading,Hint,Section,Form,TextField,Button,ButtonRow,
                  Banner,StatusLine,CheckRow,Link,ScrollPane,ProgressBar,STATE_ROLE,tokens)
from .kit.views import STEP_STATE_ROLE  # noqa: F401 (used by other modules)
from .theme import set_enabled
from ..tool_states import failed, has_status, status_text
from .login_fields import LoginFields
from .storage_mappings import StoragePage
from .setup_programs import SETUP_ORDER
from ..config.settings import Config
from ..errors import SearchError
from ..external_tools import NAMES,PURPOSES

STEP_KEYS = ('connection', 'login', 'storage', 'programs', 'finish')
# Tones of status lines and banners.
READY, NEUTRAL, ERROR, INFO = 'ready', 'neutral', 'error', 'info'


class SetupAssistantTexts(QObject):
    pass


def step_titles():
    return (SetupAssistantTexts.tr("Connection"), SetupAssistantTexts.tr("Sign-in"), SetupAssistantTexts.tr("Storage locations"), SetupAssistantTexts.tr("Programs"), SetupAssistantTexts.tr("Done"))


STEP_TONES = {'done': 'ready', 'warning': 'warning', 'open': 'neutral'}


class SetupAssistant(WorkspaceDialog):
    otp_requested=Signal(object)

    def __init__(self,window,selected=(),*,step=0,inspect_only=False):
        super().__init__(window);self.window=window;self.inspect_only=inspect_only
        self.setWindowTitle(SetupAssistantTexts.tr("Setup guide · %1").replace('%1', 'Document Search for Synology'));self.resize(1440,720)
        self.reached=0;self.pending=None;self.challenge=None;self.closed=False
        self.connection_checked=False;self.logged_in=False
        self.connection_failed=False;self.login_failed=False
        self.existing_identity = bool(step >= 2 and window.config.dsm_url and window.config.username)
        config=window.config
        if config.dsm_url and config.username:
            marker=window.layout_settings.value('setup/checked_identity',None)
            self.connection_checked = (list(marker or ()) == [config.dsm_url, config.username]
                                       or window.last_connection_check is not None)
            if self.connection_checked:self.reached=1
            if hasattr(window.service,'vault'):
                try:self.logged_in=bool(window.service.vault().session())
                except SearchError:pass
            if self.logged_in and self.connection_checked:self.reached=4
        outer=self.create_layout();row=QHBoxLayout();row.setSpacing(tokens.SPACE_L);outer.addLayout(row,1)
        self.navigation = StepList(step_titles())
        self.navigation.setAccessibleName(SetupAssistantTexts.tr("Setup steps"))
        row.addWidget(self.navigation)
        content=QWidget();column=QVBoxLayout(content);column.setContentsMargins(0,0,0,0);column.setSpacing(tokens.SPACE_L)
        row.addWidget(content,1)
        self.stack=QStackedWidget();column.addWidget(self.stack,1)
        self._connection_page(config);self._login_page(config)
        self.storage_page=StoragePage(window,inspect_only=inspect_only)
        self.storage_page.changed.connect(self.refresh)
        storage_layout = self._add_page(SetupAssistantTexts.tr("Assign storage locations"),
                                        SetupAssistantTexts.tr("Assign the matching folder on this PC to each NAS folder. Without an assignment, results stay online only."),
                                        self.storage_page,fill=True)
        self.account_routes = Hint('')
        self.account_routes.hide()
        storage_layout.insertWidget(2, self.account_routes)
        self.routes_pending = None
        self._program_page(selected);self._finish_page()
        self.notice=Banner(ERROR,'');self.notice.hide();column.addWidget(self.notice)
        self.close_button=Button(SetupAssistantTexts.tr("Close"));self.close_button.clicked.connect(self.close)
        self.back_button=Button(SetupAssistantTexts.tr("Back"));self.back_button.clicked.connect(self.back)
        self.skip_button=Button(SetupAssistantTexts.tr("Skip"));self.skip_button.clicked.connect(self.skip)
        self.next_button=Button(SetupAssistantTexts.tr("Next"),primary=True);self.next_button.clicked.connect(self.next)
        self.footer=ButtonRow([self.close_button,self.back_button,self.skip_button,self.next_button]);column.addWidget(self.footer)
        self.navigation.currentRowChanged.connect(self.go_to)
        self.url.textChanged.connect(self._identity_changed);self.username.textChanged.connect(self._identity_changed)
        self.otp_requested.connect(self._otp_challenge)
        window.tool_updates.changed.connect(self.refresh_programs)
        self.refresh_programs()
        draft=window.layout_settings.value('setup/connection_draft',[])
        if draft and not inspect_only:
            self.url.setText(draft[0]);self.username.setText(draft[1])
        self.go_to(step if inspect_only or config.dsm_url and config.username else 0,force=True)
        if inspect_only or step != 2:
            self.storage_page.probe_mappings()

    def _add_page(self,title,lead,content,*,fill=False):
        body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(0,0,0,0);layout.setSpacing(tokens.SPACE_L)
        layout.addWidget(Heading(title));layout.addWidget(Hint(lead));layout.addWidget(content,1 if fill else 0)
        if not fill:layout.addStretch()
        pane=ScrollPane(body,surface='window');self.stack.addWidget(pane)
        return layout

    def _connection_page(self,config):
        content=QWidget();layout=QVBoxLayout(content);layout.setContentsMargins(0,0,0,0);layout.setSpacing(tokens.SPACE_L)
        section=Section(SetupAssistantTexts.tr("Connection"));layout.addWidget(section);form=Form();section.add(form)
        self.url=TextField(config.dsm_url);self.username=TextField(config.username)
        form.add_row(SetupAssistantTexts.tr("DSM address"),self.url,
                     help_text=SetupAssistantTexts.tr("As in the browser, with https:// and port, for example %1.").replace('%1', 'https://192.0.2.10:5001'))
        form.add_row(SetupAssistantTexts.tr("User account"),self.username)
        self.check_status=StatusLine(READY if self.connection_checked else NEUTRAL,SetupAssistantTexts.tr("Saved") if self.connection_checked else SetupAssistantTexts.tr("Not checked yet"))
        self.check_button=Button(SetupAssistantTexts.tr("Check connection"));self.check_button.clicked.connect(self.check_connection)
        form.add_row(SetupAssistantTexts.tr("Check"),self.check_status,self.check_button)
        self.connection_progress=ProgressBar(busy=True);self.connection_progress.hide();layout.addWidget(self.connection_progress)
        self.address_status = Hint('')
        layout.addWidget(self.address_status)
        self.portal_fields = {}
        from .settings_nas import APPLICATIONS
        for key, (name, _) in APPLICATIONS.items():
            entry = TextField(getattr(config, key + '_web_url'))
            self.portal_fields[key] = entry, form.add_row(name, entry)
            self.portal_fields[key][1].set_visible(False)
        self.portal_task = None
        self.portal_modes = {}
        layout.addWidget(Banner(INFO,SetupAssistantTexts.tr("Universal Search must be installed on the NAS and index the folders you want to search (DSM → Universal Search → Indexed folders).")))
        self._add_page(SetupAssistantTexts.tr("Connect to the Synology"),
                       SetupAssistantTexts.tr("The app searches your NAS through Synology Universal Search. For that it needs the DSM address and your user account."),content)

    def _login_page(self,config):
        content=Section(SetupAssistantTexts.tr("Sign-in"));has_device=False
        if hasattr(self.window.service,'vault'):
            try:has_device=bool(self.window.service.vault().device())
            except SearchError:pass
        self.credentials=LoginFields(config,has_device=has_device);content.add(self.credentials)
        self.login_status=StatusLine(READY if self.logged_in else NEUTRAL,SetupAssistantTexts.tr("Signed in") if self.logged_in else SetupAssistantTexts.tr("Not signed in"))
        form=Form();content.add(form)
        self.login_button=Button(SetupAssistantTexts.tr("Sign in"));self.login_button.clicked.connect(self.login)
        form.add_row(SetupAssistantTexts.tr("State"),self.login_status,self.login_button)
        self.login_progress=ProgressBar(busy=True);self.login_progress.hide();content.add(self.login_progress)
        self._add_page(SetupAssistantTexts.tr("Sign in"),
                       SetupAssistantTexts.tr("With your DSM account. The two-factor code is only requested when DSM asks for it and is never saved."),content)

    def _program_page(self,selected):
        content=Section(SetupAssistantTexts.tr("Programs"));self.boxes={};self.program_status={};self.program_names={};self.program_updates={}
        saved = self.window.layout_settings.value('setup/programs') or ()
        for key in SETUP_ORDER:
            row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
            box=CheckRow(NAMES[key]);box.setChecked(key in (selected or saved));self.boxes[key]=box
            status=StatusLine(NEUTRAL,SetupAssistantTexts.tr("Missing"));self.program_status[key]=status
            name = self.program_names[key] = Hint(NAMES[key], wrap=False)
            updates = self.program_updates[key] = Link(SetupAssistantTexts.tr("Programs and updates"))
            updates.clicked.connect(self.open_program_settings)
            layout.addWidget(name, 1);layout.addWidget(box, 1);layout.addWidget(status);layout.addWidget(updates)
            content.add(row)
            content.add(Hint(PURPOSES[key]()));box.toggled.connect(self._selection_changed)
        layout=self._add_page(SetupAssistantTexts.tr("Additional programs"),
                              SetupAssistantTexts.tr("Search works without them. They extend the preview and text recognition. Existing programs are detected and left unchanged."),content)
        #: %1 is the "Next" button, %2 the "Start search" button.
        notice = SetupAssistantTexts.tr("“%1” leads to the summary. “%2” starts the installation of each selected program after its own confirmation. Needs internet; LibreOffice and PaddleOCR several hundred MB each. Ghostscript comes from the official Artifex releases.")
        layout.insertWidget(layout.count()-1,Banner(INFO,notice.replace('%1', SetupAssistantTexts.tr("Next")).replace('%2', SetupAssistantTexts.tr("Start search"))))

    def _finish_page(self):
        content=Section(SetupAssistantTexts.tr("Summary"));form=Form();content.add(form);self.summary_lines=[]
        for title in step_titles()[:4]:
            line=StatusLine(NEUTRAL,SetupAssistantTexts.tr("Open"));self.summary_lines.append(line);form.add_row(title,line)
        layout=self._add_page(SetupAssistantTexts.tr("Setup complete"),
                              SetupAssistantTexts.tr("You can search now. Everything here can be changed later in the settings."),content)
        #: %1 is the Help menu, %2 its "Setup guide …" entry.
        notice = SetupAssistantTexts.tr("You can open this guide again at any time under %1 → “%2”.")
        layout.insertWidget(layout.count()-1,Banner(READY,notice.replace('%1', SetupAssistantTexts.tr("Help")).replace('%2', SetupAssistantTexts.tr("Setup guide …"))))

    def go_to(self,index,*,force=False):
        if not 0<=index<5:return
        if not force and (self.pending is not None or index>self.reached and not (self.connection_checked and self.logged_in)):
            self.navigation.blockSignals(True);self.navigation.setCurrentRow(self.stack.currentIndex());self.navigation.blockSignals(False);return
        if not force and index!=self.stack.currentIndex() and not self.save_current():return
        self.stack.setCurrentIndex(index);self.navigation.blockSignals(True);self.navigation.setCurrentRow(index);self.navigation.blockSignals(False)
        self.credentials.identity.setText(' · '.join((self.username.text(), self.url.text())))
        if index==2 and not self.inspect_only:
            self.storage_page.config=self.window.config
            self.storage_page.url.setText(self.window.config.dsm_url);self.storage_page.username.setText(self.window.config.username)
            self.storage_page.opened()
        if index == 2:
            self.read_account_routes()
        self.refresh()

    def read_account_routes(self):
        config = self.window.config.with_account_settings()
        accounts = config.accounts
        if not accounts or self.routes_pending is not None:
            return
        self.account_routes.setText(SetupAssistantTexts.tr("Checking the access routes of the NAS accounts …"))
        self.account_routes.show()

        def read(cancelled):
            from ..drive.account_bindings import detect_bindings

            detected = {}
            lines = []
            for account in accounts:
                if account.dsm_url not in detected:
                    detected[account.dsm_url] = detect_bindings(config.for_account(account.id), cancelled)
                evidence = detected[account.dsm_url]
                username = account.username.casefold()
                ways = []
                for title, user, mappings in (
                    ('Drive', evidence.drive_user, account.local_mappings),
                    *((f'SMB {server}', user, account.smb_mappings)
                      for server, user in sorted(evidence.smb_users.items())),
                ):
                    state = ('missing' if not user else 'other' if user.casefold() != username
                             else 'mapped' if mappings else 'unmapped')
                    ways.append((title, state))
                lines.append((account.name, ways))
            return lines

        self.routes_pending = self.storage_page.storage_controller.run('setup_account_routes', read, self)

    def step_evidence(self):
        page = self.storage_page
        mappings = [page.mappings.item(row, 3).data(STATE_ROLE)
                    for row in range(page.mappings.rowCount()) if page.mapping_root(row).strip() and page.mappings.item(row, 3) is not None]
        selected = {key for key, box in self.boxes.items() if box.isChecked()}
        if 'ocrmypdf' in selected:
            selected.add('tesseract')
        states = self.window.tool_updates.states
        programs = {key: dict(installed=bool(states[key].installed), selected=key in selected,
                              failed=self.program_error(states[key]))
                    for key in dict.fromkeys((*SETUP_ORDER, *sorted(selected)))}
        return dict(connected=self.connection_checked, connection_failed=self.connection_failed,
                    signed_in=self.logged_in, sign_in_failed=self.login_failed,
                    mappings=mappings, programs=programs)

    @staticmethod
    def program_error(info):
        return failed(info)

    @staticmethod
    def account_route_text(lines):
        """Shown in the GUI thread; the worker only returns states."""
        words = {'missing': SetupAssistantTexts.tr("not detected"), 'other': SetupAssistantTexts.tr("other account"),
                 'mapped': SetupAssistantTexts.tr("assigned"), 'unmapped': SetupAssistantTexts.tr("without folder assignment")}
        return '\n'.join(' · '.join((name, *(f'{title} {words[state]}' for title, state in ways),
                                      SetupAssistantTexts.tr("HTTPS through own account")))
                         for name, ways in lines)

    def open_program_settings(self):
        if self.close():
            self.window.edit_settings('programs')

    @property
    def completed_steps(self):
        return {index for index in range(5) if self.navigation.state(index) == 'done'}

    def refresh(self):
        index=self.stack.currentIndex();busy=self.pending is not None
        evidence = self.step_evidence()
        mapped, programs = evidence['mappings'], evidence['programs']
        installed = sum(program['installed'] for program in programs.values())
        errors = any(program['failed'] for program in programs.values())
        selected_programs = any(program['selected'] for program in programs.values())
        states = self.step_states(mapped, installed, errors)
        for number, state in enumerate(states):
            self.navigation.set_state(number, state)
            self.navigation.set_optional(number, number == 2 and not mapped or
                                         number == 3 and not (installed or selected_programs or errors))
            enabled = not busy and (number <= self.reached or self.connection_checked and self.logged_in)
            self.navigation.set_step_enabled(number, enabled)
        self.refresh_buttons(index, busy)
        self.footer.note.setText(SetupAssistantTexts.tr("Required for search") if index<2 else SetupAssistantTexts.tr("Optional, later under Settings") if index<4 else '')
        self.refresh_summary(states, installed)

    def step_states(self, mapped, installed, errors):
        return (
            'warning' if self.connection_failed else 'done' if self.connection_checked else 'open',
            'warning' if self.login_failed else 'done' if self.logged_in else 'open',
            'warning' if 'error' in mapped else 'done' if 'ready' in mapped else 'open',
            'warning' if errors else 'done' if installed else 'open',
            'done' if self.connection_checked and self.logged_in else 'open',
        )

    def refresh_buttons(self, index, busy):
        self.back_button.setVisible(index>0);self.skip_button.setVisible(index in (2,3))
        running = SetupAssistantTexts.tr("An operation is running.")
        self.next_button.setText(SetupAssistantTexts.tr("Start search") if index==4 else SetupAssistantTexts.tr("Next"))
        if index==0:allowed,reason=self.connection_checked,SetupAssistantTexts.tr("Check the connection first.")
        elif index in (1,4):allowed,reason=self.logged_in,SetupAssistantTexts.tr("Sign in to DSM first.")
        else:allowed,reason=True,running
        set_enabled(self.next_button,allowed and not busy,reason)
        set_enabled(self.check_button,not busy,running)
        set_enabled(self.login_button,(not busy or self.challenge is not None),running)
        set_enabled(self.back_button,not busy,running);set_enabled(self.skip_button,not busy,running)
        for field in (self.url,self.username):set_enabled(field,not busy and not self.existing_identity,SetupAssistantTexts.tr("Edit the address and user in the account."))

    def refresh_summary(self, states, installed):
        """Overview on the last page."""
        connection,login,storage,programs=self.summary_lines[:4]
        connection.set_state('ready' if self.connection_checked else 'neutral',SetupAssistantTexts.tr("Reachable") if self.connection_checked else SetupAssistantTexts.tr("Open"),self.url.text())
        login.set_state('ready' if self.logged_in else 'neutral',SetupAssistantTexts.tr("Signed in") if self.logged_in else SetupAssistantTexts.tr("Open"),self.username.text())
        count=sum(bool(self.storage_page.mapping_root(i)) for i in range(self.storage_page.mappings.rowCount()))
        storage.set_state(STEP_TONES[states[2]], SetupAssistantTexts.tr("%n folder(s) assigned", '', count))
        selected=[NAMES[k] for k,b in self.boxes.items() if b.isChecked()]
        #: %1 counts the programs present, %2 those selected for installation.
        summary = SetupAssistantTexts.tr("%1 present · %2 selected for installation").replace('%1', str(installed)).replace('%2', str(len(selected)))
        programs.set_state(STEP_TONES[states[3]],summary, ', '.join(selected))

    def refresh_programs(self):
        for key,line in self.program_status.items():
            info=self.window.tool_updates.states[key]
            box = self.boxes[key]
            box.setVisible(not info.installed)
            if info.installed and box.isChecked():
                from PySide6.QtCore import QSignalBlocker
                with QSignalBlocker(box):
                    box.setChecked(False)
            self.program_names[key].setVisible(bool(info.installed))
            update = bool(info.installed) and (has_status(info, 'update_available') or bool(
                info.available and info.version and info.available != info.version))
            self.program_updates[key].setVisible(update)
            error = self.program_error(info)
            line.set_state('error' if error else 'ready' if info.installed else 'neutral',
                           status_text(info) if error
                           else SetupAssistantTexts.tr("Update available") if update else SetupAssistantTexts.tr("Present") if info.installed else SetupAssistantTexts.tr("Missing"),
                           info.version)
        self.refresh()

    def _selection_changed(self,*_):
        if not self.inspect_only:self.window.layout_settings.setValue('setup/programs',[key for key,box in self.boxes.items() if box.isChecked()])
        self.refresh()

    def _identity_changed(self,*_):
        self.connection_checked=False;self.logged_in=False;
        if not self.inspect_only:self.window.layout_settings.setValue('setup/checked_identity',[])
        if self.portal_task is not None:
            self.portal_task.cancelled.set()
            self.portal_task = None
        self.portal_modes.clear()
        self.address_status.clear()
        for entry, row in self.portal_fields.values():
            entry.clear()
            row.set_visible(False)
        self.connection_failed=False;self.login_failed=False
        self.reached=0;self.credentials.clear()
        self.check_status.set_state('neutral',SetupAssistantTexts.tr("Not checked yet"));self.login_status.set_state('neutral',SetupAssistantTexts.tr("Not signed in"));self.refresh()

    def candidate(self):
        config=Config.from_settings({**self.window.config.to_settings(),'dsm_url':self.url.text(),'username':self.username.text()});config.require_connection();return config

    def persist(self,values):
        if self.inspect_only:return True
        try:
            previous=self.window.config;config=Config.from_settings({**previous.to_settings(),**values})
            self.window.settings_store.save(config)
            if self.connection_checked:self.window.layout_settings.setValue('setup/checked_identity',[config.dsm_url,config.username])
            identity=(previous.dsm_url,previous.username)!=(config.dsm_url,config.username)
            if identity:
                self.window.account_controls.use(config, self.window.service_factory(config))
            else:
                self.window.config=config
                self.window.service.config=config
                if hasattr(self.window.service, 'make_resolver'):
                    self.window.service.resolver=self.window.service.make_resolver()
            return True
        except (SearchError,OSError) as error:
            self.notice.set_text(ERROR,str(error));self.notice.show();return False

    def save_current(self):
        if self.inspect_only:return True
        index=self.stack.currentIndex()
        if index<2:
            if self.existing_identity:return True
            values = {'dsm_url': self.url.text(), 'username': self.username.text()}
            for key, (entry, _) in self.portal_fields.items():
                values[key + '_web_url'] = entry.text()
                values[key + '_web_access'] = self.portal_modes.get(key, 'alias' if entry.text() else 'dsm')
            saved = self.persist(values)
            if saved:self.window.layout_settings.remove('setup/connection_draft')
            return saved
        if index==2:return self.persist(self.storage_page.storage_values())
        self._selection_changed();return True

    def check_connection(self):
        if self.pending is not None or self.inspect_only:return
        try:config=self.candidate()
        except SearchError as error:
            self.connection_checked=False;self.connection_failed=True
            self.check_status.set_state('error',SetupAssistantTexts.tr("Check failed"),str(error));self.refresh();return
        service=self.window.service_factory(config)
        self.check_status.set_state('checking',SetupAssistantTexts.tr("Checking"));self.connection_progress.show()
        self.pending=self.storage_page.storage_controller.run('setup_connection',lambda event:service.check_connection(),self);self.refresh()

    def login(self):
        if self.inspect_only:return
        if self.challenge:
            code=self.credentials.otp.text().strip()
            if len(code)!=6 or not code.isascii() or not code.isdigit():
                self.login_status.set_state('error',SetupAssistantTexts.tr("Enter the six-digit code"));return
            self.challenge.code=code;self.challenge.done.set();self.challenge=None
            self.credentials.otp.clear();self.credentials.otp_row.set_visible(False);self.refresh();return
        if self.pending is not None or not self.connection_checked or not self.save_current():return
        password,_=self.credentials.take_credentials();trust=self.credentials.trust.isChecked();remember=self.credentials.remember.isChecked()
        service=self.window.service;self.login_status.set_state('checking',SetupAssistantTexts.tr("Signing in"));self.login_progress.show()
        self.pending=self.storage_page.storage_controller.run('setup_login',lambda event,p=password:self.window.connection.login_automatically(service,p,event,trust,remember,otp_requested=self.otp_requested.emit),self);self.refresh()

    def _otp_challenge(self,challenge):
        if self.closed:challenge.done.set();return
        self.challenge=challenge;self.credentials.otp_row.set_visible(True);self.credentials.otp.setFocus()
        self.login_status.set_state('warning',SetupAssistantTexts.tr("Two-factor code required"));self.refresh()

    def completed(self,identifier,kind,value):
        if kind == 'setup_account_routes':
            if not self.closed and identifier == self.routes_pending:
                self.routes_pending = None
                self.account_routes.setText(self.account_route_text(value))
            return
        if self.closed or identifier!=self.pending:return
        self.pending=None;self.connection_progress.hide();self.login_progress.hide()
        if kind=='setup_connection':
            self.connection_checked=True;self.connection_failed=False
            if not self.inspect_only:self.window.layout_settings.setValue('setup/checked_identity',[self.url.text(),self.username.text()])
            self.check_status.set_state('ready',SetupAssistantTexts.tr("Reachable"),SetupAssistantTexts.tr("Universal Search available"))
            self.detect_addresses()
        elif kind=='setup_login':
            self.logged_in=True;self.login_failed=False;self.login_status.set_state('ready',SetupAssistantTexts.tr("Signed in"),self.username.text());self.window.connection.confirm_success()
        self.refresh()

    def detect_addresses(self):
        if self.inspect_only:
            return
        from .deferred import submit
        from .settings_nas import detect_portals

        address = self.url.text().strip()
        config = self.candidate()
        self.address_status.setText(SetupAssistantTexts.tr("Checking web addresses …"))

        def present(values):
            self.portal_task = None
            if self.closed or self.url.text().strip() != address:
                return
            for key, (entry, row) in self.portal_fields.items():
                mode, value = values.get(key, ('dsm', ''))
                self.portal_modes[key] = mode
                entry.setText(value)
                entry.setReadOnly(bool(value))
                row.set_visible(True)
            self.address_status.setText(SetupAssistantTexts.tr("Detected web addresses are filled in. Empty fields are optional.")
                                        if values else SetupAssistantTexts.tr("No own web address detected. Empty fields use DSM."))

        self.portal_task = submit(self, 'setup_portals',
                                  lambda cancelled: detect_portals(config.dsm_url, {}, ca_bundle=config.ca_bundle,
                                                                   timeout=config.timeout_seconds, cancelled=cancelled),
                                  present, lambda _: present({}))

    def failed(self,identifier,kind,text,expired):
        if kind == 'setup_account_routes':
            if not self.closed and identifier == self.routes_pending:
                self.routes_pending = None
                self.account_routes.setText(SetupAssistantTexts.tr("Drive and SMB assignments could not be detected."))
            return
        if self.closed or identifier!=self.pending:return
        self.pending=None;self.connection_progress.hide();self.login_progress.hide()
        if kind == 'setup_connection':
            self.connection_checked = False
            self.connection_failed = True
            self.window.layout_settings.remove('setup/checked_identity')
        else:
            self.logged_in = False
            self.login_failed = True
        (self.check_status if kind=='setup_connection' else self.login_status).set_state('error',SetupAssistantTexts.tr("Check failed") if kind=='setup_connection' else SetupAssistantTexts.tr("Sign-in failed"),text)
        self.refresh()

    def next(self):
        if self.inspect_only:return
        index=self.stack.currentIndex()
        if not self.next_button.isEnabled() or not self.save_current():return
        self.reached=max(self.reached,min(index+1,4))
        if index==4:
            from .setup_programs import SetupPrograms
            runner=getattr(self.window,'setup_programs',None)
            if runner is None:runner=SetupPrograms(self.window);self.window.setup_programs=runner
            if runner.running or self.window.tool_updates.busy:
                self.notice.set_text(INFO,SetupAssistantTexts.tr("A program setup or check is still running. Please wait."));self.notice.show();return
            runner.selected={key for key,box in self.boxes.items() if box.isChecked()}
            self.window.layout_settings.setValue('setup/completed', True)
            self.close();self.window.activateWindow();self.window.search_input.setFocus()
            QTimer.singleShot(0,runner,runner.start)
        else:self.go_to(index+1,force=True)

    def back(self):self.go_to(self.stack.currentIndex()-1)

    def skip(self):
        if self.inspect_only:return
        index=self.stack.currentIndex()
        if index not in (2,3) or not self.save_current():return
        if index==3:
            for box in self.boxes.values():box.setChecked(False)
        self.reached=max(self.reached,index+1);self.go_to(index+1,force=True)

    def reject(self):self.close()

    def closeEvent(self,event):
        if not self.inspect_only and not self.save_current():
            if self.stack.currentIndex()<2:
                try:self.candidate()
                except SearchError:
                    self.window.layout_settings.setValue('setup/connection_draft',[self.url.text(),self.username.text()])
                else:event.ignore();return
            else:event.ignore();return
        self.closed=True
        if self.portal_task is not None:self.portal_task.cancelled.set()
        if self.challenge:self.challenge.done.set();self.challenge=None
        self.credentials.clear();self.storage_page.stop()
        self.window.tool_updates.changed.disconnect(self.refresh_programs)
        event.accept()
