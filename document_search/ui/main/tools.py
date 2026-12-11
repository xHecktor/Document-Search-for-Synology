"""Program, update and OCR-entry orchestration with explicit service and UI inputs."""
from dataclasses import dataclass
from datetime import datetime,timezone
import os
import sys
from typing import Any
from PySide6.QtCore import QObject,QSettings,Signal
from PySide6.QtWidgets import QWidget, QLabel
from document_search.ui.message_dialog import MessageBox
from ... import updates,diagnostics,__version__,external
from ...errors import SearchError
from ..workers import Task
from ..theme import set_enabled
from .runtime import Runtime
from .tasks import TaskBus
from .dialogs import Dialogs,DialogReply


@dataclass
class ToolState:
    update_checker: Any = updates.check_update_details
    update_id: Any = None
    ocr_probe_id: Any = None
    update_state: Any = None
    available_version: str = ''
    update_message: str = ''
    update_notes: str = ''
    program_update_checked_at: str = ''


@dataclass(frozen=True)
class ToolControls:
    status: QLabel
    update_notice: QLabel
    dialog_parent: QWidget
    layout_settings: QSettings


class ToolsController(QObject):
    request_started=Signal(str,object)
    programs_requested=Signal(object)
    update_requested=Signal()
    close_requested=Signal()
    cancel_requested=Signal()
    busy_requested=Signal(bool)

    def __init__(self,runtime: Runtime,tasks: TaskBus,state: ToolState,
                 controls: ToolControls,dialogs: Dialogs,updater):
        super().__init__()
        self.runtime=runtime;self.tasks=tasks;self.state=state
        self.controls=controls;self.dialogs=dialogs;self.updates=updater

    def programs_window(self):
        reply=DialogReply();self.programs_requested.emit(reply)
        return reply.value

    def probe_ocr(self, config):
        from ...ocr.discovery import probe
        if self.state.ocr_probe_id is not None:
            return
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.state.ocr_probe_id = identifier
        task = Task(identifier, 'ocr_probe', lambda event: probe(config, event))
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        self.tasks.pool.start(task)
        if self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.ocr_status.setText('OCR-Programme und Sprachmodelle werden geprüft …')

    def prepare_pdf_audit(self, *, layout_settings=None):
        from ..pdf_audit_dialog import PdfAuditDialog

        if self.tasks.closing:
            return None
        cached = layout_settings is None
        dialog = self.dialogs.cached_pdf_audit_dialog if cached else None
        if dialog is None:
            dialog = PdfAuditDialog(
                self.runtime.settings_store.path.parent / 'pdf-audit.sqlite',
                self.controls.layout_settings if cached else layout_settings,
                self.controls.dialog_parent,
                config=self.runtime.config,
                defer_build=True,
            )
            if cached:
                self.dialogs.cached_pdf_audit_dialog = dialog

            def finished(_result):
                if self.dialogs.pdf_audit_dialog is dialog:
                    self.dialogs.pdf_audit_dialog = None

            dialog.finished.connect(finished)
        dialog.schedule_build()
        return dialog

    def show_pdf_audit(self, dialog, started):
        from ..latency import OpenMeasurement

        OpenMeasurement(dialog, 'pdf_pruefung', started)
        dialog.finish_build()
        dialog.update_defaults(self.runtime.config)
        self.dialogs.pdf_audit_dialog = dialog
        dialog.show()
        dialog.raise_()
        return dialog

    def open_pdf_audit(self, *, layout_settings=None):
        from time import perf_counter

        started = perf_counter()
        dialog = self.dialogs.pdf_audit_dialog
        if dialog is not None and dialog.isVisible():
            dialog.raise_()
            dialog.activateWindow()
            return dialog
        dialog = self.prepare_pdf_audit(layout_settings=layout_settings)
        return self.show_pdf_audit(dialog, started) if dialog is not None else None

    def clear_audit_cache(self):
        audit = getattr(self.dialogs, 'pdf_audit_dialog', None)
        if audit and audit.worker:
            self.controls.status.setText('PDF-/OCR-Auftrag zuerst beenden.')
            return

        def clear(event):
            from ...pdf_audit.cache import AuditCache
            cache = AuditCache(self.runtime.settings_store.path.parent / 'pdf-audit.sqlite')
            try:
                cache.clear()
            finally:
                cache.close()
        self.request_started.emit('audit_cache_clear', clear)

    def check_updates(self):
        if self.state.update_id is not None or self.tasks.closing or any((task.kind == 'installer_download' for task in self.tasks.jobs.values())):
            return
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.state.update_id = identifier
        self.updates.check_all()
        if getattr(self.dialogs, 'update_dialog', None):
            self.dialogs.update_dialog.refresh()

        def operation(event):
            value = self.state.update_checker()
            state, version = value if isinstance(value, tuple) else (value, '')
            notes = ''
            if state == 'available' and self.state.update_checker is updates.check_update_details:
                try:
                    notes = updates.release_notes(version)
                except (SearchError, OSError, ValueError):
                    pass
            return (state, version, notes)
        task = Task(identifier, 'updates', operation)
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        if self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.refresh()
        self.tasks.pool.start(task)

    def show_update_state(self, state, version=None):
        from datetime import datetime, timezone
        self.state.program_update_checked_at = datetime.now(timezone.utc).astimezone().strftime('%d.%m.%Y %H:%M')
        self.state.update_state = state
        if version is not None:
            self.state.available_version = version
        message = updates.MESSAGES.get(state, updates.MESSAGES['offline'])
        available = state == 'available'
        if available and self.state.available_version:
            message = f'Update auf Version {self.state.available_version} verfügbar (installiert: {__version__}).'
        elif not available:
            self.state.available_version = ''
        self.state.update_message = message
        refresh=getattr(self.controls.dialog_parent,'refresh_update_banner',None)
        if callable(refresh):refresh()
        if getattr(self.dialogs, 'update_dialog', None):
            self.dialogs.update_dialog.refresh()
        if self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.refresh()

    def install_update(self):
        if self.state.update_state != 'available' or self.updates.installing or any((task.kind == 'installer_download' for task in self.tasks.jobs.values())):
            return
        parent = self.dialogs.settings_dialog or self.controls.dialog_parent
        from ...installation_scope import update_notice
        answer = MessageBox.question(parent, 'Update installieren', ('Nach dem vollständigen Laden und Prüfen wird das Setup gestartet und dieses Programm geschlossen. Ein gestartetes Setup bestätigt noch keine erfolgreiche Installation. ' if getattr(sys, 'frozen', False) else 'Das Programm wird für das Git-Update geschlossen und anschließend neu gestartet. ') + update_notice() + 'Ungespeicherte Einstellungen gehen verloren. Weitere Programmfenster vorher schließen. Jetzt installieren?', MessageBox.StandardButton.Yes | MessageBox.StandardButton.No, MessageBox.StandardButton.No)
        if answer != MessageBox.StandardButton.Yes:
            return
        if getattr(sys, 'frozen', False):
            from ...installer_updates import download
            self.request_started.emit('installer_download', lambda event, expected=self.state.available_version: download(event, self.runtime.settings_store.path.parent / 'updates', expected_version=expected))
            if getattr(self.dialogs, 'update_dialog', None):
                self.dialogs.update_dialog.refresh()
            return
        try:
            updates.restart_for_update(settings_path=self.runtime.settings_store.path)
        except SearchError as exc:
            MessageBox.warning(parent, 'Update', str(exc))
            return
        if self.dialogs.settings_dialog:
            self.dialogs.settings_dialog.reject()
        self.close_requested.emit()

    def create_shortcut(self):

        def operation(event):
            return updates.create_desktop_shortcut()
        self.request_started.emit('shortcut', operation)

    def save_github_access(self, value):
        from ...installer_updates import save_token
        self.request_started.emit('github_token', lambda event: save_token(value))

    def open_ocr_setup(self):
        dialog = self.programs_window()
        if dialog is None:
            return
        self.dialogs.ocr_setup_dialog = dialog
        key = self.runtime.config.ocr_engine if self.runtime.config.ocr_engine in {'tesseract', 'paddleocr', 'abbyy'} else 'tesseract'
        dialog.extra_components.table.setCurrentCell(dialog.extra_components.keys.index(key), 0)
        dialog.show()
        dialog.raise_()
        self.updates.check_all(updates=False)

    def open_abbyy(self):
        from pathlib import Path
        from ...ocr.abbyy import AbbyyProvider
        from ... import external
        import threading
        info = AbbyyProvider(self.runtime.config).probe(threading.Event(), updates=False)
        self.updates.states['abbyy'] = info
        self.updates.changed.emit()
        if not info.path or not Path(info.path).is_file():
            MessageBox.information(self.controls.dialog_parent, 'ABBYY nicht erkannt', 'Ein vorhandenes ABBYY FineReader unter Einstellungen → Programme und Updates zuordnen.')
            return
        try:
            external.open_program(info.path)
            self.controls.status.setText('ABBYY geöffnet. Die Datei dort auswählen.');self.controls.status.show()
        except OSError:
            MessageBox.information(self.controls.dialog_parent, 'ABBYY', 'Das zugeordnete Programm konnte nicht gestartet werden.')

    def open_logs(self):
        directory = self.runtime.settings_store.path.parent / 'logs'

        def operation(event):
            directory.mkdir(parents=True, exist_ok=True)
            if os.name != 'nt':
                raise SearchError('Der Protokollordner kann über den angezeigten Pfad geöffnet werden.')
            external.open_file(str(directory))
            return True
        self.request_started.emit('logs', operation)

    def update_tool_controls(self):
        dialog = self.dialogs.settings_dialog
        if dialog:
            from shiboken6 import isValid
            if not isinstance(dialog, QWidget) or not isValid(dialog):
                return
            if 'office_install_button' not in dialog.__dict__:return
            info = self.updates.states['libreoffice']
            dialog.office_install_button.setText('LibreOffice ' + info.action.lower() if info.action else 'LibreOffice verwalten')
            set_enabled(dialog.office_install_button, 'libreoffice' not in self.updates.active, 'Die LibreOffice-Prüfung oder Einrichtung läuft.')
            if dialog.office.text() == self.runtime.config.office_executable:
                dialog.office_status.setText(('Version ' + info.version + ' · ' if info.version else '') + info.status + ' · ' + info.message)

    def probe_office(self, executable):
        dialog = self.dialogs.settings_dialog

        def ready(info):
            from shiboken6 import isValid
            if dialog and isValid(dialog) and (self.dialogs.settings_dialog is dialog) and (dialog.office.text() == executable):
                try:
                    config = dialog.processing_config()
                except SearchError:
                    return
                dialog.draft_program_states['libreoffice'] = (config, info)
                dialog.show_program_path('libreoffice', info)
        self.updates.custom_office(executable, ready)

    def install_office(self):
        dialog = self.dialogs.settings_dialog
        if dialog:
            try:
                if dialog.collect() != dialog.config:
                    MessageBox.information(dialog, 'Ungespeicherte Einstellungen', 'Änderungen zuerst speichern oder verwerfen. Danach LibreOffice im Updatebereich einrichten.')
                    return
            except SearchError:
                MessageBox.information(dialog, 'Einstellungen prüfen', 'Änderungen zuerst speichern oder verwerfen.')
                return
            dialog.requested_tool = 'libreoffice'
            dialog.reject()
            return
        self.update_requested.emit()
        self.updates.request('libreoffice')

    def completed(self,identifier,kind,value):
        if kind=='ocr_probe':
            if identifier==self.state.ocr_probe_id:
                self.state.ocr_probe_id=None;self.controls.status.setText(value.message)
                if self.dialogs.settings_dialog:self.dialogs.settings_dialog.ocr_status.setText(value.message)
            return True
        if kind=='updates':
            if identifier==self.state.update_id:
                self.state.update_id=None
                state,version,self.state.update_notes=value
                self.show_update_state(state,version)
                diagnostics.event('update_check',state=state,target_version=version)
            return True
        if kind not in {'installer_download','github_token','office_probe','office_install'}:return False
        if identifier!=self.tasks.action_id:return True
        self.tasks.action_id=None
        if kind=='installer_download':
            from ...installation_scope import launch_update
            try:launch_update(value)
            except OSError:
                self.controls.status.setText('Installer konnte nicht gestartet werden.')
                self.busy_requested.emit(False);return True
            self.tasks.closing=True;self.cancel_requested.emit();self.close_requested.emit()
        elif kind=='github_token':
            if self.dialogs.settings_dialog:
                self.dialogs.settings_dialog.update_status.setText('GitHub-Zugriff im Windows Credential Manager aktualisiert.')
            self.busy_requested.emit(False);self.check_updates()
        else:
            message=('LibreOffice ist verfügbar. Die Office-Layoutvorschau ist bereit.' if value else
                     'LibreOffice wurde nicht gefunden. Für die Layoutvorschau installieren oder den Programmpfad auswählen.')
            self.controls.status.setText(message)
            if self.dialogs.settings_dialog:
                self.dialogs.settings_dialog.office_status.setText(message)
                set_enabled(self.dialogs.settings_dialog.office_install_button,True,'Die LibreOffice-Prüfung oder Einrichtung läuft.')
            self.busy_requested.emit(False)
        return True

    def failed(self,identifier,kind,text,expired):
        if kind=='ocr_probe':
            if identifier==self.state.ocr_probe_id:
                self.state.ocr_probe_id=None;self.controls.status.setText(text)
                if self.dialogs.settings_dialog:self.dialogs.settings_dialog.ocr_status.setText(text)
            return True
        if kind=='updates':
            if identifier==self.state.update_id:
                self.state.update_id=None;self.show_update_state('offline')
            return True
        return False
