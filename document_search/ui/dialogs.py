from .kit import Button, CheckBox, Choice, NumberField, TextField
from .kit import Form
from .theme import Section, ButtonRow, LinkButton
from ..tool_states import check_value

from .theme import set_margins

from .theme import set_enabled
from document_search import external
import json
from dataclasses import replace

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from document_search.ui.message_dialog import MessageBox

from .kit import TableWidget, STATE_ROLE, tokens

from .geometry import available_geometry
from ..config.settings import Config
from ..errors import SearchError
from .. import __version__


class LoginDialog(QDialog):
    def __init__(self, config, parent=None, *, has_device=False):
        super().__init__(parent)
        self.setWindowTitle("Bei DSM anmelden")
        from .kit import Section as KitSection, Form as KitForm, Hint, ButtonRow as KitButtonRow
        layout=QVBoxLayout(self);layout.setContentsMargins(16,16,16,16);layout.setSpacing(12)
        layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
        section=KitSection('Anmeldung');layout.addWidget(section);form=KitForm();section.add(form)
        from .login_fields import LoginFields
        self.fields=LoginFields(config,has_device=has_device);section.add(self.fields)
        self.password=self.fields.password;self.trust=self.fields.trust;self.remember=self.fields.remember
        login=Button('Anmelden',primary=True);login.setDefault(True);login.clicked.connect(self.confirm_login)
        cancel=Button('Abbrechen');cancel.clicked.connect(self.reject)
        layout.addWidget(KitButtonRow([cancel,login]));self.resize(640,self.sizeHint().height())

    def confirm_login(self):
        self.accept()

    def take_credentials(self):
        password = self.password.text()
        self.password.clear()
        return password, None


from .workspace_window import WorkspaceDialog


from .storage_mappings import StorageMappings


class SettingsDialog(StorageMappings, WorkspaceDialog):
    page_ready = Signal(str)
    opened = Signal()
    connection_requested = Signal(object)
    forget_device_requested = Signal()
    update_requested = Signal()
    shortcut_requested = Signal()
    logs_requested = Signal()
    mapping_suggestions_requested = Signal()
    nas_folder_requested = Signal()
    mapping_check_requested = Signal(str, str)
    github_token_requested = Signal(str)
    office_probe_requested = Signal(str)
    office_install_requested = Signal()
    history_clear_requested = Signal()
    ocr_probe_requested = Signal(object)
    audit_cache_clear_requested = Signal()
    program_path_changed = Signal(str)

    from .latency import measured_open

    @measured_open('einstellungen')
    def __init__(self, config, parent=None, *, defer_build=False, language_preview=False):
        super().__init__(parent)
        self._defer_build=defer_build
        self.language_preview = language_preview
        self.restart_language = False
        self.started_language_preference = getattr(parent, "started_language_preference", config.ui_language)
        self.setProperty('synchronousLayouts',True)
        import time
        self._settings_open_started=time.perf_counter()
        self.config = config
        self._dirty_ready=False
        self.draft_program_states={}
        self.path_status={}
        self.synonym_groups = config.synonym_groups
        self.disabled_synonym_groups=config.disabled_synonym_groups
        self.setWindowTitle("Einstellungen · Document Search for Synology")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        available = available_geometry(self)
        self.resize(min(950, available.width() - 24), min(680, available.height() - 24))
        outer = QVBoxLayout(self)
        from .settings_navigation import SettingsNavigation

        self.tabs = SettingsNavigation(self)
        outer.addWidget(self.tabs)
        from .settings_pages import initialize
        initialize(self)
        self.save_button=Button('Speichern',primary=True);self.save_button.clicked.connect(self.save)
        self.cancel_button=Button('Abbrechen');self.cancel_button.clicked.connect(self.reject)
        from .kit import ButtonRow as KitButtonRow
        self.footer=KitButtonRow([self.cancel_button,self.save_button],parent=self,note='Keine ungespeicherten Änderungen.')
        self.footer.setFixedHeight(44);self.changed_notice=self.footer.note
        outer.addWidget(self.footer)
        from .theme import normalize_primary_buttons
        self.tabs.page_changed.connect(lambda *_:normalize_primary_buttons(self))
        from .settings_pages import bind_dirty
        bind_dirty(self,self.tabs.stack.currentWidget())
        self._dirty_ready=True
        self.update_dirty()

    def __getattr__(self,name):
        from .settings_pages import ATTRIBUTE_PAGES,ensure_page
        page=ATTRIBUTE_PAGES.get(name)
        if page and '_built_pages' in self.__dict__ and page not in self._built_pages and page!=self.__dict__.get('_building_page'):
            ensure_page(self,page)
            if name in self.__dict__:return self.__dict__[name]
        raise AttributeError(name)

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.__dict__.get('_settings_open_started') is not None:
            import time
            from ..diagnostics import event as record
            record('settings_open',elapsed_ms=round((time.perf_counter()-self._settings_open_started)*1000,2))
            self._settings_open_started=None

    def showEvent(self,event):
        from .settings_pages import request_page
        request_page(self,self.tabs.stack.currentWidget().property('pageKey'))
        self.prepare_frame()
        super().showEvent(event)
        self.opened.emit()

    def prepare_frame(self):
        """Keep Qt's deferred form wrapping and scrollbar layout off screen."""
        from PySide6.QtCore import QDeadlineTimer, QTimer
        self.setUpdatesEnabled(False)
        if self.__dict__.get('_frame_pending'):return
        self._frame_pending=True
        credential_deadline = QDeadlineTimer(300, Qt.TimerType.PreciseTimer)
        storage_deadline = QDeadlineTimer(450, Qt.TimerType.PreciseTimer)

        def settle():
            from .settings_session import settle_layout
            settle_layout(self)
            if self.tabs.stack.currentWidget().property('pageKey') == 'connection':
                from .settings_structure import reserve_login_status
                reserve_login_status(self)
            QTimer.singleShot(0,self,reveal)
        def reveal():
            key = self.tabs.stack.currentWidget().property('pageKey')
            credentials = self.__dict__.get('credentials')
            remaining = credential_deadline.remainingTime()
            if (remaining > 0 and self.isVisible() and key == 'connection' and credentials
                    and not credentials.loaded and credentials.active is not None):
                QTimer.singleShot(min(10, remaining), self, reveal)
                return
            owner = self.parentWidget()
            storage = getattr(owner, 'storage', None)
            remaining = storage_deadline.remainingTime()
            if (remaining > 0 and self.isVisible() and key == 'storage'
                    and storage is not None and storage.windows_pending is not None):
                QTimer.singleShot(min(10, remaining), self, reveal)
                return
            from .settings_session import settle_layout
            settle_layout(self)
            self._frame_pending=False
            self.__dict__.setdefault('_ready_page_sizes',{})[key]=(self.width(),self.height())
            self.setUpdatesEnabled(True)
            self.update()
            self.repaint()
        QTimer.singleShot(0,self,settle)

    def cancel_preparation(self):
        """Release suspended native widget construction while Qt is still alive."""
        from types import GeneratorType
        from PySide6.QtCore import QObject
        builders=list(self._page_builders.values())
        for widget in (self,*self.findChildren(QObject)):
            builders.extend(value for value in widget.__dict__.values() if isinstance(value,GeneratorType))
        self._page_pending.clear()
        for builder in builders:builder.close()
        self._page_builders.clear()

    def update_dirty(self,*args):
        if not getattr(self,'_dirty_ready',False):return
        if 'storage' in self._built_pages and any(self.mappings.item(row,2) is None for row in range(self.mappings.rowCount())):return
        valid=True
        try:
            from ..ocr.placement import validate
            if 'processing' in self._built_pages and 'placement' in self.__dict__:validate(self.placement.config())
            values=Config.from_settings(self.collect_values()).to_settings()
        except SearchError:
            valid=False
            try:values=self.collect_values()
            except SearchError:values=None
        dirty=values!=Config.from_settings(self.config.to_settings()).to_settings()
        storage=self.__dict__.get('storage_accounts') if 'storage' in self._built_pages else None
        unsaved=storage.unsaved() if storage is not None and dirty else []
        if unsaved:
            # Teil M3 (Entwurf 0451d, Marke 4): ungespeicherte Zuordnungen je Konto.
            parts=[f'{name} ({count} Zuordnung{"en" if count>1 else ""})' for name,count in unsaved]
            self.changed_notice.setText('Ungespeichert: '+', '.join(parts))
        else:
            self.changed_notice.setText('Ungespeicherte Änderungen' if dirty else 'Keine ungespeicherten Änderungen.')
        self.changed_notice.setVisible(True)
        set_enabled(self.save_button,dirty and valid,'Einstellungen prüfen.' if dirty and not valid else 'Keine ungespeicherten Änderungen.')
        if 'general' in self._built_pages:
            self.restart_language_button.setEnabled(valid and self.ui_language.currentData() != self.started_language_preference)

    def page(self,name):
        from .kit import ScrollPane
        body=QWidget();layout=QVBoxLayout(body);form=Form();layout.addWidget(form)
        key=self.__dict__.get('_building_page')
        if key:scroll=self._page_hosts[key]
        else:
            scroll=ScrollPane(body, surface="window");self.tabs.addTab(scroll,name)
        scroll.setWidgetResizable(True);scroll.setWidget(body);scroll.setFrameShape(ScrollPane.Shape.NoFrame)
        return layout,form

    def refresh(self):
        if 'programs' not in self._built_pages:return
        from .settings_structure import refresh_programs
        refresh_programs(self)

    def extras_page(self):
        layout,form=self.page('Programme')
        hint=QLabel('Programme für Vorschau und OCR hier prüfen, einrichten und aktualisieren.')
        hint.setWordWrap(True);layout.addWidget(hint)
        window=self.parentWidget()
        if window is not None and hasattr(window,'tool_updates'):
            from .component_table import ComponentTable
            self.extra_components=ComponentTable(window,application=True,action_handler=self.setup_extra,management=True)
            self.extra_components.setProperty('settingsTransient',True)
            layout.addWidget(self.extra_components,1)
        else:
            layout.addWidget(QLabel('Programme im Hauptfenster prüfen und einrichten.'))
            layout.addStretch()

    def setup_extra(self,key):
        owner=self.parentWidget()
        try:dirty=self.collect()!=self.config
        except SearchError:dirty=True
        if dirty:
            from .message_dialog import MessageDialog,StandardButton
            dialog=MessageDialog(self,'Ungespeicherte Einstellungen','Änderungen vor der Programmaktion speichern oder verwerfen?',StandardButton.Save|StandardButton.Discard|StandardButton.Cancel,StandardButton.Cancel)
            dialog.buttons[StandardButton.Save].setText('Speichern und fortfahren')
            dialog.buttons[StandardButton.Discard].setText('Verwerfen und fortfahren')
            dialog.exec()
            if dialog.chosen==StandardButton.Cancel:return
            if dialog.chosen==StandardButton.Save:
                try:self.config=self.collect()
                except SearchError as error:MessageBox.warning(self,'Speichern',str(error));return
                self.requested_tool=key;self.accept();return
            elif dialog.chosen==StandardButton.Discard:
                self.requested_tool=key;self.reject();return
        owner.tool_updates.request(key)

    @staticmethod
    def choice(values, current):
        combo = Choice()
        for label, key in values:
            combo.addItem(label, key)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.setMaximumWidth(420)
        return combo

    @staticmethod
    def make_check(label, value):
        widget = CheckBox(label)
        widget.setChecked(value)
        return widget

    @staticmethod
    def number(value, minimum, maximum):
        widget = NumberField()
        widget.setRange(minimum, maximum)
        widget.setMaximumWidth(90)
        widget.setValue(value)
        return widget

    def connection_page(self):
        layout, form = self.page("Verbindung")
        config = self.config
        self.url = TextField(config.dsm_url)
        self.username = TextField(config.username)
        self.keep_connection = self.make_check(
            "Verbindung während der Programmnutzung aufrechterhalten",
            config.keep_connection,
        )
        form.add_row('', self.keep_connection)
        self.ca = TextField(config.ca_bundle)
        for label, widget in (
            ("DSM-Adresse (HTTPS, einschließlich Port)", self.url),
            ("Benutzerkonto", self.username),
            ("Eigene CA-Datei (optional, PEM)", self.ca),
        ):
            form.add_row(label, widget)
        from PySide6.QtCore import QTimer
        self.connection_timer=QTimer(self);self.connection_timer.setSingleShot(True);self.connection_timer.setInterval(500)
        self.url.textChanged.connect(lambda:self.connection_timer.start())
        self.connection_timer.timeout.connect(self.test_connection)
        self.connection_status = QLabel(
            "Die Verbindung wird nach einer Änderung der Adresse automatisch geprüft."
        )
        self.connection_status.setWordWrap(True)
        layout.addWidget(self.connection_status)
        layout.addStretch()

    def open_history(self):
        parent=self.parentWidget()
        if parent is not None and hasattr(parent,'manage_saved_searches'):parent.manage_saved_searches('history',parent=self)

    def processing_page(self):
        from .settings_pages import finish_processing
        finish_processing(self)

    def refresh_audit_cache_status(self):
        owner=self.parentWidget();count=size=0
        if owner is not None and hasattr(owner,'settings_store'):
            path=owner.settings_store.path.with_name('pdf-audit.sqlite')
            if path.exists():
                from ..pdf_audit.cache import AuditCache
                cache=AuditCache(path)
                try:count,size=cache.statistics()
                finally:cache.close()
        from ..formatting import number,megabytes
        self.audit_cache_status.setText('Gespeicherte PDF-Prüfungen: '+number(count)+' Dateien, '+megabytes(size))

    def refresh_ocr_options(self,*args):
        if 'ocr_fallback' not in self.__dict__:return
        engine=self.ocr_engine.currentData();abbyy=engine=='abbyy'
        window=self.parentWidget();updates=getattr(window,'tool_updates',None)
        gs=bool(updates and updates.ghostscript_ready)
        draft=self.draft_program_states.get('ghostscript') if hasattr(self,'draft_program_states') else None
        if updates and draft:
            try:matches=updates.config_binding('ghostscript',draft[0])==updates.config_binding('ghostscript',self.processing_config())
            except SearchError:matches=False
            if matches:gs=draft[1].functional
        redo=self.ocr_default_mode.currentData()=='redo'
        for widget in (self.ocr_rotate_pages,self.ocr_deskew,self.ocr_pdfa):
            allowed=not abbyy and (widget is not self.ocr_pdfa or gs) and (widget is not self.ocr_deskew or not redo)
            reason='Legt die Hot-Folder-Aufgabe fest.' if abbyy else 'Im Modus „OCR-Textebene erneuern“ wird keine Schräglage korrigiert.' if widget is self.ocr_deskew and redo else 'Funktionsgeprüftes Ghostscript wird für PDF/A benötigt. Unter Programme und Updates einrichten.'
            set_enabled(widget,allowed,reason)
            widget.setToolTip('Legt die Hot-Folder-Aufgabe fest' if abbyy else (updates.ghostscript_message if updates else 'Ghostscript nicht funktionsgeprüft') if widget is self.ocr_pdfa and not gs else '')
        fallback_row=next((form.row_of(self.ocr_fallback) for form in self.findChildren(Form) if form.row_of(self.ocr_fallback) is not None),None)
        if fallback_row is not None:fallback_row.set_visible(engine in {'auto','paddleocr'})
        else:self.ocr_fallback.setVisible(engine in {'auto','paddleocr'})
        if abbyy:
            self.ocr_option_status.setText('Legt die Hot-Folder-Aufgabe fest')
            if hasattr(self,'ocr_status') and updates:
                state=updates.states['abbyy'];self.ocr_status.setText(state.status+('. '+state.message if state.message else ''))
        else:
            info=updates.states.get('tesseract') if updates else None
            self.ocr_option_status.setText(('Modell für Ausrichtung fehlt. ' if self.ocr_rotate_pages.isChecked() and engine=='tesseract' and (not info or 'osd' not in info.languages) else '')+('PDF/A benötigt funktionsgeprüftes Ghostscript.' if not gs else ''))

    def manage_ocr_languages(self,key):
        window=self.parentWidget()
        if window is not None and hasattr(window,'tool_updates'):
            window.tool_updates.manage_languages(key,parent=self)

    def open_components(self):
        self.tabs.set_page('programs')

    def detect_program(self,editor,key):
        editor.clear()
        self.check_program(key)

    def check_program(self,key):
        window=self.parentWidget()
        if window is not None and hasattr(window,'tool_updates'):
            try:config=self.processing_config()
            except SearchError:
                self.ocr_status.setText('Einstellungen zuerst prüfen.');return
            window.tool_updates.check_function(key,config)

    def refresh_program_paths(self):
        if 'path_status' not in self.__dict__:return
        window=self.parentWidget()
        try:current=self.processing_config()
        except SearchError:current=None
        for key,label in self.path_status.items():
            state=window.tool_updates.states[key]
            draft=self.draft_program_states.get(key)
            if draft and current is not None and window.tool_updates.config_binding(key,draft[0])==window.tool_updates.config_binding(key,current):state=draft[1]
            self.show_program_path(key,state)

    def show_program_path(self,key,state):
        from .settings_pages import program_fields
        program_fields(self)
        if key=='tesseract' and hasattr(self,'tessdata_status'):
            path=check_value(state,'model_folder') or self.ocr_tessdata.text() or 'Noch nicht geprüft'
            self.tessdata_status.setText(('Benutzerdefiniert: ' if self.ocr_tessdata.text() else 'Automatisch erkannt: ')+path)
        if key not in self.path_status:
            self.path_status[key] = QLabel(self)
        self.path_status[key].setText('Gefundener Pfad: '+(state.path or 'Nicht erkannt')+'\nVersion: '+(state.version or 'Unbekannt')+'\nErkennung: '+state.status+'\nFunktionsprüfung: '+('Bestanden' if state.functional else 'Nicht bestätigt'))
        self.program_path_changed.emit(key)

    def processing_config(self):return Config.from_settings(self.collect_values())

    def program_page(self):
        for _ in self.program_page_steps():pass

    def program_page_steps(self):
        import sys
        self.app_preferences=QWidget(self);self.app_preferences.hide();self.app_preferences.setProperty('settingsTransient',True)
        yield
        layout=QVBoxLayout(self.app_preferences);set_margins(layout,'flat')
        yield
        self.check_updates_on_start=self.make_check('Beim Start nach Updates suchen',self.config.check_updates_on_start)
        yield
        self.check_updates_on_start.toggled.connect(self.update_dirty)
        yield
        app_form=Form();layout.addWidget(app_form);app_form.add_row('Updates',self.check_updates_on_start)
        yield
        self.update_check_button=Button('Nach Updates suchen')
        yield
        self.update_check_button.clicked.connect(self.update_requested.emit)
        yield
        self.app_links=QWidget();links=QVBoxLayout(self.app_links);set_margins(links,'flat')
        yield
        self.release=Button('Release-Seite');self.release.clicked.connect(lambda:self.open_url('https://github.com/xHecktor/Document-Search-for-Synology/releases/latest'))
        yield
        self.desktop_button=Button('Desktop-Verknüpfung');self.desktop_button.clicked.connect(self.shortcut_requested.emit)
        yield
        self.repository_link=Button('GitHub');self.repository_link.clicked.connect(lambda:self.open_url('https://github.com/xHecktor/Document-Search-for-Synology'))
        yield
        self.licenses_link=Button('Lizenzinformationen');self.licenses_link.clicked.connect(self.show_licenses)
        yield
        from .kit import ButtonRow as KitButtonRow
        links.addWidget(KitButtonRow([self.release,self.desktop_button]));links.addWidget(KitButtonRow([self.repository_link,self.licenses_link]))
        yield
        app_form.add_row('Links',self.app_links)
        yield
        if getattr(sys,'frozen',False):
            access=Section('GitHub-Anmeldung',collapsible=True,expanded=False);layout.addWidget(access)
            self.github_token=TextField();self.github_token.setEchoMode(TextField.EchoMode.Password)
            self.github_token.setPlaceholderText('Optionaler GitHub-Lesetoken für dieses private Repository')
            access.content.addWidget(self.github_token)
            save=Button('Sicher speichern');save.clicked.connect(self.save_access)
            clear=Button('Zugriff löschen');clear.clicked.connect(lambda:self.github_token_requested.emit(''))
            access.content.addWidget(ButtonRow(secondary=(save,clear)))
        yield

    def advanced_page(self):
        layout, form = self.page("Erweitert")
        config = self.config
        self.logging_enabled = self.make_check(
            "Lokale Diagnose ohne Suchtexte, Pfade oder Anmeldedaten",
            config.diagnostic_logging,
        )
        layout.addWidget(self.logging_enabled)
        self.logs_button = Button("Protokollordner öffnen")
        self.logs_button.clicked.connect(self.logs_requested.emit)
        layout.addWidget(self.logs_button)
        parent = self.parent()
        if parent and hasattr(parent, "settings_store"):
            self.logs_location = QLabel(str(parent.settings_store.path.parent / "logs"))
            self.logs_location.setWordWrap(True)
            layout.addWidget(self.logs_location)
        info = QLabel(
            "Backend: Finder Search v1 / Auth v6. Kein zusätzlicher Volltextindex. Ähnliche Begriffe: höchstens 1.000 zusätzliche Treffer je Begriff."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch()

    def save_access(self):
        value = self.github_token.text()
        self.github_token.clear()
        self.github_token_requested.emit(value)

    def choose_tool(self, key):
        path, _ = QFileDialog.getOpenFileName(
            self, "OCR-Programm auswählen", "", "Programme (*.exe);;Alle Dateien (*)"
        )
        if path:
            getattr(self, key).setText(path)

    def probe_ocr(self):
        try:
            config = Config.from_settings(
                dict(
                    self.config.to_settings(),
                    ocr_engine=self.ocr_engine.currentData(),
                    ocr_fallback=self.ocr_fallback.isChecked(),
                    paddle_runtime=self.paddle_runtime.text(),
                    abbyy_executable=self.abbyy_executable.text(),
                    ocr_executable=self.ocr_executable.text(),
                    tesseract_executable=self.tesseract_executable.text(),
                    ocr_languages=self.ocr_languages.text(),
                    ocr_tessdata=self.ocr_tessdata.text(),
                )
            )
            self.ocr_probe_requested.emit(config)
        except SearchError:
            self.ocr_status.setText("OCR-Sprachen oder Programmpfade prüfen.")

    def setup_ocr(self):
        self.open_components()

    def refresh_remembered_count(self):
        runtime=getattr(self.parentWidget(),'_runtime',None);store=runtime.related if runtime else None
        count=sum(bool(entry.get('added') or entry.get('excluded')) for entry in store.entries.values()) if store else 0
        own=len(store.own_words) if store else 0
        self.remembered_count.setText(f'{count} Suchwörter, davon {own} '+('eigenes Wort' if own==1 else 'eigene Wörter'))
        set_enabled(self.remembered_reset,True)
    def reset_remembered_terms(self):
        runtime=getattr(self.parentWidget(),'_runtime',None)
        if runtime is None or runtime.related is None:return
        if MessageBox.question(self,'Gemerkte Begriffe zurücksetzen','Alle hinzugefügten Begriffe und gemerkten Auswahlen zurücksetzen? Das lässt sich nicht rückgängig machen.',MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
        runtime.related.entries.clear();runtime.related.reset_choices();runtime.related.save();self.refresh_remembered_count()
        flow=getattr(getattr(self.parentWidget(),'search_flow_part',None),'related',None)
        if flow is not None:flow.refresh_related_panel();flow.remembered_changed.emit()

    @staticmethod
    def open_url(url):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        external.open_url(QUrl(url))

    def show_licenses(self):
        from .license_information import show_license_information
        from ..search.related_terms import Thesaurus
        owner=self.parentWidget();dictionary=getattr(getattr(owner,'_runtime',None),'dictionary',None)
        show_license_information(self,dictionary)

    def collect_values(self):
        from .settings_pages import collect_values
        return collect_values(self)

    def collect(self):
        config=Config.from_settings(self.collect_values())
        config.require_connection()
        return config

    def choose_office(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "LibreOffice-Programm auswählen",
            "",
            "LibreOffice (soffice.exe soffice.com soffice libreoffice)",
        )
        if path:
            self.office.setText(path)

    def open_office_download(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl

        external.open_url(
            QUrl("https://www.libreoffice.org/download/download-libreoffice/")
        )

    def test_connection(self):
        try:
            self.connection_requested.emit(self.collect())
        except SearchError as exc:
            self.connection_status.setText(str(exc))

    def save(self, *, restart=False):
        try:
            candidate = Config.from_settings(self.collect_values())
            if not ('general' in self._built_pages and self.ui_language.currentData() != self.started_language_preference
                    and replace(candidate, ui_language=self.config.ui_language) == Config.from_settings(self.config.to_settings())):
                candidate.require_connection()
            self.config = candidate
        except SearchError as exc:
            MessageBox.warning(self, "Einstellungen prüfen", str(exc))
            return
        self.restart_language = restart
        self.accept()
