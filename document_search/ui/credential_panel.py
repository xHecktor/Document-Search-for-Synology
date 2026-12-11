"""Metadata-only credential overview on the Connection settings page."""
from .kit import ActionDelegate, Button, ElidedLabel, Form, Hint, TableWidget, tokens
from dataclasses import replace
from datetime import datetime
import os
from PySide6.QtCore import QObject, Qt, Slot
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QSizePolicy, QStackedLayout, QTableWidgetItem
from document_search.ui.message_dialog import MessageBox
from .theme import Section,set_margins,set_enabled
from .flow_layout import FlowLayout
from .workers import Task
from ..auth.credential_metadata import WindowsMetadataStore,remove_entries,namespace,allowed
from ..errors import CredentialError


class _Reply(QObject):
    """Rückmeldungen einer Aufgabe, gebunden an die Lebensdauer von ``receiver`` (Runde L2).

    Das Relais ist ein Kind des Empfängers; wird dieser gelöscht (Einstellungsfenster zu), löscht Qt
    das Relais mit, trennt damit die Verbindungen, und späte Rückmeldungen gehen ins Leere. Die Aufgabe
    selbst läuft weiter (Entfernen von Anmeldungen soll nicht mittendrin abbrechen)."""

    def __init__(self,receiver,completed,failed=None,finished=None):
        super().__init__(receiver)
        self._completed,self._failed,self._finished=completed,failed,finished

    @Slot(int,str,object)
    def completed(self,identifier,kind,value):
        if self._completed is not None:self._completed(value)

    @Slot(int,str,str,bool)
    def failed(self,identifier,kind,text,expired):
        if self._failed is not None:self._failed(text)

    @Slot(int)
    def finished(self,identifier):
        try:
            if self._finished is not None:self._finished()
        finally:
            self.deleteLater()


def submit(owner,operation,completed,failed,finished,*,receiver=None,owner_completed=None):
    """``receiver``: Widget, an dessen Lebensdauer die Rückmeldungen hängen (Standard ``owner``);
    ``owner_completed`` meldet das Ergebnis zusätzlich dem Hauptfenster, auch wenn ``receiver`` fehlt."""
    if owner.closing:return None
    owner.request_id+=1;identifier=owner.request_id
    task=Task(identifier,'credential_metadata',operation)
    reply=_Reply(owner if receiver is None else receiver,completed,failed,finished)
    task.signals.completed.connect(reply.completed)
    task.signals.failed.connect(reply.failed)
    task.signals.finished.connect(owner.finished);task.signals.finished.connect(reply.finished)
    if owner_completed is not None:
        owner_reply=_Reply(owner,owner_completed)
        task.signals.completed.connect(owner_reply.completed);task.signals.finished.connect(owner_reply.finished)
    owner.jobs[identifier]=task;owner.pool.start(task)
    return identifier


class CredentialPanel(QWidget):
    VISIBLE_ROWS = 4

    def __init__(self,dialog,*,factory=WindowsMetadataStore, deferred=False, orphan_only=False):
        super().__init__(dialog)
        self.orphan_only = orphan_only
        self._build_steps=self._build(dialog,factory)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def _build(self, dialog, factory):
        self.dialog=dialog;self.owner=dialog.parentWidget();self.factory=factory
        yield
        self.entries=();self.active=None;self.loaded=False
        yield
        self.setProperty('settingsTransient',True)
        yield
        layout=QVBoxLayout(self);set_margins(layout,'flat')
        yield
        section=Section('Anmeldung merken');layout.addWidget(section)
        yield
        form=Form();section.add(form);self.states={};self.actions={}
        yield
        from PySide6.QtWidgets import QHBoxLayout
        for kind,title,caption in [('Passwort','Passwort gespeichert','Vergessen'),('Gerätevertrauen','Diesem Gerät vertrauen','Vergessen'),('Sitzung','Sitzung','Abmelden')]:
            row=QWidget();flow=QHBoxLayout(row);set_margins(flow,'flat')
            yield
            state = ElidedLabel('nein' if kind != 'Sitzung' else 'keine')
            state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            flow.addWidget(state, 1);self.states[kind]=state
            yield
            button=Button(caption,danger=True);flow.addWidget(button);self.actions[kind]=button
            yield
            button.clicked.connect(lambda checked=False,kind=kind:self.remove(False,kind));form.add_row(title, row)
        yield
        self.all_button=Button('Alle abmelden und entfernen …',danger=True);self.all_button.clicked.connect(lambda:self.remove(True));section.heading_actions.addWidget(self.all_button)
        yield
        note=QLabel('Gespeichert im Windows-Anmeldeinformationsspeicher deines Windows-Kontos. Der Zwei-Faktor-Code wird nie gespeichert.');note.setWordWrap(True);section.add(note)
        yield
        self.other_section = Section('Verwaiste Anmeldungen' if self.orphan_only else 'Weitere gespeicherte Anmeldungen')
        layout.addWidget(self.other_section)
        if self.orphan_only:
            section.hide()
            self.other_section.add_action(self.all_button)
        yield
        self.other_table=TableWidget(0,6,fill=0,key='other-credentials');self.other_table.setHorizontalHeaderLabels(['Adresse','Konto','Art','gespeichert am','Verwenden','Entfernen'])
        yield
        self.legacy_notice = Hint('Ein Passwort aus einer älteren Version ist noch gespeichert. Es wird nicht verwendet.')
        notice_policy = self.legacy_notice.sizePolicy()
        notice_policy.setRetainSizeWhenHidden(True)
        self.legacy_notice.setSizePolicy(notice_policy)
        self.other_section.add(self.legacy_notice)
        yield
        # Keep the same space for pending, empty and populated results.
        results = QWidget()
        self.other_results = QStackedLayout(results)
        self.other_results_host = results
        self.empty = Hint()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.other_results.addWidget(self.empty)
        self.other_results.addWidget(self.other_table)
        self.other_section.add(results)
        table = self.other_table
        header_height = max(tokens.HEIGHT_ROW, table.horizontalHeader().sizeHint().height())
        if self.orphan_only:
            table.horizontalScrollBar().rangeChanged.connect(
                lambda *_: self.fit_orphan_results(), Qt.ConnectionType.QueuedConnection)
        else:
            results.setFixedHeight(header_height + self.VISIBLE_ROWS * table.verticalHeader().defaultSectionSize()
                                   + table.horizontalScrollBar().sizeHint().height() + 2 * table.frameWidth())
        self.other_table.setColumnHidden(4, self.orphan_only)
        self.other_groups = []
        yield
        for col in (4,5):
            delegate=ActionDelegate(self.other_table,lambda index:index.data() or '',danger=col==5);delegate.triggered.connect(lambda index:self.other_action(index.row(),index.column()));self.other_table.setItemDelegateForColumn(col,delegate)
            yield
            self.other_table.column_layout().fixed[col]=ActionDelegate.width_for(self.other_table,'Entfernen' if col==5 else 'Verwenden')
        yield
        self.status = ElidedLabel()
        self.status.setFixedHeight(self.status.sizeHint().height())
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        (self.other_section if self.orphan_only else section).add(self.status)
        self.refresh_actions();self.refresh_other()
        yield
    def showEvent(self,event):
        super().showEvent(event)
        if not self.loaded:self.reload()
    def refresh_actions(self):
        native=(os.name=='nt' or self.factory is not WindowsMetadataStore) and self.owner is not None and hasattr(self.owner,'jobs')
        current=getattr(self.owner,'config',None)
        scope=namespace(current.dsm_url,current.username)+'/' if current else ''
        for kind,button in self.actions.items():
            entries=[item for item in self.entries if item.kind==kind and item.target.startswith(scope)]
            active=bool(entries)
            text='ja' if active else 'nein'
            if kind=='Sitzung':
                text='keine'
                manager=self.owner.service.sessions() if self.owner and hasattr(getattr(self.owner,'service',None),'sessions') else None
                if active and manager and manager.state=='Verbunden':
                    text=confirmed_session_text(manager)
            self.states[kind].setText(text)
            set_enabled(button,native and self.active is None and active,'Keine gespeicherte Anmeldung vorhanden.' if not active else 'Eine Aktion läuft.' if self.active else 'Windows-Anmeldeinformationsspeicher erforderlich.')
        set_enabled(self.all_button,native and self.active is None and bool(self.entries),'Keine gespeicherten Anmeldungen vorhanden oder eine Aktion läuft.')
    def reload(self):
        if self.active is not None:return
        if os.name!='nt' and self.factory is WindowsMetadataStore:
            self.loaded = True
            if self.orphan_only:
                self.fit_orphan_results()
            self.status.setText('Der Windows-Anmeldeinformationsspeicher ist auf diesem System nicht verfügbar.')
            return
        if self.owner is None or not hasattr(self.owner,'jobs'):return
        self.status.setText('Wird geprüft')
        if not self.loaded:
            self.empty.clear()
        self.active=submit(self.owner,lambda event:self.factory().enumerate(current=self.owner.config),self.show_entries,self.load_failed,self.finished,receiver=self);self.refresh_actions()
    def load_failed(self, message):
        self.loaded = True
        if self.orphan_only:
            self.fit_orphan_results()
        self.failed(message)

    def show_entries(self,entries):
        self.entries=tuple(entries);self.loaded=True;self.status.setText('');self.refresh_actions();self.refresh_other()
    def refresh_other(self):
        scope=namespace(self.dialog.url.text(),self.dialog.username.text())+'/'
        items=list({(item.target,item.credential_type):item for item in self.entries if allowed(item.target) and not (not item.legacy and item.target in {scope+'session',scope+'device'})}.values())
        if self.orphan_only:
            from ..auth.credentials import legacy_namespace
            accounts = getattr(self.owner, 'config', self.dialog.config).with_account_settings().accounts
            prefixes = tuple(prefix + '/' for account in accounts for prefix in
                             (namespace(account.dsm_url, account.username), legacy_namespace(account.dsm_url, account.username)))
            items = [item for item in items if item.kind in {'Sitzung', 'Gerätevertrauen', 'Passwort'} or item.legacy]
            items = [item for item in items if not item.target.startswith(prefixes) and
                     not any((item.nas, item.user) == (account.dsm_url, account.username) for account in accounts)]

        self.other_groups=[((item.nas,item.user),[item]) for item in items]
        self.other_table.setRowCount(len(items))
        self.empty.setText('Keine weiteren Anmeldungen dieser App gespeichert.')
        self.other_results.setCurrentWidget(self.other_table if items else self.empty)
        if self.orphan_only:
            self.fit_orphan_results()
        self.legacy_notice.setVisible(any(item.legacy and 'passwort' in item.kind.casefold() for item in items))
        for row,item in enumerate(items):
            stamp=item.created or item.changed
            try:stamp=datetime.fromisoformat(stamp).astimezone().strftime('%d.%m.%Y %H:%M') if stamp else 'Unbekannt'
            except ValueError:stamp='Unbekannt'
            kind=item.kind.replace('Gerätevertrauen','Gerät vertrauen')
            values=(item.nas or 'Nicht zugeordnet',item.user or 'Nicht zugeordnet',kind,stamp,'Verwenden' if item.nas and item.user else '','Entfernen')
            for column,value in enumerate(values):
                cell=QTableWidgetItem(value);cell.setFlags(Qt.ItemFlag.ItemIsSelectable|Qt.ItemFlag.ItemIsEnabled);self.other_table.setItem(row,column,cell)
    def fit_orphan_results(self):
        from .settings_structure import fit_table_rows

        pending = not self.loaded
        fit_table_rows(self.other_table, self.VISIBLE_ROWS, pending=pending)
        height = (self.other_table.height() if pending or self.other_table.rowCount()
                  else self.empty.sizeHint().height())
        self.other_results_host.setFixedHeight(height)

    def other_action(self,row,column):
        if not 0<=row<len(self.other_groups):return
        (nas,user),items=self.other_groups[row]
        if column==4:self.dialog.url.setText(nas);self.dialog.username.setText(user);self.refresh_other()
        elif column==5:
            if MessageBox.question(self,'Anmeldung entfernen','Gespeicherte Anmeldung für dieses Konto entfernen?',MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
            def logout(address,account):
                from ..search.service import DocumentService
                from ..config.settings import Config
                service=DocumentService(Config(dsm_url=address,username=account))
                try:service.logout()
                finally:service.close()
            self.active=submit(self.owner,lambda event:remove_entries(items,self.factory(),logout,event),self.mark_unloaded,self.failed,self.finished,receiver=self)
    def mark_unloaded(self,result):self.loaded=False
    def failed(self,message):self.status.setText(message)
    def finished(self):
        self.active=None;self.refresh_actions()
        if not self.loaded:self.reload()
    def remove(self,all_entries,kind=None):
        if self.active is not None:return
        current=self.owner.config;scope=namespace(current.dsm_url,current.username)+'/'
        selected=self.entries if all_entries else tuple(item for item in self.entries if item.kind==kind and item.target.startswith(scope))
        if self.orphan_only and all_entries:
            selected = tuple(item for item in selected if item.kind in {'Sitzung', 'Gerätevertrauen', 'Passwort'} or item.legacy)
        if not selected:return
        if (all_entries or kind!='Sitzung') and MessageBox.question(self,'Anmeldung vergessen','Gespeicherte Anmeldungen entfernen? Zugeordnete Sitzungen werden vorher auf der NAS abgemeldet.',MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
        owner=self.owner
        if any(item.kind=='Sitzung' for item in selected):owner.cancel_search();owner.transfers.cancel()
        def logout(nas,user):
            if (nas,user)==(current.dsm_url,current.username):return owner.service.logout()
            from ..search.service import DocumentService
            from ..config.settings import Config
            service=DocumentService(Config(dsm_url=nas,username=user))
            try:return service.logout()
            finally:service.close()
        def signed_out(result):
            # Hauptfenster: auch wenn die Einstellungen inzwischen geschlossen sind.
            if any(item.kind=='Sitzung' and (item.nas,item.user)==(current.dsm_url,current.username) for item in selected):owner.set_connection_status('Abgemeldet')
        def done(result):
            self.entries=();self.loaded=False;self.status.setText('Anmeldung entfernt.' if not result['unconfirmed'] else 'Abmeldung oder Entfernung nicht vollständig bestätigt. NAS prüfen.')
        self.active=submit(owner,lambda event:remove_entries(selected,self.factory(),logout,event),done,self.failed,self.finished,receiver=self,owner_completed=signed_out);self.refresh_actions()


def offer_legacy_cleanup(owner,*,factory=WindowsMetadataStore):
    """Run only on an ordinary native launch, after the main window is visible."""
    if owner.demo or owner.config.legacy_credentials_checked or os.name!='nt' and factory is WindowsMetadataStore:return
    def mark():
        config=replace(owner.config,legacy_credentials_checked=True)
        try:
            owner.settings_store.save(config);owner.config=config
            dialog=getattr(owner,'settings_dialog',None)
            from shiboken6 import isValid
            if dialog is not None and isValid(dialog):dialog.config=replace(dialog.config,legacy_credentials_checked=True)
        except (OSError,CredentialError):owner.status.setText('Die Entscheidung zu alten Laboranmeldungenn konnte nicht gespeichert werden.')
    def failed(message):owner.status.setText(message)
    def ready(entries):
        legacy=tuple(item for item in entries if item.legacy)
        if not legacy:mark();return
        answer=MessageBox.question(owner,'Veraltete Laboranmeldungen',
            f'{len(legacy)} alte Laboranmeldungen gefunden. Lokal entfernen? Das Labor verwendet künftig die App-Sitzung. Vertrauenswürdige Geräte zusätzlich in DSM widerrufen.',
            MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)
        if answer!=MessageBox.StandardButton.Yes:mark();return
        def operation(event):return remove_entries(legacy,factory(),lambda nas,user:None,event)
        def removed(result):
            if not result['unconfirmed']:mark()
            owner.status.setText(f"{result['deleted']} veraltete Laboranmeldungen entfernt.")
        submit(owner,operation,removed,failed,lambda:None)
    submit(owner,lambda event:factory().enumerate(current=owner.config),ready,failed,lambda:None)


def confirmed_session_text(manager):
    """A locally estimated expiry is never a DSM session confirmation."""
    confirmed=getattr(manager,'last_verified_at',None)
    return 'aktiv, zuletzt bestätigt '+datetime.fromtimestamp(confirmed).strftime('%d.%m.%Y %H:%M') if confirmed is not None else 'aktiv, noch nicht bestätigt'
