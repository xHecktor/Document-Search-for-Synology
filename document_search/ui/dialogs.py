from .kit import Button, CheckBox, Choice, NumberField, TextField
from .kit import Form
from .theme import Section, ButtonRow
from ..tool_messages import message_text
from ..tool_states import check_value, status_text

from .theme import set_margins

from .theme import set_enabled
from document_search import external
from dataclasses import replace

from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget
from document_search.ui.message_dialog import MessageBox



from .geometry import available_geometry
from ..config.settings import Config
from ..errors import SearchError


GITHUB = 'GitHub'


class DialogTexts(QObject):
    pass



class LoginDialog(QDialog):
    def __init__(self, config, parent=None, *, has_device=False):
        super().__init__(parent)
        self.setWindowTitle(DialogTexts.tr("Sign in to DSM"))
        from .kit import Section as KitSection, Form as KitForm, Hint, ButtonRow as KitButtonRow
        layout=QVBoxLayout(self);layout.setContentsMargins(16,16,16,16);layout.setSpacing(12)
        layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
        section=KitSection(DialogTexts.tr("Sign-in"));layout.addWidget(section);form=KitForm();section.add(form)
        from .login_fields import LoginFields
        self.fields=LoginFields(config,has_device=has_device);section.add(self.fields)
        self.password=self.fields.password;self.trust=self.fields.trust;self.remember=self.fields.remember
        login=Button(DialogTexts.tr("Sign in"),primary=True);login.setDefault(True);login.clicked.connect(self.confirm_login)
        cancel=Button(DialogTexts.tr("Cancel"));cancel.clicked.connect(self.reject)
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
    def __init__(self, config, parent=None, *, defer_build=False):
        super().__init__(parent)
        self._defer_build=defer_build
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
        self.setWindowTitle(DialogTexts.tr("Settings · %1").replace('%1', 'Document Search for Synology'))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        available = available_geometry(self)
        self.resize(min(950, available.width() - 24), min(680, available.height() - 24))
        outer = QVBoxLayout(self)
        from .settings_navigation import SettingsNavigation

        self.tabs = SettingsNavigation(self)
        outer.addWidget(self.tabs)
        from .settings_pages import initialize
        initialize(self)
        self.save_button=Button(DialogTexts.tr("Save"),primary=True);self.save_button.clicked.connect(self.save)
        self.cancel_button=Button(DialogTexts.tr("Cancel"));self.cancel_button.clicked.connect(self.reject)
        from .kit import ButtonRow as KitButtonRow
        self.footer=KitButtonRow([self.cancel_button,self.save_button],parent=self,note=DialogTexts.tr("No unsaved changes."))
        self.footer.setFixedHeight(44);self.changed_notice=self.footer.note
        outer.addWidget(self.footer)
        from .theme import normalize_primary_buttons
        self.tabs.page_changed.connect(lambda *_:normalize_primary_buttons(self))
        from .settings_pages import bind_dirty
        bind_dirty(self,self.tabs.stack.currentWidget())
        self.page_ready.connect(self.present_page)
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

    def present_page(self,key):
        """Contents that followed their frame in steps appear in one picture."""
        if self.isVisible() and key in self._stepwise and self.tabs.stack.currentWidget() is self._page_hosts[key]:
            self._stepwise.discard(key)
            self.prepare_frame()
            from .theme import normalize_primary_buttons
            normalize_primary_buttons(self)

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

        from .settings_session import settle_steps

        def in_steps(then):
            # The window shows nothing new until ``reveal``; input is handled between the passes.
            steps=settle_steps(self)
            def advance():
                try:next(steps)
                except StopIteration:then()
                else:QTimer.singleShot(0,self,advance)
            advance()
        def settle():in_steps(settled)
        def settled():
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
            in_steps(show)
        def show():
            key = self.tabs.stack.currentWidget().property('pageKey')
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
            #: %1 is the account name, %n counts its unsaved assignments.
            parts=[DialogTexts.tr("%1 (%n assignment(s))",'',count).replace('%1',name) for name,count in unsaved]
            self.changed_notice.setText(DialogTexts.tr("Unsaved: %1").replace('%1',', '.join(parts)))
        else:
            self.changed_notice.setText(DialogTexts.tr("Unsaved changes") if dirty else DialogTexts.tr("No unsaved changes."))
        self.changed_notice.setVisible(True)
        set_enabled(self.save_button,dirty and valid,DialogTexts.tr("Check the settings.") if dirty and not valid else DialogTexts.tr("No unsaved changes."))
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

    def setup_extra(self,key):
        owner=self.parentWidget()
        try:dirty=self.collect()!=self.config
        except SearchError:dirty=True
        if dirty:
            from .message_dialog import MessageDialog,StandardButton
            dialog=MessageDialog(self,DialogTexts.tr("Unsaved settings"),DialogTexts.tr("Save or discard the changes before the program action?"),StandardButton.Save|StandardButton.Discard|StandardButton.Cancel,StandardButton.Cancel)
            dialog.buttons[StandardButton.Save].setText(DialogTexts.tr("Save and continue"))
            dialog.buttons[StandardButton.Discard].setText(DialogTexts.tr("Discard and continue"))
            dialog.exec()
            if dialog.chosen==StandardButton.Cancel:return
            if dialog.chosen==StandardButton.Save:
                try:self.config=self.collect()
                except SearchError as error:MessageBox.warning(self,DialogTexts.tr("Save"),str(error));return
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

    def open_history(self):
        parent=self.parentWidget()
        if parent is not None and hasattr(parent,'manage_saved_searches'):parent.manage_saved_searches('history',parent=self)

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
            #: %1 is the OCR mode "Renew OCR text layer".
            reason=DialogTexts.tr("Set by the Hot Folder task.") if abbyy else DialogTexts.tr("The mode “%1” corrects no skew.").replace('%1',DialogTexts.tr("Renew OCR text layer")) if widget is self.ocr_deskew and redo else DialogTexts.tr("PDF/A needs a function-checked Ghostscript. Set it up under %1.").replace('%1',DialogTexts.tr("Programs and updates"))
            set_enabled(widget,allowed,reason)
            widget.setToolTip(DialogTexts.tr("Set by the Hot Folder task") if abbyy else (message_text(updates.ghostscript_message) if updates else DialogTexts.tr("Ghostscript not function-checked")) if widget is self.ocr_pdfa and not gs else '')
        fallback_row=next((form.row_of(self.ocr_fallback) for form in self.findChildren(Form) if form.row_of(self.ocr_fallback) is not None),None)
        if fallback_row is not None:fallback_row.set_visible(engine in {'auto','paddleocr'})
        else:self.ocr_fallback.setVisible(engine in {'auto','paddleocr'})
        if abbyy:
            self.ocr_option_status.setText(DialogTexts.tr("Set by the Hot Folder task"))
            if hasattr(self,'ocr_status') and updates:
                state=updates.states['abbyy'];message=message_text(state.message)
                self.ocr_status.setText(status_text(state)+('. '+message if message else ''))
        else:
            info=updates.states.get('tesseract') if updates else None
            notes=[]
            if self.ocr_rotate_pages.isChecked() and engine=='tesseract' and (not info or 'osd' not in info.languages):notes.append(DialogTexts.tr("Model for orientation missing."))
            if not gs:notes.append(DialogTexts.tr("PDF/A needs a function-checked Ghostscript."))
            self.ocr_option_status.setText(' '.join(notes))

    def manage_ocr_languages(self,key):
        window=self.parentWidget()
        if window is not None and hasattr(window,'tool_updates'):
            window.tool_updates.manage_languages(key,parent=self)

    def check_program(self,key):
        window=self.parentWidget()
        if window is not None and hasattr(window,'tool_updates'):
            try:config=self.processing_config()
            except SearchError:
                self.ocr_status.setText(DialogTexts.tr("Check the settings first."));return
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
            path=message_text(check_value(state,'model_folder')) or self.ocr_tessdata.text() or DialogTexts.tr("Not checked yet")
            self.tessdata_status.setText((DialogTexts.tr("Custom: %1") if self.ocr_tessdata.text() else DialogTexts.tr("Detected automatically: %1")).replace('%1',path))
        if key not in self.path_status:
            self.path_status[key] = QLabel(self)
        def line(label,value):return DialogTexts.tr("%1: %2").replace('%1',label).replace('%2',value)
        self.path_status[key].setText('\n'.join((line(DialogTexts.tr("Path found"),state.path or DialogTexts.tr("Not detected")),
                                                 line(DialogTexts.tr("Version"),state.version or DialogTexts.tr("Unknown")),
                                                 line(DialogTexts.tr("Detection"),status_text(state)),
                                                 line(DialogTexts.tr("Function check"),DialogTexts.tr("Passed") if state.functional else DialogTexts.tr("Not confirmed")))))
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
        self.check_updates_on_start=self.make_check(DialogTexts.tr("Check for updates at startup"),self.config.check_updates_on_start)
        yield
        self.check_updates_on_start.toggled.connect(self.update_dirty)
        yield
        app_form=Form();layout.addWidget(app_form);app_form.add_row(DialogTexts.tr("Updates"),self.check_updates_on_start)
        yield
        self.update_check_button=Button(DialogTexts.tr("Check for updates"))
        yield
        self.update_check_button.clicked.connect(self.update_requested.emit)
        yield
        self.app_links=QWidget();links=QVBoxLayout(self.app_links);set_margins(links,'flat')
        yield
        self.release=Button(DialogTexts.tr("Release page"));self.release.clicked.connect(lambda:self.open_url('https://github.com/xHecktor/Document-Search-for-Synology/releases/latest'))
        yield
        self.desktop_button=Button(DialogTexts.tr("Desktop shortcut"));self.desktop_button.clicked.connect(self.shortcut_requested.emit)
        yield
        self.repository_link=Button(GITHUB);self.repository_link.clicked.connect(lambda:self.open_url('https://github.com/xHecktor/Document-Search-for-Synology'))
        yield
        self.licenses_link=Button(DialogTexts.tr("License information"));self.licenses_link.clicked.connect(self.show_licenses)
        yield
        from .kit import ButtonRow as KitButtonRow
        links.addWidget(KitButtonRow([self.release,self.desktop_button]));links.addWidget(KitButtonRow([self.repository_link,self.licenses_link]))
        yield
        app_form.add_row(DialogTexts.tr("Links"),self.app_links)
        yield
        if getattr(sys,'frozen',False):
            access=Section(DialogTexts.tr("GitHub sign-in"),collapsible=True,expanded=False);layout.addWidget(access)
            self.github_token=TextField();self.github_token.setEchoMode(TextField.EchoMode.Password)
            self.github_token.setPlaceholderText(DialogTexts.tr("Optional GitHub read token for this private repository"))
            access.content.addWidget(self.github_token)
            save=Button(DialogTexts.tr("Save securely"));save.clicked.connect(self.save_access)
            clear=Button(DialogTexts.tr("Delete access"));clear.clicked.connect(lambda:self.github_token_requested.emit(''))
            access.content.addWidget(ButtonRow(secondary=(save,clear)))
        yield

    def save_access(self):
        value = self.github_token.text()
        self.github_token.clear()
        self.github_token_requested.emit(value)

    def refresh_remembered_count(self):
        runtime=getattr(self.parentWidget(),'_runtime',None);store=runtime.related if runtime else None
        count=sum(bool(entry.get('added') or entry.get('excluded')) for entry in store.entries.values()) if store else 0
        own=len(store.own_words) if store else 0
        #: %1 is a text such as "3 search words", %2 a text such as "2 of them own words".
        self.remembered_count.setText(DialogTexts.tr("%1, %2", "remembered search words")
                                      .replace('%2',DialogTexts.tr("%n of them own word(s)",'',own))
                                      .replace('%1',DialogTexts.tr("%n search word(s)",'',count)))
        set_enabled(self.remembered_reset,True)
    def reset_remembered_terms(self):
        runtime=getattr(self.parentWidget(),'_runtime',None)
        if runtime is None or runtime.related is None:return
        if MessageBox.question(self,DialogTexts.tr("Reset remembered terms"),DialogTexts.tr("Reset all added terms and remembered choices? This cannot be undone."),MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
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

    def test_connection(self):
        try:
            self.connection_requested.emit(self.collect())
        except SearchError as exc:
            self.connection_status.setText(str(exc))

    def language_changes(self):
        """The interface would load another language; saving then restarts the app by itself."""
        if 'general' not in self._built_pages:
            return False
        from ..i18n_language import resolve_language

        return resolve_language(self.ui_language.currentData()) != resolve_language(self.started_language_preference)

    def save(self, *, restart=False):
        try:
            candidate = Config.from_settings(self.collect_values())
            if not ('general' in self._built_pages and self.ui_language.currentData() != self.started_language_preference
                    and replace(candidate, ui_language=self.config.ui_language) == Config.from_settings(self.config.to_settings())):
                candidate.require_connection()
            self.config = candidate
        except SearchError as exc:
            MessageBox.warning(self, DialogTexts.tr("Check settings"), str(exc))
            return
        self.restart_language = restart or self.language_changes()
        self.accept()
