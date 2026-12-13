"""Modeless, persistent setup assistant using the production connection and storage flows."""
from PySide6.QtCore import Signal, QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QStackedWidget
from .workspace_window import WorkspaceDialog
from .kit import (StepList,Heading,Hint,Section,Form,TextField,Button,ButtonRow,
                  Banner,StatusLine,CheckRow,Link,ScrollPane,ProgressBar,STATE_ROLE,tokens)
from .kit.views import STEP_STATE_ROLE
from .theme import set_enabled
from ..tool_states import has_status
from .login_fields import LoginFields
from .storage_mappings import StoragePage
from .setup_programs import SETUP_ORDER
from ..config.settings import Config
from ..errors import SearchError
from ..external_tools import NAMES,PURPOSES

STEPS=('Verbindung','Anmeldung','Speicherorte','Programme','Fertig')
STEP_TONES = {'fertig': 'ready', 'warnung': 'warning', 'offen': 'neutral'}


class SetupAssistant(WorkspaceDialog):
    otp_requested=Signal(object)

    def __init__(self,window,selected=(),*,step=0,inspect_only=False):
        super().__init__(window);self.window=window;self.inspect_only=inspect_only
        self.setWindowTitle('Einrichtungshilfe · Document Search for Synology');self.resize(1440,720)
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
        self.navigation = StepList(STEPS)
        self.navigation.setAccessibleName('Einrichtungsschritte')
        row.addWidget(self.navigation)
        content=QWidget();column=QVBoxLayout(content);column.setContentsMargins(0,0,0,0);column.setSpacing(tokens.SPACE_L)
        row.addWidget(content,1)
        self.stack=QStackedWidget();column.addWidget(self.stack,1)
        self._connection_page(config);self._login_page(config)
        self.storage_page=StoragePage(window,inspect_only=inspect_only)
        self.storage_page.changed.connect(self.refresh)
        storage_layout = self._add_page('Speicherorte zuordnen','Ordne NAS-Ordnern den passenden Ordner auf diesem PC zu. Ohne Zuordnung bleiben Treffer nur online.',self.storage_page,fill=True)
        self.account_routes = Hint('')
        self.account_routes.hide()
        storage_layout.insertWidget(2, self.account_routes)
        self.routes_pending = None
        self._program_page(selected);self._finish_page()
        self.notice=Banner('error','');self.notice.hide();column.addWidget(self.notice)
        self.close_button=Button('Schließen');self.close_button.clicked.connect(self.close)
        self.back_button=Button('Zurück');self.back_button.clicked.connect(self.back)
        self.skip_button=Button('Überspringen');self.skip_button.clicked.connect(self.skip)
        self.next_button=Button('Weiter',primary=True);self.next_button.clicked.connect(self.next)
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
        section=Section('Verbindung');layout.addWidget(section);form=Form();section.add(form)
        self.url=TextField(config.dsm_url);self.username=TextField(config.username)
        form.add_row('DSM-Adresse',self.url,help_text='Wie im Browser, mit https:// und Port, z. B. https://192.0.2.10:5001.')
        form.add_row('Benutzerkonto',self.username)
        self.check_status=StatusLine('ready' if self.connection_checked else 'neutral','Gespeichert' if self.connection_checked else 'Noch nicht geprüft')
        self.check_button=Button('Verbindung prüfen');self.check_button.clicked.connect(self.check_connection)
        form.add_row('Prüfung',self.check_status,self.check_button)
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
        layout.addWidget(Banner('info','Universal Search muss auf der NAS installiert sein und die Ordner indexieren, in denen gesucht werden soll (DSM → Universal Search → Indexierte Ordner).'))
        self._add_page('Mit der Synology verbinden','Die App sucht über Synology Universal Search auf deiner NAS. Dafür braucht sie die Adresse von DSM und dein Benutzerkonto.',content)

    def _login_page(self,config):
        content=Section('Anmeldung');has_device=False
        if hasattr(self.window.service,'vault'):
            try:has_device=bool(self.window.service.vault().device())
            except SearchError:pass
        self.credentials=LoginFields(config,has_device=has_device);content.add(self.credentials)
        self.login_status=StatusLine('ready' if self.logged_in else 'neutral','Angemeldet' if self.logged_in else 'Nicht angemeldet')
        form=Form();content.add(form)
        self.login_button=Button('Anmelden');self.login_button.clicked.connect(self.login)
        form.add_row('Zustand',self.login_status,self.login_button)
        self.login_progress=ProgressBar(busy=True);self.login_progress.hide();content.add(self.login_progress)
        self._add_page('Anmelden','Mit deinem DSM-Konto. Der Zwei-Faktor-Code wird nur abgefragt, wenn DSM ihn verlangt, und nie gespeichert.',content)

    def _program_page(self,selected):
        content=Section('Programme');self.boxes={};self.program_status={};self.program_names={};self.program_updates={}
        saved = self.window.layout_settings.value('setup/programs') or ()
        for key in SETUP_ORDER:
            row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
            box=CheckRow(NAMES[key]);box.setChecked(key in (selected or saved));self.boxes[key]=box
            status=StatusLine('neutral','Fehlt');self.program_status[key]=status
            name = self.program_names[key] = Hint(NAMES[key], wrap=False)
            updates = self.program_updates[key] = Link('Programme und Updates')
            updates.clicked.connect(self.open_program_settings)
            layout.addWidget(name, 1);layout.addWidget(box, 1);layout.addWidget(status);layout.addWidget(updates)
            content.add(row)
            content.add(Hint(PURPOSES[key]));box.toggled.connect(self._selection_changed)
        layout=self._add_page('Zusätzliche Programme','Die Suche funktioniert ohne sie. Sie erweitern die Vorschau und die Texterkennung. Vorhandene Programme werden erkannt und nicht verändert.',content)
        layout.insertWidget(layout.count()-1,Banner('info','Mit „Weiter“ zur Zusammenfassung. „Suche starten“ startet die Installation jedes gewählten Programms nach eigener Bestätigung. Benötigt Internet; LibreOffice und PaddleOCR je mehrere Hundert MB. Ghostscript kommt aus den offiziellen Artifex-Veröffentlichungen.'))

    def _finish_page(self):
        content=Section('Zusammenfassung');form=Form();content.add(form);self.summary_lines=[]
        for title in STEPS[:4]:
            line=StatusLine('neutral','Offen');self.summary_lines.append(line);form.add_row(title,line)
        layout=self._add_page('Fertig eingerichtet','Du kannst jetzt suchen. Alles hier lässt sich später in den Einstellungen ändern.',content)
        layout.insertWidget(layout.count()-1,Banner('ready','Diese Hilfe ist jederzeit wieder erreichbar unter Hilfe → „Einrichtungshilfe …“.'))

    def go_to(self,index,*,force=False):
        if not 0<=index<5:return
        if not force and (self.pending is not None or index>self.reached and not (self.connection_checked and self.logged_in)):
            self.navigation.blockSignals(True);self.navigation.setCurrentRow(self.stack.currentIndex());self.navigation.blockSignals(False);return
        if not force and index!=self.stack.currentIndex() and not self.save_current():return
        self.stack.setCurrentIndex(index);self.navigation.blockSignals(True);self.navigation.setCurrentRow(index);self.navigation.blockSignals(False)
        self.credentials.identity.setText(f'{self.username.text()} · {self.url.text()}')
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
        self.account_routes.setText('Zugangswege der NAS-Konten werden geprüft …')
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
                    state = ('nicht erkannt' if not user else 'anderes Konto' if user.casefold() != username
                             else 'zugeordnet' if mappings else 'ohne Ordnerzuordnung')
                    ways.append(f'{title} {state}')
                lines.append(f'{account.name} · ' + ' · '.join((*ways, 'HTTPS über eigenes Konto')))
            return '\n'.join(lines)

        self.routes_pending = self.storage_page.storage_controller.run('setup_account_routes', read, self)

    def step_evidence(self):
        page = self.storage_page
        mappings = [page.mappings.item(row, 3).data(STATE_ROLE)
                    for row in range(page.mappings.rowCount()) if page.mapping_root(row).strip() and page.mappings.item(row, 3) is not None]
        selected = {key for key, box in self.boxes.items() if box.isChecked()}
        if 'ocrmypdf' in selected:
            selected.add('tesseract')
        states = self.window.tool_updates.states
        programs = {key: dict(vorhanden=bool(states[key].installed), ausgewaehlt=key in selected,
                              fehler=self.program_error(states[key]))
                    for key in dict.fromkeys((*SETUP_ORDER, *sorted(selected)))}
        return dict(verbindung=self.connection_checked, verbindungsfehler=self.connection_failed,
                    anmeldung=self.logged_in, anmeldefehler=self.login_failed,
                    zuordnungen=mappings, programme=programs)

    @staticmethod
    def program_error(info):
        status = info.status.casefold()
        return status.startswith('fehler') or 'fehlgeschlagen' in status or status == 'nicht abgeschlossen'

    def open_program_settings(self):
        if self.close():
            self.window.edit_settings('programs')

    @property
    def completed_steps(self):
        return {index for index in range(5) if self.navigation.state(index) == 'fertig'}

    def refresh(self):
        index=self.stack.currentIndex();busy=self.pending is not None
        evidence = self.step_evidence()
        mapped, programs = evidence['zuordnungen'], evidence['programme']
        installed = sum(program['vorhanden'] for program in programs.values())
        errors = any(program['fehler'] for program in programs.values())
        selected_programs = any(program['ausgewaehlt'] for program in programs.values())
        states = (
            'warnung' if self.connection_failed else 'fertig' if self.connection_checked else 'offen',
            'warnung' if self.login_failed else 'fertig' if self.logged_in else 'offen',
            'warnung' if 'error' in mapped else 'fertig' if 'ready' in mapped else 'offen',
            'warnung' if errors else 'fertig' if installed else 'offen',
            'fertig' if self.connection_checked and self.logged_in else 'offen',
        )
        for number, state in enumerate(states):
            self.navigation.set_state(number, state)
            self.navigation.set_optional(number, number == 2 and not mapped or
                                         number == 3 and not (installed or selected_programs or errors))
            enabled = not busy and (number <= self.reached or self.connection_checked and self.logged_in)
            self.navigation.set_step_enabled(number, enabled)
        self.back_button.setVisible(index>0);self.skip_button.setVisible(index in (2,3))
        self.next_button.setText('Suche starten' if index==4 else 'Weiter')
        allowed=(self.connection_checked if index==0 else self.logged_in if index in (1,4) else True)
        set_enabled(self.next_button,allowed and not busy,'Zuerst Verbindung prüfen.' if index==0 else 'Zuerst bei DSM anmelden.' if index in (1,4) else 'Ein Vorgang läuft.')
        set_enabled(self.check_button,not busy,'Ein Vorgang läuft.')
        set_enabled(self.login_button,(not busy or self.challenge is not None),'Ein Vorgang läuft.')
        set_enabled(self.back_button,not busy,'Ein Vorgang läuft.');set_enabled(self.skip_button,not busy,'Ein Vorgang läuft.')
        for field in (self.url,self.username):set_enabled(field,not busy and not self.existing_identity,'Adresse und Benutzer im Konto bearbeiten.')
        self.footer.note.setText('Nötig für die Suche' if index<2 else 'Optional, später unter Einstellungen' if index<4 else '')
        lines=self.summary_lines
        lines[0].set_state('ready' if self.connection_checked else 'neutral','Erreichbar' if self.connection_checked else 'Offen',self.url.text())
        lines[1].set_state('ready' if self.logged_in else 'neutral','Angemeldet' if self.logged_in else 'Offen',self.username.text())
        count=sum(bool(self.storage_page.mapping_root(i)) for i in range(self.storage_page.mappings.rowCount()))
        lines[2].set_state(STEP_TONES[states[2]], f'{count} Ordner zugeordnet')
        selected=[NAMES[k] for k,b in self.boxes.items() if b.isChecked()]
        lines[3].set_state(STEP_TONES[states[3]],f'{installed} vorhanden · {len(selected)} zur Installation ausgewählt', ', '.join(selected))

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
                           info.status if error
                           else 'Update verfügbar' if update else 'Vorhanden' if info.installed else 'Fehlt',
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
        self.check_status.set_state('neutral','Noch nicht geprüft');self.login_status.set_state('neutral','Nicht angemeldet');self.refresh()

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
            self.notice.set_text('error',str(error));self.notice.show();return False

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
            self.check_status.set_state('error','Prüfung fehlgeschlagen',str(error));self.refresh();return
        service=self.window.service_factory(config)
        self.check_status.set_state('checking','Wird geprüft');self.connection_progress.show()
        self.pending=self.storage_page.storage_controller.run('setup_connection',lambda event:service.check_connection(),self);self.refresh()

    def login(self):
        if self.inspect_only:return
        if self.challenge:
            code=self.credentials.otp.text().strip()
            if len(code)!=6 or not code.isascii() or not code.isdigit():
                self.login_status.set_state('error','Sechsstelligen Code eingeben');return
            self.challenge.code=code;self.challenge.done.set();self.challenge=None
            self.credentials.otp.clear();self.credentials.otp_row.set_visible(False);self.refresh();return
        if self.pending is not None or not self.connection_checked or not self.save_current():return
        password,_=self.credentials.take_credentials();trust=self.credentials.trust.isChecked();remember=self.credentials.remember.isChecked()
        service=self.window.service;self.login_status.set_state('checking','Anmeldung läuft');self.login_progress.show()
        self.pending=self.storage_page.storage_controller.run('setup_login',lambda event,p=password:self.window.connection.login_automatically(service,p,event,trust,remember,otp_requested=self.otp_requested.emit),self);self.refresh()

    def _otp_challenge(self,challenge):
        if self.closed:challenge.done.set();return
        self.challenge=challenge;self.credentials.otp_row.set_visible(True);self.credentials.otp.setFocus()
        self.login_status.set_state('warning','Zwei-Faktor-Code erforderlich');self.refresh()

    def completed(self,identifier,kind,value):
        if kind == 'setup_account_routes':
            if not self.closed and identifier == self.routes_pending:
                self.routes_pending = None
                self.account_routes.setText(value)
            return
        if self.closed or identifier!=self.pending:return
        self.pending=None;self.connection_progress.hide();self.login_progress.hide()
        if kind=='setup_connection':
            self.connection_checked=True;self.connection_failed=False
            if not self.inspect_only:self.window.layout_settings.setValue('setup/checked_identity',[self.url.text(),self.username.text()])
            self.check_status.set_state('ready','Erreichbar','Universal Search verfügbar')
            self.detect_addresses()
        elif kind=='setup_login':
            self.logged_in=True;self.login_failed=False;self.login_status.set_state('ready','Angemeldet',self.username.text());self.window.connection.confirm_success()
        self.refresh()

    def detect_addresses(self):
        if self.inspect_only:
            return
        from .deferred import submit
        from .settings_nas import detect_portals

        address = self.url.text().strip()
        config = self.candidate()
        self.address_status.setText('Webadressen werden geprüft …')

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
            self.address_status.setText('Erkannte Webadressen sind eingetragen. Freie Felder sind optional.'
                                        if values else 'Keine eigene Webadresse erkannt. Leere Felder verwenden DSM.')

        self.portal_task = submit(self, 'setup_portals',
                                  lambda cancelled: detect_portals(config.dsm_url, {}, ca_bundle=config.ca_bundle,
                                                                   timeout=config.timeout_seconds, cancelled=cancelled),
                                  present, lambda _: present({}))

    def failed(self,identifier,kind,text,expired):
        if kind == 'setup_account_routes':
            if not self.closed and identifier == self.routes_pending:
                self.routes_pending = None
                self.account_routes.setText('Drive- und SMB-Zuordnung konnten nicht erkannt werden.')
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
        (self.check_status if kind=='setup_connection' else self.login_status).set_state('error','Prüfung fehlgeschlagen' if kind=='setup_connection' else 'Anmeldung fehlgeschlagen',text)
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
                self.notice.set_text('info','Eine Programmeinrichtung oder Prüfung läuft noch. Bitte warten.');self.notice.show();return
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
